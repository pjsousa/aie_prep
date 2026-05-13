# Building a Resilient Multi-Provider LLM Gateway with Async Python

A single LLM provider is a single point of failure. It goes down. It throttles you. It changes its pricing. Production agent systems need provider diversity — the ability to call OpenAI, Anthropic, Google, or a local model, and to choose the fastest, cheapest, or most reliable response at runtime.

This showcase article builds a **multi-provider LLM gateway** using all the async patterns from this series:

- **Concurrent fan-out** (`asyncio.gather` / `TaskGroup`) — call all providers simultaneously
- **Streaming** (async generators) — deliver the fastest partial response first
- **Rate limiting** (`asyncio.Semaphore` + token bucket) — stay within each provider's limits
- **Timeouts** (`asyncio.timeout`) — hang protection per call and per gateway request
- **Context managers** (`__aenter__` / `__aexit__`) — clean lifecycle for provider clients
- **Structured concurrency** (`TaskGroup`) — fail-fast semantics across providers

The gateway is the component every agent system needs but nobody builds on day one. By the end of this post, you'll have a production-ready reference architecture.

## Architecture Overview

```
┌─────────────┐     ┌──────────────────────────────────────┐     ┌────────────┐
│   Agent     │────▶│        LLM Gateway Service           │────▶│  Provider  │
│  (caller)   │     │                                      │     │  Adapters  │
└─────────────┘     │  ┌─────────┐  ┌──────────────────┐   │     ├────────────┤
                    │  │  Router  │──│  Rate Limiter    │   │     │  OpenAI    │
                    │  │         │  │  (TokenBucket +   │   │     ├────────────┤
                    │  │  • best │  │   Semaphore)     │   │     │  Anthropic │
                    │  │  • all  │  └──────────────────┘   │     ├────────────┤
                    │  │  • race │                         │     │  Google    │
                    │  └─────────┘  ┌──────────────────┐   │     ├────────────┤
                    │               │  Timeout Enforcer │   │     │  Local     │
                    │               │  (asyncio.timeout)│   │     └────────────┘
                    │               └──────────────────┘   │
                    │  ┌──────────────────────────────────┐ │
                    │  │  Streaming Aggregator            │ │
                    │  │  (AsyncGenerator pipeline)       │ │
                    │  └──────────────────────────────────┘ │
                    └──────────────────────────────────────┘
```

The gateway exposes a single async interface. Behind it: provider-specific adapters, rate limiters, timeout wrappers, and a router that decides the strategy for each request.

## Step 1: Provider Adapter Base Class

Every provider adapter implements the same interface:

```python
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator

class LLMProvider(ABC):
    @abstractmethod
    async def complete(
        self, messages: list, stream: bool = False
    ) -> str | AsyncGenerator[str, None]:
        ...

    @abstractmethod
    async def __aenter__(self) -> "LLMProvider":
        ...

    @abstractmethod
    async def __aexit__(self, *args) -> None:
        ...
```

## Step 2: OpenAI Adapter with Async Context Manager

```python
import httpx
from openai import AsyncOpenAI

class OpenAIProvider(LLMProvider):
    def __init__(self, api_key: str, model: str = "gpt-4o"):
        self._api_key = api_key
        self._model = model
        self._http_client: httpx.AsyncClient | None = None
        self._client: AsyncOpenAI | None = None

    async def __aenter__(self) -> "OpenAIProvider":
        self._http_client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        self._client = AsyncOpenAI(
            api_key=self._api_key,
            http_client=self._http_client,
        )
        return self

    async def __aexit__(self, *args) -> None:
        if self._client:
            await self._client.close()
        if self._http_client:
            await self._http_client.aclose()

    async def complete(
        self, messages: list, stream: bool = False
    ) -> str | AsyncGenerator[str, None]:
        if stream:
            return self._stream_complete(messages)
        return await self._complete(messages)

    async def _complete(self, messages: list) -> str:
        resp = await self._client.chat.completions.create(
            model=self._model,
            messages=messages,
        )
        return resp.choices[0].message.content

    async def _stream_complete(
        self, messages: list
    ) -> AsyncGenerator[str, None]:
        stream = await self._client.chat.completions.create(
            model=self._model,
            messages=messages,
            stream=True,
        )
        async for chunk in stream:
            token = chunk.choices[0].delta.content or ""
            if token:
                yield token
```

(Anthropic and Google adapters follow the same pattern — omitted for brevity.)

## Step 3: Rate Limiter (Token Bucket + Semaphore)

```python
import asyncio
import time

class TokenBucket:
    def __init__(self, rate: float, capacity: int):
        self.rate = rate
        self.capacity = capacity
        self.tokens = capacity
        self.last_refill = time.monotonic()

    async def acquire(self) -> None:
        while True:
            now = time.monotonic()
            elapsed = now - self.last_refill
            self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
            self.last_refill = now
            if self.tokens >= 1:
                self.tokens -= 1
                return
            wait = (1 - self.tokens) / self.rate if self.tokens < 1 else 0.0
            await asyncio.sleep(wait)

class RateLimitedProvider:
    def __init__(self, provider: LLMProvider, rpm: int, max_concurrent: int):
        self._provider = provider
        self._bucket = TokenBucket(rate=rpm / 60, capacity=max(rpm // 60, 1))
        self._sem = asyncio.Semaphore(max_concurrent)

    async def __aenter__(self) -> "RateLimitedProvider":
        await self._provider.__aenter__()
        return self

    async def __aexit__(self, *args) -> None:
        await self._provider.__aexit__(*args)

    async def complete(
        self, messages: list, stream: bool = False
    ) -> str | AsyncGenerator[str, None]:
        await self._bucket.acquire()
        async with self._sem:
            return await self._provider.complete(messages, stream=stream)
```

The decorator composes: rate limit first (token bucket), then concurrency limit (semaphore). This prevents both burst 429s and connection pool exhaustion.

## Step 4: The Gateway — Router + Fan-Out

The core of the gateway is the router. It supports three strategies:

- `fastest`: call all providers, return the first complete response
- `best`: call all providers, return the one with the highest quality score (or use a configured primary)
- `all`: call all providers, return all responses

```python
from enum import Enum

class Strategy(str, Enum):
    FASTEST = "fastest"
    BEST = "best"
    ALL = "all"

class LLMGateway:
    def __init__(self, providers: dict[str, RateLimitedProvider]):
        self._providers = providers

    async def __aenter__(self) -> "LLMGateway":
        for p in self._providers.values():
            await p.__aenter__()
        return self

    async def __aexit__(self, *args) -> None:
        for p in self._providers.values():
            await p.__aexit__(*args)

    async def complete(
        self,
        messages: list,
        strategy: Strategy = Strategy.FASTEST,
        timeout: float = 30.0,
    ) -> dict:
        match strategy:
            case Strategy.FASTEST:
                return await self._race(messages, timeout)
            case Strategy.BEST:
                return await self._best(messages, timeout)
            case Strategy.ALL:
                return await self._all(messages, timeout)

    async def _race(
        self, messages: list, timeout: float
    ) -> dict:
        """Return the first successful response, cancel the rest."""
        async def call_provider(name: str) -> tuple[str, str]:
            async with asyncio.timeout(timeout):
                result = await self._providers[name].complete(messages)
                return name, result

        tasks = {
            name: asyncio.create_task(call_provider(name))
            for name in self._providers
        }

        done, pending = await asyncio.wait(
            tasks.values(),
            return_when=asyncio.FIRST_COMPLETED,
            timeout=timeout,
        )

        # Cancel all still-running tasks
        for task in pending:
            task.cancel()

        if not done:
            raise TimeoutError("All providers timed out")

        # Return the first completed result
        winner = done.pop()
        name, result = winner.result()
        return {"provider": name, "content": result, "strategy": "fastest"}

    async def _all(
        self, messages: list, timeout: float
    ) -> dict:
        """Call all providers concurrently, collect all results."""
        async def call_provider(name: str) -> tuple[str, str | None]:
            try:
                async with asyncio.timeout(timeout):
                    result = await self._providers[name].complete(messages)
                    return name, result
            except (asyncio.TimeoutError, Exception) as e:
                return name, f"[{type(e).__name__}: {e}]"

        results = await asyncio.gather(
            *(call_provider(name) for name in self._providers),
            return_exceptions=False,  # handled inside call_provider
        )
        return {
            "results": dict(results),
            "strategy": "all",
        }
```

## Step 5: Streaming with `asyncio.as_completed`

For the FASTEST streaming strategy, we want to surface tokens from whichever provider responds first — and switch mid-stream if another provider overtakes:

```python
async def _race_streaming(
    self, messages: list, timeout: float
) -> AsyncGenerator[dict, None]:
    async def stream_provider(name: str) -> AsyncGenerator[tuple[str, str], None]:
        async with asyncio.timeout(timeout):
            async for token in await self._providers[name].complete(
                messages, stream=True
            ):
                yield (name, token)

    tasks = {
        name: asyncio.create_task(self._collect_stream(stream_provider(name)))
        for name in self._providers
    }

    first = True
    for coro in asyncio.as_completed(tasks.values()):
        name, tokens = await coro
        if first:
            first = False
        yield {"provider": name, "tokens": tokens}
```

## Step 6: Wiring It All Together

```python
async def main():
    gateway = LLMGateway(providers={
        "openai": RateLimitedProvider(
            OpenAIProvider(api_key="sk-...", model="gpt-4o"),
            rpm=500, max_concurrent=10,
        ),
        "anthropic": RateLimitedProvider(
            AnthropicProvider(api_key="sk-ant-...", model="claude-3-opus"),
            rpm=300, max_concurrent=5,
        ),
        "local": RateLimitedProvider(
            LocalProvider(model="llama-3-70b", endpoint="http://localhost:8080"),
            rpm=1000, max_concurrent=20,
        ),
    })

    async with gateway:
        result = await gateway.complete(
            messages=[{"role": "user", "content": "Explain async Python in 3 sentences."}],
            strategy=Strategy.FASTEST,
            timeout=15.0,
        )
        print(f"Provider: {result['provider']}")
        print(f"Response: {result['content']}")
```

## Error Handling Flow

```
Request arrives
    │
    ▼
Check rate limit (TokenBucket)
    │
    ▼
Acquire semaphore slot
    │
    ▼
Fan out to all providers (TaskGroup or asyncio.wait)
    │
    ├── Provider A ──timeout 15s──▶ timeout → marked failed
    ├── Provider B ──response────▶ winner! cancel rest
    └── Provider C ──error───────▶ logged, excluded from results
    │
    ▼
If no winner: return fallback / raise
If winner: return result with provider metadata
```

## Production Considerations

### Circuit Breaker

A provider that has failed N times in a window should be temporarily removed from the race:

```python
class CircuitBreaker:
    def __init__(self, threshold: int = 3, window: float = 60.0):
        self.threshold = threshold
        self.window = window
        self._failures: list[float] = []

    def is_open(self) -> bool:
        now = time.monotonic()
        self._failures = [t for t in self._failures if now - t < self.window]
        return len(self._failures) >= self.threshold

    def record_failure(self) -> None:
        self._failures.append(time.monotonic())
```

The gateway checks `is_open()` before including a provider in the fan-out.

### Retry with Backoff

For transient failures, retry individual providers before falling back:

```python
async def _call_with_retry(
    provider: RateLimitedProvider,
    messages: list,
    max_retries: int = 2,
) -> str:
    for attempt in range(max_retries + 1):
        try:
            return await provider.complete(messages)
        except Exception:
            if attempt < max_retries:
                await asyncio.sleep(2 ** attempt)  # exponential backoff
            else:
                raise
```

### Provider Priority

For the `best` strategy, define an ordered list:

```python
BEST_ORDER = ["anthropic", "openai", "local"]

async def _best(self, messages: list, timeout: float) -> dict:
    results = await self._all(messages, timeout)
    for name in BEST_ORDER:
        if name in results["results"] and not results["results"][name].startswith("["):
            return {"provider": name, "content": results["results"][name], "strategy": "best"}
    raise RuntimeError("No provider returned a valid response")
```

### Observability

Every gateway call should emit structured logs:

```python
import structlog

logger = structlog.get_logger()

# Inside _race():
logger.info("gateway.fan_out", providers=list(tasks.keys()))
logger.info("gateway.result", provider=name, latency=time.monotonic() - start)
```

Feed these into your observability stack for latency distributions per provider, error rates, and circuit-breaker state.

## Tradeoff Analysis

| Decision | Choice | Rationale |
|---|---|---|
| Fan-out primitive | `asyncio.wait(FIRST_COMPLETED)` for race, `asyncio.gather` for collect-all | Race needs first-result semantics; gather is simpler for collect-all |
| Error handling | Per-provider exception catch, not TaskGroup | Partial success is expected; one provider failing should not cancel others |
| Rate limiting | Token bucket + semaphore | Token bucket controls rate, semaphore controls concurrency — orthogonal concerns |
| Streaming | Async generator + `as_completed` | Natural fit for real-time token delivery |
| Lifecycle | `__aenter__` / `__aexit__` per provider | Guarantees connection cleanup even on exception |

## Interview Takeaway

This gateway is a microcosm of the async patterns interviewers want to see a Lead AI Engineer command:

1. **Concurrent fan-out** to multiple providers reduces latency from sum-of-all to max-of-all.
2. **Rate limiting** (both concurrency and rate) prevents provider-side errors.
3. **Timeout enforcement** prevents cascading hangs.
4. **Streaming** enables real-time UX and early-exit optimisation.
5. **Context managers** ensure clean resource lifecycle across provider clients.
6. **Structured concurrency** (via `TaskGroup` or careful `asyncio.wait` usage) ensures no orphaned tasks.
7. **Circuit breakers and retries** add production resilience beyond basic async patterns.

In an interview, start by drawing the architecture diagram above. Then walk through a race scenario: "The gateway sends concurrent requests to three providers. Anthropic responds first. The gateway immediately cancels the OpenAI and local calls, returns Anthropic's response, and logs the latency comparison. If Anthropic had timed out, the gateway would surface OpenAI's response instead. No provider is a single point of failure."

## Files Produced

```
artifacts/s03e01-concurrent-llm-calls-asyncio-gather.md
artifacts/s03e02-streaming-llm-responses-async-generators.md
artifacts/s03e03-rate-limiting-asyncio-semaphore.md
artifacts/s03e04-timeout-cancellation-patterns.md
artifacts/s03e05-async-context-managers-llm-client.md
artifacts/s03e06-taskgroup-vs-asyncio-gather.md
artifacts/s03e07-resilient-multi-provider-llm-gateway.md
```

# Rate Limiting API Calls with `asyncio.Semaphore`

LLM APIs enforce rate limits — tokens per minute (TPM), requests per minute (RPM), or both. Exceed them and you get HTTP 429 responses. Retry logic helps, but prevention is better than cure.

In agent workloads, the problem is acute. An agent loop can fan out to 10 parallel LLM calls in a single turn. Without rate limiting, a 1-second burst of concurrent requests guarantees 429s. With rate limiting, you queue the excess and avoid the penalty.

`asyncio.Semaphore` is the simplest async-native rate limiter. It's not a full token-bucket algorithm, but for many agent workloads it's exactly what you need.

## The Problem

```python
# Naive — will 429 on any moderately concurrent workload
async def process_tickets(tickets: list[str]) -> list[str]:
    tasks = [classify_intent(t) for t in tickets]  # 100 concurrent calls
    return await asyncio.gather(*tasks)
```

## The Fix: Semaphore

```python
import asyncio

semaphore = asyncio.Semaphore(5)  # max 5 concurrent calls

async def rate_limited_classify(text: str) -> str:
    async with semaphore:
        return await classify_intent(text)

async def process_tickets(tickets: list[str]) -> list[str]:
    tasks = [rate_limited_classify(t) for t in tickets]
    return await asyncio.gather(*tasks)
```

The semaphore acts as a gate: at most 5 coroutines can hold the `async with semaphore` lock at any time. The rest queue up and acquire it as others finish.

## Semaphore for Per-API Limits

In a multi-provider gateway, each provider has different limits. Create one semaphore per client:

```python
class RateLimitedClient:
    def __init__(self, model: str, max_concurrent: int = 5):
        self.model = model
        self._sem = asyncio.Semaphore(max_concurrent)

    async def complete(self, messages: list) -> str:
        async with self._sem:
            resp = await client.chat.completions.create(
                model=self.model,
                messages=messages,
            )
            return resp.choices[0].message.content

gpt4_client = RateLimitedClient("gpt-4o", max_concurrent=5)
claude_client = RateLimitedClient("claude-3-opus", max_concurrent=3)
```

Now you can safely fan out within each client's limit.

## Where Semaphore Falls Short

A semaphore limits **concurrency** — how many requests can be in-flight at once. It does not limit **rate** — requests per second or tokens per minute. For example, if each request takes 100ms, a semaphore(5) allows 50 requests/second. If each request takes 10s, the same semaphore allows 0.5 requests/second.

When you need a true rate limit (e.g., 10 requests per minute regardless of latency), you need a sliding-window or token-bucket implementation:

```python
import time

class TokenBucket:
    def __init__(self, rate: float, capacity: int):
        self.rate = rate          # tokens per second
        self.capacity = capacity  # max tokens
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
            await asyncio.sleep(self._wait_time())

    def _wait_time(self) -> float:
        return (1 - self.tokens) / self.rate if self.tokens < 1 else 0.0

bucket = TokenBucket(rate=10, capacity=10)  # 10 req/s, burst of 10

async def rate_limited_call(text: str) -> str:
    await bucket.acquire()
    return await classify_intent(text)
```

## Combining Semaphore with Token Bucket

For production, use both: a semaphore to bound concurrency (prevent connection pool exhaustion) and a token bucket to bound rate (prevent 429s):

```python
class ProductionRateLimiter:
    def __init__(self, rpm: int, max_concurrent: int):
        self._sem = asyncio.Semaphore(max_concurrent)
        self._bucket = TokenBucket(rate=rpm / 60, capacity=rpm // 60)

    async def __call__(self, coro_factory):
        await self._bucket.acquire()
        async with self._sem:
            return await coro_factory()
```

## Semaphore in the Agent Loop

In a real agent, the LLM caller sits inside the tool-calling loop. Without rate limiting, a burst of parallel tool results (each requiring another LLM call) can cascade into 429s:

```python
class Agent:
    def __init__(self):
        self._rate_limiter = ProductionRateLimiter(rpm=30, max_concurrent=3)

    async def _call_llm(self, messages: list) -> str:
        return await self._rate_limiter(
            lambda: client.chat.completions.create(..., messages=messages)
        )

    async def step(self, messages: list) -> str:
        response = await self._call_llm(messages)
        # parse tool calls, execute tools, recurse...
```

## Common Mistakes

- **Creating a new Semaphore per request**: `async with asyncio.Semaphore(5)` — this creates a new semaphore each time, defeating the purpose. Create it once and reuse it.
- **Not distinguishing concurrent vs rate**: Concurrency limiting ≠ rate limiting. Know which you need.
- **Setting max_concurrent too high relative to API limits**: If your API allows 60 RPM and each call takes 1s, a semaphore(60) is fine (you'll never exceed 60 concurrent anyway). But if calls take 100ms, semaphore(60) allows 600 RPM — a 10x overage.

## Interview Takeaway

A Lead AI Engineer should be able to:

- Explain the difference between concurrency limiting and rate limiting.
- Implement both `asyncio.Semaphore` and a token-bucket rate limiter.
- Design a production rate-limiter that combines both.
- Reason about burst behaviour and API-specific limits in a multi-provider system.

Rate limiting prevents server-side errors. The next pattern handles the opposite problem: preventing client-side hangs with timeouts and cancellation.

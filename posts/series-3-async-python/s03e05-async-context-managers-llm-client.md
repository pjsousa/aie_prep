# Async Context Managers for LLM Client Lifecycles

Every LLM client you create has a lifecycle: it needs to be initialised (connection pool, auth tokens), used (make API calls), and cleaned up (close connections, flush logs, revoke tokens). In synchronous code, you use `__enter__` / `__exit__`. In async code, you use `__aenter__` / `__aexit__` — and you control the lifecycle with `async with`.

This pattern is especially important for agent workloads because:

- **Connection pools are expensive**: Creating a new HTTP session per request is wasteful. Reuse sessions across the agent's lifetime.
- **Auth tokens expire**: An agent might run for minutes or hours. The client must refresh tokens transparently.
- **Cleanup must be reliable**: Leaving dangling connections in a long-running agent worker is a memory leak and a socket leak.

## The Problem: Leaky Lifecycles

```python
# BAD: creates a new connection pool for every request
async def call_llm(messages: list) -> str:
    async with httpx.AsyncClient() as http_client:
        # ... use http_client for OpenAI call
    return result
```

If this function is called 1000 times, it creates and tears down 1000 connection pools. That's wasted overhead and socket churn.

## The Fix: Async Context Manager on the Client

```python
import httpx
from openai import AsyncOpenAI
from collections.abc import AsyncIterator

class LLMClient:
    def __init__(self, api_key: str, model: str = "gpt-4o"):
        self._api_key = api_key
        self._model = model
        self._http_client: httpx.AsyncClient | None = None
        self._openai_client: AsyncOpenAI | None = None

    async def __aenter__(self) -> "LLMClient":
        self._http_client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        self._openai_client = AsyncOpenAI(
            api_key=self._api_key,
            http_client=self._http_client,
        )
        return self

    async def __aexit__(self, *args) -> None:
        if self._openai_client:
            await self._openai_client.close()
        if self._http_client:
            await self._http_client.aclose()

    async def complete(self, messages: list) -> str:
        resp = await self._openai_client.chat.completions.create(
            model=self._model,
            messages=messages,
        )
        return resp.choices[0].message.content

# Usage
async with LLMClient(api_key="sk-...") as client:
    result = await client.complete([{"role": "user", "content": "Hello"}])
    # Client is auto-closed here
```

## Async Generator-Based Lifecycle (`@asynccontextmanager`)

For simpler cases, use `@asynccontextmanager` to avoid writing a class:

```python
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

@asynccontextmanager
async def openai_client(api_key: str) -> AsyncIterator[AsyncOpenAI]:
    http_client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
    client = AsyncOpenAI(api_key=api_key, http_client=http_client)
    try:
        yield client
    finally:
        await client.close()
        await http_client.aclose()

# Usage
async with openai_client("sk-...") as client:
    result = await client.chat.completions.create(...)
```

This is less code and works well when you have a thin wrapper. The class-based approach is better when the client has internal state (rate limiters, retry counters, token caches).

## Token Refresh Pattern

For providers that use OAuth2 tokens with short expiry, the context manager can handle transparent refresh:

```python
import time
import httpx

class AuthRefreshClient:
    def __init__(self, client_id: str, client_secret: str):
        self._client_id = client_id
        self._client_secret = client_secret
        self._token: str | None = None
        self._token_expiry: float = 0.0

    async def _refresh_token(self) -> None:
        async with httpx.AsyncClient() as http:
            resp = await http.post(
                "https://auth.example.com/token",
                json={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "grant_type": "client_credentials",
                },
            )
            data = resp.json()
            self._token = data["access_token"]
            self._token_expiry = time.monotonic() + data["expires_in"] - 60  # 60s buffer

    async def __aenter__(self) -> "AuthRefreshClient":
        await self._refresh_token()
        self._http_client = httpx.AsyncClient()
        return self

    async def __aexit__(self, *args) -> None:
        await self._http_client.aclose()

    async def _ensure_token(self) -> None:
        if time.monotonic() >= self._token_expiry:
            await self._refresh_token()

    async def complete(self, messages: list) -> str:
        await self._ensure_token()
        # use self._token in authorization header
        ...
```

## Lifecycle Composition

When your agent uses multiple providers, compose their lifecycles:

```python
class AgentRuntime:
    def __init__(self, config: dict):
        self._config = config
        self._openai: LLMClient | None = None
        self._anthropic: LLMClient | None = None

    async def __aenter__(self) -> "AgentRuntime":
        self._openai = await LLMClient(self._config["openai_key"]).__aenter__()
        self._anthropic = await LLMClient(self._config["anthropic_key"]).__aenter__()
        return self

    async def __aexit__(self, *args) -> None:
        await self._openai.__aexit__(*args)
        await self._anthropic.__aexit__(*args)

    async def run(self, prompt: str) -> str:
        result = await self._openai.complete([{"role": "user", "content": prompt}])
        return result
```

Note: the `__aenter__` / `__aexit__` manual calls shown above are for illustration. In practice, use `asyncio.gather` to parallelise cleanup:

```python
async def __aexit__(self, *args) -> None:
    await asyncio.gather(
        self._openai.__aexit__(*args),
        self._anthropic.__aexit__(*args),
    )
```

## AsyncExitStack: Dynamic Lifecycle Management

When the set of clients is dynamic (e.g., created based on user configuration), use `AsyncExitStack`:

```python
from contextlib import AsyncExitStack

async def run_agent(providers: list[str], api_keys: dict[str, str]) -> str:
    stack = AsyncExitStack()
    clients = {}
    for provider in providers:
        client = LLMClient(api_keys[provider])
        await stack.enter_async_context(client)
        clients[provider] = client

    # All clients are managed — they will be cleaned up on exit
    result = await clients["openai"].complete(...)

    await stack.aclose()  # clean up all clients in reverse order
    return result
```

`AsyncExitStack` is invaluable when you don't know at construction time what resources you'll need.

## Common Mistakes

- **Not implementing `__aexit__` at all**: The client opens connections but never closes them. In long-running workers, this causes file descriptor exhaustion.
- **`__aexit__` swallowing exceptions**: `__aexit__` receives `(exc_type, exc_val, exc_tb)`. If cleanup fails, you should log it but not suppress the original exception unless you mean to.
- **Double initialization**: Calling `__aenter__` twice on the same instance. Guard against this with a flag:
  ```python
  async def __aenter__(self):
      if self._started:
          return self
      self._started = True
      ...
  ```

## Interview Takeaway

A Lead AI Engineer should be able to:

- Design async context managers for LLM clients with proper setup/teardown.
- Implement transparent auth token refresh inside the lifecycle.
- Compose multiple client lifecycles using `AsyncExitStack`.
- Explain the difference between `@asynccontextmanager` and class-based `__aenter__`/`__aexit__`.
- Reason about socket exhaustion and connection pooling in long-lived agent workers.

Context managers handle single-client lifecycles. The next post tackles structured concurrency: Python 3.11's `TaskGroup` and how it changes the way we think about parallel work.

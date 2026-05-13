# Timeout and Cancellation Patterns for Reliable Agents

Agents hang. An LLM call might never complete (network partition, provider outage, runaway reasoning chain). A tool call might deadlock. Without timeout and cancellation, a hung agent blocks an entire pipeline, consumes a server thread, and frustrates users — silently.

In production agent systems, every external call must have a timeout, and every long-running operation must be cancellable. This is not optional. This post covers the async-native patterns for enforcing deadlines, cancelling tasks, and cleaning up cleanly.

## The Hardest Problem: Why Agents Hang

Before the patterns, understand the failure modes:

- **LLM timeout**: The API is slow to respond (common during peak usage). The TCP connection stays open but no data arrives.
- **Infinite reasoning loop**: The agent generates tool calls, gets results, generates more tool calls, never producing a final answer. The loop runs until token limits.
- **Blocking tool call**: A tool calls a downstream API that hangs indefinitely.
- **Stream stuck mid-way**: A streaming response stops producing tokens but the connection remains open.

All of these present the same symptom: the coroutine never completes. Timeout is the cure.

## `asyncio.wait_for`: The Simplest Timeout

```python
import asyncio

async def call_llm_with_timeout(messages: list, timeout: float = 30.0) -> str:
    try:
        return await asyncio.wait_for(
            client.chat.completions.create(
                model="gpt-4o",
                messages=messages,
            ),
            timeout=timeout,
        )
    except asyncio.TimeoutError:
        return "[LLM call timed out — returning fallback]"
```

`wait_for` wraps a single awaitable and raises `TimeoutError` if it doesn't complete within the deadline. Under the hood, it schedules a cancellation of the underlying task.

## `asyncio.timeout` (Python 3.11+): The Context Manager Approach

Python 3.11 introduced a cleaner, context-manager-based API:

```python
async def call_llm_with_timeout(messages: list) -> str:
    try:
        async with asyncio.timeout(30.0):
            return await client.chat.completions.create(
                model="gpt-4o",
                messages=messages,
            )
    except asyncio.TimeoutError:
        return "[LLM call timed out]"
```

This reads more naturally and nests better when you have different timeout scopes:

```python
async def agent_loop(messages: list) -> str:
    try:
        async with asyncio.timeout(120.0):  # overall agent timeout
            while True:
                async with asyncio.timeout(10.0):  # per-turn timeout
                    response = await call_llm(messages)
                # check for tool calls and execute
    except asyncio.TimeoutError:
        return "[Agent loop timed out]"
```

The inner timeout resets each iteration. The outer timeout is a hard deadline for the entire loop.

## Task Cancellation: The Lower-Level Pattern

`asyncio.wait_for` and `asyncio.timeout` both work by cancelling the underlying task. You can do this directly with `Task.cancel()`:

```python
async def cancellable_llm_call(messages: list) -> str:
    task = asyncio.create_task(
        client.chat.completions.create(model="gpt-4o", messages=messages)
    )

    # Give it 30 seconds, then cancel
    done, pending = await asyncio.wait(
        {task},
        timeout=30.0,
        return_when=asyncio.FIRST_COMPLETED,
    )

    if task in pending:
        task.cancel()
        try:
            await task  # This will raise CancelledError
        except asyncio.CancelledError:
            return "[LLM call cancelled]"

    return task.result()
```

Direct `Task.cancel()` is useful when you need custom logic around the cancellation — e.g., logging the cancellation, running cleanup, or trying a fallback.

## The Cancellation Contract: Cleanup with `try/finally`

When a task is cancelled, `CancelledError` is raised inside the coroutine at the next `await` point. Any code can catch it — but the **correct** pattern is:

```python
async def call_with_cleanup(messages: list) -> str:
    try:
        return await client.chat.completions.create(...)
    except asyncio.CancelledError:
        # Clean up: close connections, release resources
        await cleanup()
        raise  # MUST re-raise — the cancellation must propagate
    except Exception:
        await cleanup()
        return "[fallback]"
```

Never swallow `CancelledError`. Always re-raise it. The event loop uses cancellation for shutdown, timeouts, and structured concurrency; swallowing it breaks those mechanisms.

## Graceful Cancellation: The `asyncio.shield` Pattern

Sometimes you must protect a critical section from cancellation — e.g., flushing a buffer, committing a state change, or writing an audit log:

```python
async def agent_step(messages: list) -> str:
    response = await asyncio.wait_for(
        call_llm(messages), timeout=30.0
    )

    # This must run even if cancellation was requested
    await asyncio.shield(_persist_audit_log(messages, response))

    return response
```

`asyncio.shield` prevents `CancelledError` from being raised inside the wrapped coroutine. Use it sparingly — shielding prevents timely shutdown.

## Timeouts in Multi-Provider Calls

When fanning out to multiple providers with `gather`, apply per-call timeouts and an overall timeout:

```python
async def multi_provider_call(prompt: str) -> list[str]:
    async def call_provider(name: str, model: str) -> str:
        try:
            async with asyncio.timeout(15.0):
                resp = await client.chat.completions.create(
                    model=model, messages=[{"role": "user", "content": prompt}]
                )
                return resp.choices[0].message.content
        except asyncio.TimeoutError:
            return f"[{name} timed out]"

    results = await asyncio.gather(
        call_provider("openai", "gpt-4o"),
        call_provider("anthropic", "claude-3-opus"),
        call_provider("google", "gemini-pro"),
        return_exceptions=True,
    )
    return results
```

Each provider has a 15-second individual timeout. The overall `gather` runs for the max of all three (~15s unless one fails fast).

## Production Pattern: Deadline Propagation

In distributed agent systems, timeouts should propagate. If a parent orchestrator has a 60-second timeout, child agent calls should have proportionally smaller timeouts:

```python
class DeadlineScope:
    def __init__(self, deadline: float):
        self._deadline = deadline

    async def __aenter__(self):
        self._task = asyncio.current_task()
        return self

    async def __aexit__(self, *args):
        pass

    def remaining(self) -> float:
        return max(0.0, self._deadline - asyncio.get_event_loop().time())

    async def child_call(self, timeout_fraction: float = 0.3) -> str:
        child_timeout = self.remaining() * timeout_fraction
        async with asyncio.timeout(child_timeout):
            return await some_api_call()
```

This prevents a child call from consuming the entire parent deadline and starving subsequent work.

## Common Mistakes

- **Setting timeouts too tight**: Production LLM p95 latency can be 5–10x the median. Set timeouts based on p99, not p50.
- **Not catching `TimeoutError` separately from other exceptions**: A timeout is different from an API error. Route them to different fallback logic.
- **Forgetting `asyncio.timeout` is Python 3.11+**: If your deployment targets 3.10, use `asyncio.wait_for`.
- **Shielding too broadly**: `asyncio.shield` around the entire agent loop prevents shutdown. Shield only the critical few hundred milliseconds.

## Interview Takeaway

A Lead AI Engineer should be able to:

- Implement `asyncio.timeout` for per-call and per-loop deadlines.
- Explain the cancellation contract (`CancelledError` must be re-raised).
- Design deadline propagation in a multi-step or multi-agent pipeline.
- Handle the interaction between `gather` and timeouts correctly.
- Use `asyncio.shield` appropriately for critical sections.

Timeouts prevent hangs. The next post covers another kind of lifecycle management — ensuring LLM clients clean up their connections and refresh their auth tokens automatically.

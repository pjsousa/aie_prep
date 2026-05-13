# TaskGroup vs `asyncio.gather`: Python 3.11+ Structured Concurrency

If you've been writing async Python with `asyncio.gather`, you've felt the pain: one failing task doesn't cancel the others, exceptions are hard to scope, and cleanup is manual. Python 3.11 introduced `TaskGroup` — a structured concurrency primitive that fixes these problems.

For agent systems, where you fan out to multiple LLM calls or tool executions that share a lifecycle, `TaskGroup` is a better default than `gather`. This post covers when to use which, and why `TaskGroup` matters for production reliability.

## The Problem with `gather`

```python
# What happens if classify_intent raises?
intent, entities, sentiment = await asyncio.gather(
    classify_intent(text),
    extract_entities(text),
    sentiment_score(text),
)
```

Three problems:

1. **Exception propagation**: The first exception propagates immediately. The other tasks keep running in the background — wasted tokens, wasted quota.
2. **No cancellation**: The still-running tasks are not cancelled. They complete silently and their results are discarded.
3. **No scoping**: There's no way to say "these tasks belong together and share a lifecycle."

## The Fix: `TaskGroup`

```python
import asyncio

async def process_message(text: str) -> dict:
    async with asyncio.TaskGroup() as tg:
        t1 = tg.create_task(classify_intent(text))
        t2 = tg.create_task(extract_entities(text))
        t3 = tg.create_task(sentiment_score(text))

    # All tasks are guaranteed complete (or cancelled) here
    return {
        "intent": t1.result(),
        "entities": t2.result(),
        "sentiment": t3.result(),
    }
```

What `TaskGroup` guarantees:

- **If any task raises, all other tasks are cancelled immediately.**
- **The `async with` block does not exit until all tasks are done** (either completed, raised, or cancelled).
- **Exceptions from multiple tasks are collected and re-raised as an `ExceptionGroup`.**

This is structured concurrency: the lifecycle of the child tasks is bound to the parent scope. You cannot forget to cancel them.

## ExceptionGroup: Handling Multiple Failures

When multiple tasks fail, `TaskGroup` raises an `ExceptionGroup`:

```python
async with asyncio.TaskGroup() as tg:
    t1 = tg.create_task(fail_with("A"))
    t2 = tg.create_task(fail_with("B"))

# ExceptionGroup: 2 exceptions raised
```

Handle it with `except*` (Python 3.11+):

```python
try:
    async with asyncio.TaskGroup() as tg:
        t1 = tg.create_task(classify_intent(text))
        t2 = tg.create_task(extract_entities(text))
        t3 = tg.create_task(sentiment_score(text))
except* ValueError as eg:
    print(f"Value errors: {eg.exceptions}")
except* KeyError as eg:
    print(f"Key errors: {eg.exceptions}")
```

`except*` lets you handle different exception types from different tasks in separate blocks.

## `gather` vs `TaskGroup`: Decision Matrix

| Scenario | Use |
|---|---|
| Tasks are truly independent; partial failure is acceptable | `gather` with `return_exceptions=True` |
| Tasks share a lifecycle; one failure should abort all | `TaskGroup` |
| You need the first N results, not all | `asyncio.wait` or `as_completed` |
| You need fine-grained control over cancellation timing | `Task.create` + manual management |
| You must support Python < 3.11 | `gather` + manual cancellation |

## Agent Example: Fan-Out with Fail-Fast

```python
class Agent:
    def __init__(self):
        self.client = AsyncOpenAI()

    async def _evaluate_strategies(self, context: str) -> list[str]:
        strategies = [
            "aggressive", "conservative", "creative"
        ]

        async with asyncio.TaskGroup() as tg:
            tasks = {
                s: tg.create_task(self._evaluate_strategy(s, context))
                for s in strategies
            }

        # If ANY strategy evaluation fails, all are cancelled
        return {s: tasks[s].result() for s in strategies}

    async def _evaluate_strategy(self, strategy: str, context: str) -> str:
        resp = await self.client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "system", "content": f"Evaluate with {strategy} approach."},
                {"role": "user", "content": context},
            ],
        )
        return resp.choices[0].message.content
```

If one strategy evaluation fails (API error, timeout), TaskGroup cancels the other two immediately. No wasted LLM calls. With `gather`, the other two would keep running.

## Nested TaskGroups: Hierarchical Cancellation

`TaskGroup` supports nesting. A parent cancellation cascades to all children:

```python
async def agent_pipeline(query: str) -> str:
    async with asyncio.TaskGroup() as pipeline_group:
        # Phase 1: parallel research
        phase1 = pipeline_group.create_task(_research_phase(query))

        # Phase 2: synthesis (depends on phase1)
        phase2 = pipeline_group.create_task(_synthesis_phase(phase1))

    return phase2.result()
```

If `_research_phase` fails, `_synthesis_phase` is cancelled. If `_synthesis_phase` fails, `_research_phase` is cancelled (if still running). The entire pipeline is atomically success-or-failure.

## When `gather` Is Still the Right Choice

`TaskGroup` is not a universal replacement. Use `gather` when:

1. **Partial results are acceptable**. Some LLM calls may fail, but you still want the ones that succeed.
2. **You need `return_exceptions=True`**. `TaskGroup` always raises on error. There's no built-in "collect exceptions as values" mode.
3. **You have heterogenous tasks with different criticality**. E.g., the main LLM call must succeed; telemetry can fail silently.

```python
results = await asyncio.gather(
    critical_llm_call(query),    # must succeed
    telemetry_log(user_id),      # can fail silently
    optional_enrichment(query),  # nice to have
    return_exceptions=True,
)
```

## Migration Path: `gather` → `TaskGroup`

Start by replacing `gather` with `TaskGroup` in new code. For existing code, migrate opportunistically:

```python
# OLD
results = await asyncio.gather(*tasks)

# NEW
async with asyncio.TaskGroup() as tg:
    wrapped = [tg.create_task(t) for t in tasks]
results = [t.result() for t in wrapped]
```

The functional change: `TaskGroup` cancels remaining tasks on first failure. If your old code assumed partial runs (tasks completing after the first exception), the migration will surface bugs — which is exactly the point.

## Common Mistakes

- **Accessing `.result()` before the `async with` block exits**: `TaskGroup` guarantees all tasks are done when the block exits. Access `.result()` **after** the block, not inside it.
- **Assuming `gather` order preservation**: `TaskGroup` doesn't guarantee completion order either — but both preserve the order of `.result()` calls.
- **Forgetting `except*` is Python 3.11+**: If you target 3.10, stick with `gather` and manual cancellation, or use the `exceptiongroup` backport package.

## Interview Takeaway

A Lead AI Engineer should be able to:

- Explain structured concurrency and why it matters for agent systems.
- Compare `gather` vs `TaskGroup` on error semantics, cancellation, and scope.
- Use `except*` to handle `ExceptionGroup` correctly.
- Decide which pattern fits a given fan-out scenario.
- Articulate the migration path from `gather` to `TaskGroup`.

This post completes the async building blocks. The final showcase post ties everything together: concurrency, streaming, rate limiting, timeouts, context managers, and structured concurrency — all in one production-grade multi-provider LLM gateway.

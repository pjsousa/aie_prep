# Concurrent LLM Calls with `asyncio.gather`: The Foundation

Agent systems spend most of their time waiting — waiting for LLM responses, waiting for tool calls, waiting for API rate-limit windows. The single biggest latency optimisation you can make as an AI Engineer is identifying which of those waits can happen in parallel.

In an agent loop, the critical path often looks like this: call an LLM, call a tool, call another LLM with the tool output. But many agent workflows have **fan-out** points — moments where you need to call multiple LLMs simultaneously (e.g., evaluating the same prompt with different models, or asking several specialist agents) or call multiple independent tools. Naively doing these sequentially multiplies your latency by the number of calls. Concurrent execution flattens it to the slowest single call.

`asyncio.gather` is the simplest, most widely available tool for this job. This post covers when and how to use it, what can go wrong, and how a Lead AI Engineer should reason about concurrency in agent workloads.

## The Basic Pattern

The signature is straightforward:

```python
import asyncio

results = await asyncio.gather(
    call_llm("gpt-4", prompt_a),
    call_llm("gpt-4", prompt_b),
    call_llm("claude-3", prompt_c),
)
```

All three coroutines are scheduled concurrently. `gather` returns a list of results in the same order as the input coroutines. If one call takes 2s, another 3s, and another 1s, the total wall time is ~3s — the max, not the sum.

### A Realistic Agent Example

```python
import asyncio
from openai import AsyncOpenAI

client = AsyncOpenAI()

async def classify_intent(text: str) -> str:
    resp = await client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": "Classify intent as: billing, tech_support, general"},
            {"role": "user", "content": text},
        ],
    )
    return resp.choices[0].message.content.strip()

async def extract_entities(text: str) -> dict:
    resp = await client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": "Extract all entities as JSON."},
            {"role": "user", "content": text},
        ],
    )
    return resp.choices[0].message.content.strip()

async def sentiment_score(text: str) -> str:
    resp = await client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": "Return sentiment: positive, negative, or neutral."},
            {"role": "user", "content": text},
        ],
    )
    return resp.choices[0].message.content.strip()

async def process_message(text: str) -> dict:
    intent_task = classify_intent(text)
    entity_task = extract_entities(text)
    sentiment_task = sentiment_score(text)

    intent, entities, sentiment = await asyncio.gather(
        intent_task, entity_task, sentiment_task
    )
    return {"intent": intent, "entities": entities, "sentiment": sentiment}
```

Instead of three sequential LLM calls (~6–9s), this runs all three concurrently (~2–3s wall time). For a chat agent, that's the difference between a snappy response and a user walking away.

## Error Handling: The Pitfall Most People Miss

`gather` has a default behaviour that surprises many: if **any** task raises an exception, all still-running tasks are **not** cancelled — and the exception is propagated at the point of `await gather(...)`. The unfinished tasks keep running in the background. This is a resource leak and can cause subtle bugs.

```python
# BAD: if classify_intent raises, entity_task and sentiment_task
# continue running in the background, wasting quota and tokens
try:
    intent, entities, sentiment = await asyncio.gather(
        classify_intent(text),
        extract_entities(text),
        sentiment_score(text),
    )
except Exception:
    # entity_task and sentiment_task are still running!
    pass
```

**Fix 1: `return_exceptions=True`** — convert exceptions into result values:

```python
results = await asyncio.gather(
    classify_intent(text),
    extract_entities(text),
    sentiment_score(text),
    return_exceptions=True,
)

intent, entities, sentiment = results
if isinstance(intent, Exception):
    # handle intent failure
    intent = "unknown"
if isinstance(entities, Exception):
    entities = {}
if isinstance(sentiment, Exception):
    sentiment = "neutral"
```

**Fix 2: Explicit cancellation.** Wrap each call in a task, gather with `return_exceptions=True`, and cancel remaining tasks on first fatal failure. Or migrate to `TaskGroup` (covered in a later post in this series).

## When NOT to Use `gather`

`gather` is the right tool when all calls are **independent** and you want **all** results. It is NOT the right tool when:

- **You need the first result, not all results.** Use `asyncio.wait` with `FIRST_COMPLETED` or `asyncio.as_completed` for streaming-style consumption.
- **Calls are dependent.** If call B needs A's output, `gather` buys you nothing.
- **You have different error semantics.** If one failing call should cancel all others, consider `asyncio.TaskGroup` (Python 3.11+).
- **You have hundreds or thousands of calls.** `gather` schedules everything at once. Use `asyncio.Semaphore` or create tasks in a controlled loop.

## Concurrency Is Not Parallelism

On a single-threaded asyncio event loop, all three calls run on the same thread. The concurrency comes from each call yielding control during I/O waits (network requests to the LLM API). This is fine — LLM calls are I/O-bound. If you had CPU-bound work (e.g., tokenising a large corpus), you'd need `concurrent.futures.ProcessPoolExecutor` instead.

## Interview Takeaway

A Lead AI Engineer should be able to draw the latency comparison on a whiteboard:

```
Sequential:  A —2s—> B —2s—> C —2s—>  total = 6s
Concurrent:  A ──2s──┐
             B ──2s──┤ total = 2s (max)
             C ──2s──┘
```

Know `gather`, know `return_exceptions`, and know when `gather` is no longer the right tool. In the next post, we'll move from collecting all results to consuming results as they arrive — streaming with async generators.

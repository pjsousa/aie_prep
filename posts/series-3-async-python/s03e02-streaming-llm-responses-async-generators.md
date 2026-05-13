# Streaming LLM Responses with Async Generators

Users do not want to stare at a spinner while an agent thinks. Neither do calling systems waiting on an API. Streaming — delivering tokens as they are produced — is the difference between a chatbot that feels responsive and one that feels broken.

In agent workloads, streaming serves three purposes:

1. **User experience**: display tokens incrementally for a typewriter effect.
2. **Early exit**: stop generation mid-stream if the prefix matches a known pattern (e.g., "I cannot help with that").
3. **Composability**: pipe LLM output through streaming transformers (e.g., filter, format, guardrail-check) before final delivery.

Async generators (`async for`, `yield`) are Python's native tool for this. They let you produce a sequence of values over time without loading everything into memory, and they integrate naturally with asyncio's event loop.

## The Baseline: Sync Streaming

Most LLM SDKs support streaming via a synchronous generator or an async iterator. OpenAI's Python client exposes both:

```python
from openai import OpenAI

client = OpenAI()
stream = client.chat.completions.create(
    model="gpt-4o",
    messages=[{"role": "user", "content": "Write a haiku about async Python."}],
    stream=True,
)

for chunk in stream:
    delta = chunk.choices[0].delta.content or ""
    print(delta, end="")
```

This works, but it blocks the event loop. In an async agent, you need the non-blocking equivalent.

## Async Streaming with `async for`

Using the async client:

```python
from openai import AsyncOpenAI

client = AsyncOpenAI()

async def stream_llm(messages: list) -> None:
    stream = await client.chat.completions.create(
        model="gpt-4o",
        messages=messages,
        stream=True,
    )
    async for chunk in stream:
        delta = chunk.choices[0].delta.content or ""
        print(delta, end="")
```

The `async for` loop yields each chunk as it arrives from the network, without blocking the event loop. Other tasks can run between chunks.

## Building an Async Generator

To make streaming composable, wrap it in an async generator:

```python
from collections.abc import AsyncGenerator

async def stream_llm_tokens(
    messages: list,
    model: str = "gpt-4o",
) -> AsyncGenerator[str, None]:
    stream = await client.chat.completions.create(
        model=model,
        messages=messages,
        stream=True,
    )
    async for chunk in stream:
        token = chunk.choices[0].delta.content or ""
        if token:
            yield token
```

Now callers can consume tokens incrementally:

```python
async for token in stream_llm_tokens(messages):
    print(token, end="", flush=True)
```

Or collect all tokens into a single string:

```python
tokens = [token async for token in stream_llm_tokens(messages)]
full_text = "".join(tokens)
```

## Streaming + Early Exit

The real power of async generators is mid-stream control. You can inspect partial output and abort early:

```python
async def stream_with_guardrail(
    messages: list,
) -> AsyncGenerator[str, None]:
    buffer = ""
    async for token in stream_llm_tokens(messages):
        buffer += token
        # Early exit on refusal pattern
        if "I cannot" in buffer or "I'm unable" in buffer:
            yield f"\n\n[Guardrail triggered — response blocked]\n"
            return  # stops the generator
        yield token
```

This saves tokens and latency. Without streaming, you'd pay for the full refusal generation before seeing it.

## Composing Generators: The Pipeline Pattern

Async generators compose like Unix pipes. You can chain them:

```python
async def capitalize_stream(
    source: AsyncGenerator[str, None],
) -> AsyncGenerator[str, None]:
    async for token in source:
        yield token.upper()

async def batch_stream(
    source: AsyncGenerator[str, None],
    buffer_size: int = 5,
) -> AsyncGenerator[list[str], None]:
    batch: list[str] = []
    async for token in source:
        batch.append(token)
        if len(batch) >= buffer_size:
            yield batch
            batch = []
    if batch:
        yield batch

# Usage
raw = stream_llm_tokens(messages)
capped = capitalize_stream(raw)
async for token in capped:
    print(token, end="", flush=True)
```

This is the async equivalent of a functional pipeline — each generator is a transformation stage.

## The `asyncio.as_completed` Pattern for Multi-Stream

When you stream from multiple LLMs and want to consume whichever produces tokens next:

```python
async def race_streams(prompts: list[str]) -> AsyncGenerator[tuple[str, str], None]:
    async def stream_for_model(model: str, prompt: str) -> AsyncGenerator[tuple[str, str], None]:
        async for token in stream_llm_tokens([{"role": "user", "content": prompt}], model=model):
            yield (model, token)

    tasks = [
        asyncio.create_task(collect_stream(stream_for_model(m, p)))
        for m, p in [("gpt-4o", prompts[0]), ("claude-3", prompts[1])]
    ]

    for coro in asyncio.as_completed(tasks):
        model, tokens = await coro
        yield model, tokens
```

`as_completed` yields results as tasks finish, not in input order. This is useful when you want to surface the fastest-responding model first.

## Common Mistakes

- **Yielding without `return`**: In an async generator, `return` (not `raise StopAsyncIteration`) terminates the generator cleanly.
- **Blocking inside the generator**: `time.sleep()` blocks the generator. Use `await asyncio.sleep()`.
- **Collecting before yielding**: Don't buffer the entire response in the generator — that negates the streaming benefit. Yield as soon as you have a token.
- **Missing `flush=True`**: In terminal output, `print(..., end="")` without `flush=True` buffers. Use `sys.stdout.write(token); sys.stdout.flush()` or `print(token, end="", flush=True)`.

## Interview Takeaway

Async generators turn LLM responses from discrete blobs into composable streams of tokens. A Lead AI Engineer should be able to:

- Write an `async def` generator that yields tokens as they arrive.
- Chain generators to build streaming pipelines (transform, filter, guardrail).
- Use `asyncio.as_completed` for multi-model streaming races.
- Explain when streaming matters and when it doesn't (short responses, non-interactive batch processing).

The next post addresses the elephant in the room: when you have concurrent calls, how do you avoid hammering the API and getting 429d?

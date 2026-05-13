# Streaming Tokens from LangGraph Agents

A user asks a question. The agent thinks, calls tools, retrieves data, and generates a response. Without streaming, the user stares at a spinner for 5-30 seconds before seeing anything. With streaming, tokens appear character by character, tool calls are visible as they happen, and the experience feels responsive.

LangGraph supports streaming at multiple levels: token-by-token LLM output, node-by-node execution events, and custom streaming from any node. This post covers all three and the patterns for building real-time agent UIs.

---

## Why Streaming Matters

- **Perceived latency.** Users perceive a 10-second stream as faster than a 2-second blank delay.
- **Transparency.** Users see the agent "thinking" — calling tools, searching, reasoning.
- **Early interaction.** Users can read partial output and decide to interrupt or refine.
- **Debugging.** Streaming events show exactly when each node executes and what it produces.

---

## Streaming Modes in LangGraph

LangGraph provides two stream modes plus an event API.

### 1. stream_mode="values"

Streams the full state after each node execution:

```python
async for chunk in graph.astream(
    input_data,
    config=config,
    stream_mode="values",
):
    # chunk is the full state dict after each node
    last_message = chunk["messages"][-1]
    print(f"Node completed. Last message: {last_message.content[:100]}")
```

Use case: you want the complete state after each step, not individual tokens.

### 2. stream_mode="updates"

Streams only the state **updates** returned by each node (the partial state dict):

```python
async for chunk in graph.astream(
    input_data,
    config=config,
    stream_mode="updates",
):
    # chunk is {"node_name": {"field": "value"}}
    for node_name, update in chunk.items():
        print(f"{node_name} updated: {update}")
```

Use case: lightweight streaming where you only care about what changed.

### 3. astream_events (the most powerful API)

Streams granular events — LLM tokens, tool calls, node starts, node ends:

```python
async for event in graph.astream_events(
    input_data,
    config=config,
    version="v1",
):
    event_type = event["event"]
    name = event.get("name", "")
    data = event.get("data", {})

    if event_type == "on_chat_model_stream":
        # Token-by-token LLM output
        token = data["chunk"].content
        print(token, end="", flush=True)

    elif event_type == "on_tool_start":
        print(f"\n[Tool: {data.get('name')}] Input: {data.get('input')}")

    elif event_type == "on_tool_end":
        print(f"\n[Tool result]: {data.get('output')[:100]}...")

    elif event_type == "on_chain_start" and name in graph.nodes:
        print(f"\n[Node start]: {name}")

    elif event_type == "on_chain_end" and name in graph.nodes:
        print(f"\n[Node end]: {name}")
```

---

## Streaming Tokens from a Specific Node

When you have a custom graph (not just the Agent Executor), you need to ensure the LLM node streams tokens. LangChain's `ChatModel` supports `.astream()` natively:

```python
async def reason_node(state: AgentState) -> dict:
    # Stream tokens from the LLM
    full_content = ""
    async for chunk in llm.astream(state["messages"]):
        full_content += chunk.content
        # In a real node, you'd yield tokens via the graph's event system
        # For custom streaming, see the "generator node" pattern below
        yield chunk  # NOT supported in standard nodes

    return {"messages": [AIMessage(content=full_content)]}
```

Standard nodes cannot yield intermediate tokens. For fine-grained streaming, use **generator nodes**.

---

## Generator Nodes: Custom Streaming Inside a Node

LangGraph v0.2+ supports **generator nodes** — async generator functions that yield intermediate results:

```python
from typing import AsyncGenerator

async def streaming_llm_node(state: AgentState) -> AsyncGenerator[dict, None]:
    """A generator node that streams LLM tokens as it produces them."""
    full_response = ""
    async for chunk in llm.astream(state["messages"]):
        full_response += chunk.content
        # Yield intermediate updates — these appear in astream_events
        yield {
            "partial_response": chunk.content,
            "tokens_so_far": len(full_response),
        }

    # Final return when the generator is exhausted
    yield {
        "messages": [AIMessage(content=full_response)],
        "tokens_so_far": len(full_response),
    }

# Register the generator node
graph.add_node("llm_reason", streaming_llm_node)
```

The generator yields dicts. Each yield triggers an event in `astream_events` with `event="on_chain_stream"`. The final yield sets the node's return value.

### Consuming generator node events

```python
async for event in graph.astream_events(input, config, version="v1"):
    if event["event"] == "on_chain_stream":
        data = event["data"]
        if "partial_response" in data:
            print(data["partial_response"], end="", flush=True)
```

---

## Streaming with the Agent Executor

The Agent Executor (from `create_react_agent`) supports streaming out of the box:

```python
agent = create_react_agent(model=llm, tools=tools)
app = agent.compile(checkpointer=MemorySaver())

async for event in app.astream_events(
    {"messages": [("user", "Write a poem about Python")]},
    config={"configurable": {"thread_id": "stream-demo"}},
    version="v1",
):
    if event["event"] == "on_chat_model_stream":
        token = event["data"]["chunk"].content
        print(token, end="", flush=True)
```

### Agent Executor event types

| Event | When | Data |
|-------|------|------|
| `on_chat_model_stream` | Every LLM token | `chunk.content` |
| `on_tool_start` | Before a tool call | `name`, `input` |
| `on_tool_end` | After a tool call | `output` |
| `on_chain_start` | Node begins | `name` (node name) |
| `on_chain_end` | Node ends | `outputs` |

---

## Building a Real-Time UI

A common pattern: WebSocket endpoint that streams events to a frontend.

```python
from fastapi import WebSocket, WebSocketDisconnect
import json

@app.websocket("/agent/ws")
async def agent_websocket(websocket: WebSocket):
    await websocket.accept()

    try:
        data = await websocket.receive_json()
        thread_id = data.get("thread_id", str(uuid4()))
        user_message = data["message"]

        config = {"configurable": {"thread_id": thread_id}}

        # Initial state
        await websocket.send_json({"type": "start", "thread_id": thread_id})

        async for event in app.astream_events(
            {"messages": [("user", user_message)]},
            config=config,
            version="v1",
        ):
            event_type = event["event"]

            if event_type == "on_chat_model_stream":
                token = event["data"]["chunk"].content
                if token:
                    await websocket.send_json({
                        "type": "token",
                        "content": token,
                    })

            elif event_type == "on_tool_start":
                await websocket.send_json({
                    "type": "tool_start",
                    "name": event["data"].get("name"),
                    "input": str(event["data"].get("input", "")),
                })

            elif event_type == "on_tool_end":
                await websocket.send_json({
                    "type": "tool_end",
                    "output": str(event["data"].get("output", "")),
                })

            elif event_type == "on_chain_end":
                # Check if this is the final node
                name = event.get("name", "")
                if name in app.nodes:
                    await websocket.send_json({
                        "type": "node_end",
                        "name": name,
                    })

        await websocket.send_json({"type": "done"})

    except WebSocketDisconnect:
        pass
```

The frontend receives real-time events and updates the UI: display tokens as they arrive, show tool calls as side panels, highlight active nodes.

---

## Streaming Metrics and Observability

Track streaming performance:

```python
@app.websocket("/agent/ws")
async def agent_websocket(websocket: WebSocket):
    start_time = time.monotonic()
    total_tokens = 0

    async for event in app.astream_events(...):
        if event["event"] == "on_chat_model_stream":
            total_tokens += 1

        # Send metrics every 0.5s
        if time.monotonic() - last_metric_time > 0.5:
            elapsed = time.monotonic() - start_time
            await websocket.send_json({
                "type": "metrics",
                "tokens_per_second": total_tokens / elapsed if elapsed > 0 else 0,
                "elapsed_seconds": elapsed,
                "tokens_so_far": total_tokens,
            })
```

---

## Streaming Strategies by Use Case

| Use Case | Stream Mode | Events to Listen For |
|----------|-------------|---------------------|
| Chat UI | `astream_events` v1 | `on_chat_model_stream` |
| Progress bar | `updates` | Node name changes |
| Debug trace | `values` | Full state after each node |
| Tool-heavy agent | `astream_events` v1 | `on_tool_start`, `on_tool_end` |
| Custom node streaming | `astream_events` v1 | `on_chain_stream` |

---

## Common Mistakes

- **Using `ainvoke` instead of `astream`.** `ainvoke` blocks until the entire graph completes. Use `astream` or `astream_events` for real-time output.
- **Forgetting `version="v1"`.** The `astream_events` API requires this parameter. Without it, events are not emitted.
- **Not flushing output.** In synchronous contexts, tokens buffer. Use `flush=True` in `print()` or explicitly flush the output stream.
- **Streaming too many events.** `astream_events` produces many event types. Filter to only the ones your UI needs to avoid overwhelming the client.
- **Not handling the `on_chain_stream` event from generator nodes.** Generator nodes yield `on_chain_stream` events, not `on_chat_model_stream`. Listen for both.

---

## Interview Takeaway

Streaming is what makes an agent feel alive. A Lead AI Engineer should be able to compare stream modes (`values` vs `updates` vs `astream_events`), implement generator nodes for custom streaming, and design a WebSocket-based real-time UI. When asked "how does your agent handle real-time output?", the answer should cover token streaming, tool call visibility, and the event taxonomy (`on_chat_model_stream`, `on_tool_start`, `on_tool_end`).

In an FTSE 100 context, streaming is also a compliance feature — auditors can watch the agent's reasoning unfold in real time, and every token is traceable.

---

*Next in series: Tracing Agent Runs with LangSmith — observability for production agents.*

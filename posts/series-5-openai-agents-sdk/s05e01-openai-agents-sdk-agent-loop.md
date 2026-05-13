# The OpenAI Agents SDK Agent Loop: Simplicity by Design

The OpenAI Agents SDK wraps the agent loop into a `Runner.run()` call. No state graphs, no conditional edges, no manual node wiring. You define an `Agent` with instructions and tools, call `Runner.run()`, and the SDK handles the turn-by-turn reasoning internally. This design choice — implicit loop over explicit graph — is the single most important thing to understand when comparing the SDK with LangGraph.

## The Agent Primitive

Everything starts with the `Agent` class:

```python
from agents import Agent, Runner

research_agent = Agent(
    name="ResearchAgent",
    instructions="You are a research assistant. Search the web and summarize findings.",
    model="gpt-4o",
)
```

That's it. No state schema, no node definitions, no edge functions. The agent is a declaration of behavior. You hand it to the runner and the loop begins.

## The Loop: What Happens Inside `Runner.run()`

When you call `Runner.run(agent, input)`, the SDK executes this loop:

```python
result = await Runner.run(research_agent, "What is the latest on fusion energy?")
```

Under the hood, the SDK performs:

1. **LLM call** — Send the system instructions + conversation history to the model.
2. **Response inspection** — Check if the response contains `tool_calls`, `handoffs`, or a final message.
3. **Tool execution** — If tool calls are present, execute each tool, append results as new messages.
4. **Handoff evaluation** — If a handoff is requested (via `transfer_to_<agent>`), the SDK switches to the target agent and continues.
5. **Loop** — Go back to step 1 with the updated conversation.
6. **Termination** — When the model produces a final text response without tool calls or handoffs, return the `RunResult`.

Here is the pseudocode equivalent:

```python
async def agent_loop(agent, input_messages):
    messages = [{"role": "system", "content": agent.instructions}]
    messages.extend(input_messages)

    while True:
        response = await client.chat.completions.create(
            model=agent.model,
            messages=messages,
            tools=agent.get_tool_definitions(),
        )

        if response.choices[0].finish_reason == "stop":
            return response.choices[0].message.content

        if response.choices[0].finish_reason == "tool_calls":
            for tool_call in response.choices[0].message.tool_calls:
                result = await execute_tool(tool_call)
                messages.append({"role": "tool", ...})
            continue

        if response.choices[0].finish_reason == "handoff":
            agent = resolve_handoff_agent(response)
            messages.append({"role": "handoff", ...})
            continue
```

The SDK manages this completely. You never see the loop.

## What the SDK Exposes vs What LangGraph Makes You Build

| Concern | OpenAI Agents SDK | LangGraph |
|---|---|---|
| Loop definition | Implicit (`Runner.run`) | Explicit (`StateGraph` nodes + edges) |
| State management | Automatic (message list) | Custom state schema (`TypedDict`) |
| Tool routing | Automatic | Manual `ToolNode` + `add_condition` |
| Termination | Automatic (no tool calls) | Explicit `END` edge |
| Persistence | Not built-in | `Checkpointer` + thread config |
| Debugging | Trace viewer | Full state inspection at every step |

This is not a value judgment — it is a tradeoff. The SDK trades explicit control for speed of development. LangGraph trades simplicity for observability and custom routing.

## State: The Hidden Variable

Because the SDK keeps state as a flat message list, every turn is appended linearly. This works for straightforward tool-using agents. But it means you cannot:

- Interleave different state keys (e.g., separate "documents found" from "user intent")
- Conditionally skip turns based on structured fields
- Persist and resume mid-loop without replaying all messages

In LangGraph, state is a `TypedDict` you design. You decide what gets written, when, and where. The SDK's message list is simpler — and limiting.

## When the Implicit Loop Is the Right Choice

The SDK loop is ideal when:

- **Your agent follows a linear flow**: Take input, use tools, produce output. No branching.
- **You don't need persistence**: Stateless request-response fits the SDK model.
- **You want a single-file agent**: A 30-line script that "just works" for prototyping.
- **You are comparing frameworks in an interview**: The SDK loop is the baseline. LangGraph's graph is the alternative. Know both.

## When to Reach for LangGraph Instead

- You need **multi-turn conversations** with human-in-the-loop interrupts
- Your agent has **conditional branching** beyond tool calls
- You need **checkpointing** for long-running workflows
- You want **fine-grained state inspection** every loop iteration

## Interview Takeaway

The OpenAI Agents SDK agent loop is the "default" agent architecture: LLM → tools → LLM → tools → done. LangGraph is the "configurable" version where you control every step. When an interviewer asks "How does the OpenAI SDK agent loop work?", your answer should trace one iteration of the implicit loop and then immediately contrast it with LangGraph's explicit graph. That shows framework-level thinking, not just API memorization.

The kick-off prompt for this post: *"Core mental model. SDK's agent loop vs LangGraph's explicit state graph — a key comparison."*

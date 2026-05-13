# The LangGraph Agent Executor: How the Built-In Agent Loop Works

In the previous two posts, we built a ReAct graph manually — adding nodes for reasoning and tool execution, wiring a conditional edge, and creating a cycle. This is the foundation. But in production, you rarely need to hand-roll every piece. LangGraph ships a pre-built agent loop called the **Agent Executor**.

The Agent Executor wraps the standard ReAct pattern — LLM call, tool call, observe, repeat — into a single reusable graph. Understanding its internals, its configuration knobs, and its limitations is the difference between using it effectively and fighting it.

---

## What the Agent Executor Is

The Agent Executor is a `CompiledStateGraph` created by `create_react_agent`:

```python
from langgraph.prebuilt import create_react_agent

agent_executor = create_react_agent(
    model=llm,
    tools=[search_tool, calculator_tool],
    state_schema=AgentState,        # optional, defaults to MessagesState
    prompt=SYSTEM_PROMPT,           # optional system message
)
```

This single call creates a graph with approximately this internal structure:

```
  START
    │
    ▼
  __call_model__        ← node: LLM invocation
    │
    ▼
  __router__            ← conditional edge
    │
    ├── has tool_calls  → __execute_tools__  ──┐
    │                                           │
    └── no tool_calls   → END                   │
                                               │
                                      __execute_tools__
                                               │
                                      (back to __call_model__)
```

The three internal nodes `__call_model__`, `__execute_tools__`, and the implicit router node handle the full ReAct loop. You do not write nodes, edges, or routers.

---

## When to Use the Agent Executor

**Use it when** your agent follows the standard ReAct pattern: LLM reasons, calls tools, observes results, reasons again, and eventually responds. This covers the majority of single-agent use cases — Q&A bots, RAG agents, research assistants, code generation agents.

**Build custom when** you need:
- **Non-linear topologies** — multi-agent supervision, orchestrator-worker, parallel agents.
- **Custom state schemas** — beyond `MessagesState` (e.g., separate fields for tickets, orders, user profiles).
- **Human-in-the-loop** — though the Agent Executor supports interrupt, you often need custom interrupt points.
- **Specialised error handling** — per-tool retry logic, circuit breakers, fallback models.
- **Fine-grained checkpointing** — the Agent Executor checkpoints after every node, but you may want custom checkpoint strategies.

The decision at a Lead level: "Does this agent need a topology that deviates from ReAct?" If yes, build custom. If no, use the Agent Executor and save yourself 50 lines of boilerplate.

---

## Under the Hood: The Internal Graph

Let's peek inside the Agent Executor's compiled graph:

```python
# Inspect the internal structure
graph = create_react_agent(model=llm, tools=[search_tool])
for node_name in graph.nodes:
    print(node_name)
# Output: __call_model__, __execute_tools__
```

The graph has:
- `__call_model__` — invokes the LLM with the current message list and the tool definitions.
- `__execute_tools__` — iterates through any `tool_calls` on the last AI message, invokes each tool, and appends `ToolMessage` results to the state.

The router is not a node but a conditional edge on `__call_model__`:

```python
# Pseudocode of the internal routing logic
def _route_after_model(state: MessagesState) -> str:
    last = state["messages"][-1]
    if isinstance(last, AIMessage) and last.tool_calls:
        return "tools"      # __execute_tools__
    return END
```

The edge from `__execute_tools__` back to `__call_model__` is a normal edge. This creates the cycle.

---

## Configuration Parameters

The Agent Executor exposes several knobs:

### model

The LLM. Must support tool calling (tool calling API or function calling API). OpenAI, Anthropic, Google, and most open-source models via LangChain work.

```python
from langchain_openai import ChatOpenAI
model = ChatOpenAI(model="gpt-4o", temperature=0)
```

### tools

A list of LangChain tools. Each tool must have a `name`, `description`, and `args_schema` (Pydantic model). Tools can be functions decorated with `@tool`:

```python
from langchain_core.tools import tool

@tool
def search_knowledge_base(query: str) -> str:
    """Search the internal knowledge base for relevant documents."""
    return f"Results for: {query}"
```

### prompt

An optional system prompt prepended to the message list on each invocation:

```python
SYSTEM = "You are a customer support agent. Be concise and professional."
agent = create_react_agent(model, tools=[search_tool], prompt=SYSTEM)
```

### state_schema

By default, the Agent Executor uses `MessagesState`:

```python
class MessagesState(TypedDict):
    messages: Annotated[List[BaseMessage], operator.add]
```

You can extend it with additional fields:

```python
class CustomState(MessagesState):
    user_id: str
    ticket_id: str
    retries: int

agent = create_react_agent(model, tools=tools, state_schema=CustomState)
```

---

## Using the Agent Executor

```python
from langgraph.prebuilt import create_react_agent
from langgraph.checkpoint.memory import MemorySaver
from langchain_core.tools import tool

@tool
def get_weather(city: str) -> str:
    """Get the current weather for a city."""
    return f"Sunny, 22°C in {city}"

agent = create_react_agent(
    model=ChatOpenAI(model="gpt-4o"),
    tools=[get_weather],
    prompt="You are a helpful weather assistant.",
)

app = agent.compile(checkpointer=MemorySaver())

result = await app.ainvoke(
    {"messages": [("user", "What's the weather in London?")]},
    config={"configurable": {"thread_id": "weather-1"}},
)

for msg in result["messages"]:
    print(f"{msg.type}: {msg.content[:80]}")
```

### Streaming with the Agent Executor

```python
async for event in app.astream_events(
    {"messages": [("user", "Weather in London?")]},
    config={"configurable": {"thread_id": "weather-2"}},
    version="v1",
):
    if event["event"] == "on_chat_model_stream":
        print(event["data"]["chunk"].content, end="")
```

The Agent Executor handles streaming from the LLM natively through the `__call_model__` node.

---

## The ReAct Agent vs create_react_agent

LangGraph has two prebuilt agent classes:

| Feature | `create_react_agent` | `AgentExecutor` (legacy) |
|---------|---------------------|-------------------------|
| Status | Current (v0.2+) | Deprecated |
| Internal structure | Graph | Runnable sequence |
| Streaming | Native via graph streaming | Limited |
| Checkpointing | Full | Partial |
| Interrupt support | Yes (with `interrupt_before`) | No |
| Tool error handling | Configurable | Basic |

Always use `create_react_agent` for new code. The legacy `AgentExecutor` class is kept for backward compatibility and should not be used in new projects.

---

## Common Mistakes

- **Forgetting to compile.** `create_react_agent` returns a `StateGraph`, not a `CompiledStateGraph`. You must call `.compile()` before `ainvoke`.
- **Not adding a checkpointer.** Without a checkpointer, the Agent Executor works but cannot resume from interrupts or persist across turns.
- **Using incompatible models.** The model must support tool calling. Some local models (e.g., raw Llama 2) do not. Check `model.bind_tools()` works before building an agent.
- **Overriding the default state schema when you don't need to.** If you just need messages + tools, `MessagesState` is sufficient. Extending the state schema adds complexity.

---

## When the Agent Executor Is Not Enough

The Agent Executor is a single ReAct loop. Complex systems outgrow it:

- **Multi-agent systems** — a supervisor dispatches to specialist agents, each with their own tools.
- **Branching workflows** — a ticket is classified, then routed to tier-1, tier-2, or auto-resolve, each with different tools.
- **Stateful long-running processes** — an order fulfilment agent that spans hours or days with multiple human approvals.

For these, you build custom graphs using the primitives from posts 1 and 2. The Agent Executor becomes just one sub-graph in a larger system.

---

## Interview Takeaway

The Agent Executor is the fastest path from zero to a working ReAct agent. Use it as the default for single-agent, tool-using applications. When the interviewer asks "how would you build a tool-using agent", start with `create_react_agent`, then layer on customisation: state schema extension, prompt injection, streaming, checkpointing. Only reach for a custom graph build when the topology deviates from the standard ReAct loop.

Show that you know both: when to use the shortcut and when to build from scratch.

---

*Next in series: The Tool Node Pattern — connecting external tools to LangGraph's execution model.*

# Building Nodes and Conditional Edges with add_node and add_condition

The previous post built the mental model: LangGraph is a state machine with typed shared state, nodes, and edges. Now we write real code. This post focuses on the three registration methods that define every LangGraph graph — `add_node`, `add_edge`, and `add_conditional_edges` — and the routing logic that makes agents dynamic.

A Lead AI Engineer does not write spaghetti graphs. They design clean state transitions that are easy to trace, debug, and extend. The graph definition is the single source of truth for the agent's behaviour. Get this right, and every subsequent pattern (tool calling, checkpointing, human-in-the-loop) clicks into place.

---

## add_node: Registering a Processing Unit

Every node in the graph is a function — sync or async — with this signature:

```python
def node_function(state: StateSchema) -> dict:
    # read state, do work, return partial state update
    return {"field_to_update": new_value}
```

Or async:

```python
async def node_function(state: StateSchema) -> dict:
    result = await some_async_operation(state)
    return {"field_to_update": result}
```

Register it with `add_node`:

```python
from langgraph.graph import StateGraph

graph = StateGraph(AgentState)
graph.add_node("parse_input", parse_input_node)
graph.add_node("reason", reason_node)
graph.add_node("execute_tool", execute_tool_node)
graph.add_node("format_output", format_output_node)
```

### What add_node does

1. It wraps your function in LangGraph's internal `Node` type that handles checkpointing, error wrapping, and streaming.
2. It registers the node name in the graph's internal registry so edges can reference it.
3. It does **not** execute the function — compilation happens later.

### Node naming conventions

- Use `snake_case` node names. The framework uses these in trace output, error messages, and streaming events.
- Avoid `START` and `END` as node names — these are reserved constants.
- Keep names descriptive but short: `"reason"`, `"tool_executor"`, `"validator"`, `"output_formatter"`.

### What can go inside a node?

Anything. A node can call an LLM, query a database, run a Python function, make an HTTP request, or do nothing at all. The framework does not impose restrictions. However, production nodes should:

- **Be idempotent where possible.** If the graph retries a node after a crash, the node should not have irreversible side effects.
- **Return only the fields that changed.** Returning the full state is wasteful for checkpointing.
- **Handle errors gracefully.** Catch exceptions and set an error field in the returned dict rather than letting the exception propagate.

---

## add_edge: Wiring Unconditional Transitions

A normal edge says "when node A finishes, always go to node B."

```python
graph.add_edge(START, "parse_input")
graph.add_edge("parse_input", "reason")
graph.add_edge("format_output", END)
```

### The special nodes: START and END

`START` is the entry point. `END` terminates execution. Both are imported from `langgraph.graph`:

```python
from langgraph.graph import START, END
```

Every graph must have at least one edge from `START` to some node, and at least one path to `END`. If the graph has a cycle (e.g., tool → reason → tool), the cycle must have a conditional edge that eventually breaks to `END`.

### Multiple incoming edges

A node can have multiple incoming edges from different predecessors:

```python
graph.add_edge("parse_input", "reason")
graph.add_edge("tool_executor", "reason")
```

This means the `reason` node runs after either `parse_input` or `tool_executor` finishes. This is the core mechanism for building cycles — the tool executor routes back to the reason node for the next LLM call.

---

## add_conditional_edges: Dynamic Routing

This is where LangGraph earns its keep. Conditional edges inspect the current state and decide which node to run next.

```python
graph.add_conditional_edges(
    source="reason",            # the node that just ran
    path=router_function,       # function(state) -> str or list[str]
    path_map={                  # optional: maps return value → node name
        "call_tool": "execute_tool",
        "respond": "format_output",
        "max_retries": END,
        "error": "error_handler",
    },
)
```

### The router function

The router receives the full state and returns a string (the destination node name) or a list of strings (for fan-out):

```python
def router(state: AgentState) -> str:
    last_message = state["messages"][-1]

    # Check for tool calls from the LLM
    if hasattr(last_message, "tool_calls") and last_message.tool_calls:
        return "call_tool"

    # Check for errors
    if state.get("error"):
        return "error"

    # Check max retries
    if state.get("retries", 0) >= state.get("max_retries", 3):
        return "max_retries"

    # Default: respond to user
    return "respond"
```

### The path_map parameter

The `path_map` is optional. If omitted, the return value of the router must be the exact node name. With a map, you can change node names without modifying the router logic:

```python
def router(state) -> str:
    # returns "tool" | "end" | "retry"
    ...

graph.add_conditional_edges(
    "reason",
    router,
    {
        "tool": "execute_tool",
        "end": "format_output",
        "retry": "error_handler",
    },
)
```

### Fan-out with conditional edges

The `path` function can return a list of strings to fan out to multiple nodes:

```python
def fan_out_router(state) -> list[str]:
    tasks = []
    if state.get("needs_research"):
        tasks.append("research_agent")
    if state.get("needs_calculation"):
        tasks.append("calculator_agent")
    if state.get("needs_summary"):
        tasks.append("summary_agent")
    return tasks  # fan-out to multiple nodes
```

---

## A Complete Graph: ReAct with Conditional Routing

Let's wire up a minimal ReAct agent:

```python
from typing import TypedDict, Annotated, List
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver
from langchain_openai import ChatOpenAI
import operator

# ── State Schema ──
class AgentState(TypedDict):
    messages: Annotated[List[dict], operator.add]
    retries: int
    max_retries: int

# ── Nodes ──
llm = ChatOpenAI(model="gpt-4o")

async def reason(state: AgentState) -> dict:
    response = await llm.ainvoke(state["messages"])
    return {"messages": [response]}

async def tool_executor(state: AgentState) -> dict:
    for tool_call in state["messages"][-1].tool_calls:
        if tool_call["name"] == "search":
            result = {"result": "mock search result"}
            state["messages"].append({
                "role": "tool",
                "content": str(result),
                "tool_call_id": tool_call["id"],
            })
    return {"messages": state["messages"][-2:]}  # only return new messages

# ── Router ──
def after_reason(state: AgentState) -> str:
    last = state["messages"][-1]
    if hasattr(last, "tool_calls") and last.tool_calls:
        return "tool"
    return "respond"

# ── Build Graph ──
builder = StateGraph(AgentState)

builder.add_node("reason", reason)
builder.add_node("tool", tool_executor)

builder.add_edge(START, "reason")
builder.add_conditional_edges("reason", after_reason, {
    "tool": "tool",
    "respond": END,
})
builder.add_edge("tool", "reason")  # cycle back

# ── Compile ──
graph = builder.compile(checkpointer=MemorySaver())

# ── Run ──
result = await graph.ainvoke(
    {"messages": [{"role": "user", "content": "Search for LangGraph docs"}],
     "retries": 0, "max_retries": 3},
    config={"configurable": {"thread_id": "demo-1"}},
)
```

Note the cycle: `tool` has a normal edge back to `reason`, creating the ReAct loop. The conditional edge on `reason` is the only exit.

---

## Debugging Graph Definitions

Three techniques for debugging graphs in production:

### 1. Visualise the graph

```python
from IPython.display import Image, display

display(Image(graph.get_graph().draw_mermaid_png()))
```

LangGraph generates a Mermaid diagram. Use this in code reviews and design docs.

### 2. Trace node execution order

Enable LangSmith tracing to see the exact sequence of nodes executed:

```python
import os
os.environ["LANGSMITH_TRACING"] = "true"
os.environ["LANGSMITH_API_KEY"] = "your-key"
```

The trace shows every node invocation, its input state, output state, and duration.

### 3. Use the event stream

```python
async for event in graph.astream_events(
    input_data, config, version="v1"
):
    kind = event["event"]
    if kind == "on_chain_start" and event["name"] in graph.nodes:
        print(f"Entering node: {event['name']}")
    elif kind == "on_chain_end" and event["name"] in graph.nodes:
        print(f"Exiting node: {event['name']}")
```

---

## Common Mistakes

- **Forgetting to register the router's destinations.** If the router returns `"tool"` but `"tool"` is not registered with `add_node`, the graph will raise a `ValueError` at compile time. This is a good thing — catch invalid routes early.

- **Mutating state in the router.** The router should only read state, never write. If you need to update state based on routing logic, create a dedicated node for it.

- **Creating unreachable nodes.** If no edge ever leads to a node, it is dead code. The compiler does not warn about this. Use the Mermaid visualisation to check.

- **Using conditional edges where normal edges suffice.** If a transition is always the same (e.g., tool always goes back to reason), use `add_edge`. Using `add_conditional_edges` for fixed transitions adds complexity without benefit.

---

## Interview Takeaway

Drawing the graph diagram is the interview skill. When asked "design a customer support agent", start with:
1. **Nodes**: parse, classify, research, draft, review, respond.
2. **Normal edges**: parse → classify, draft → review.
3. **Conditional edges**: classify → research (if technical) or classify → draft (if billing), review → draft (if rejected).
4. **Cycle**: research → classify (to decide next action after research).

Be able to explain why each edge is normal or conditional. That reasoning shows you understand the state machine, not just the API.

---

*Next in series: The LangGraph Agent Executor — using the built-in agent loop instead of building custom graphs.*

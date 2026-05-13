# LangGraph StateGraph: The Mental Model

You have built orchestrator-workers, ReAct loops, and multi-agent topologies on a whiteboard. Now you need a framework that takes those abstract patterns and turns them into executable, inspectable, production-grade state machines. That framework is LangGraph.

Most engineers approach LangGraph as "a way to chain LLM calls." That misses the point. LangGraph is a **state machine framework** where LLMs happen to be first-class citizens inside nodes. If you internalise this mental model, every LangGraph pattern — tool calling, human-in-the-loop, checkpointing, multi-agent supervision — becomes a natural consequence of the graph structure.

This post builds the mental model from the ground up. By the end, you will never look at an agent loop the same way again.

---

## Why a Graph, Not a Pipeline

A naive LLM pipeline is a straight line:

```
input → LLM call → parse → tool call → LLM call → output
```

This works for demo apps. It fails in production because:

- **No branching** — every input follows the same path, even when the agent should early-exit on errors.
- **No cycles** — ReAct requires an iterative reasoning-action-observation loop. A DAG (directed acyclic graph) cannot express cycles.
- **No shared state** — each step receives only the previous step's output. Cross-step context lives in ad-hoc globals.
- **No persistence** — a crash mid-pipeline loses everything.

LangGraph solves all four by modelling your agent as a **directed graph with cycles, typed shared state, and checkpointed execution**.

```
                  ┌──────────┐
                  │  START   │
                  └────┬─────┘
                       │
                  ┌────▼─────┐
                  │  INPUT   │  (node: parse user request)
                  └────┬─────┘
                       │
                  ┌────▼─────┐
                  │  REASON  │  (node: LLM call)
                  └────┬─────┘
                       │
                 ┌─────▼──────┐
            ┌────│ NEED_TOOL? │────┐
            │    └─────┬──────┘    │
            │          │ yes       │ no
       ┌────▼────┐    │       ┌───▼────┐
       │  TOOL   │◄───┘       │ OUTPUT │
       └────┬────┘            └───┬────┘
            │                     │
            └─────────┐           │
                 ┌────▼────┐      │
                 │  REASON │      │
                 └────┬────┘      │
                      └───────────┘
                         (cycle)
```

The cycle is not a bug. It is the feature that makes agents possible.

---

## The Three Pillars of StateGraph

LangGraph exposes three concepts. Understand these, and you understand the framework.

### 1. State Schema (Typed Shared State)

Every graph has a **state** that flows through every node. The state is a typed Pydantic model or a TypedDict that all nodes read from and write to.

```python
from typing import TypedDict, Annotated, List
import operator

class AgentState(TypedDict):
    messages: Annotated[List[dict], operator.add]   # append-only
    next_step: str                                  # overwritten each node
    retries: int                                    # mutable
    final_answer: str | None                        # set once
```

Key insight: **LangGraph merges state updates from each node into a single shared object.** You control the merge strategy via `Annotated` — `operator.add` for appending, a custom reducer for merging, or the default (last-write-wins) for scalar fields.

This is fundamentally different from a pipeline where each function returns a new value. In LangGraph every node sees the full accumulated state, so node B can read what node A wrote and what the orchestrator set at the start.

### 2. Nodes (Processing Units)

A **node** is an async or sync function that takes the full state and returns a **partial update** to the state.

```python
async def reason_node(state: AgentState) -> dict:
    llm = ChatOpenAI(model="gpt-4o")
    response = await llm.ainvoke(state["messages"])
    return {
        "messages": [response],           # appended via operator.add
        "next_step": "tools_todo",        # overwritten
    }
```

A node does not need to call an LLM. It can run arbitrary Python — validation, business logic, database queries, RAG retrieval. The framework does not care what happens inside the node. It only cares about the state diff the node returns.

### 3. Edges (Control Flow)

Edges connect nodes. There are two kinds:

- **Normal edges** — unconditional transition from node A to node B.
- **Conditional edges** — a routing function that inspects the state and returns the next node name.

```python
from langgraph.graph import StateGraph, START, END

graph = StateGraph(AgentState)

# Add nodes
graph.add_node("reason", reason_node)
graph.add_node("tool_executor", tool_executor_node)
graph.add_node("output", output_node)

# Add edges
graph.add_edge(START, "reason")
graph.add_conditional_edges(
    "reason",
    router,                 # function(state) -> str
    {                       # mapping: return_value -> node_name
        "continue": "tool_executor",
        "respond": "output",
        "error": END,
    },
)
graph.add_edge("tool_executor", "reason")   # cycle back
graph.add_edge("output", END)
```

The router function is where the LLM's decision meets the graph:

```python
def router(state: AgentState) -> str:
    last = state["messages"][-1]
    if hasattr(last, "tool_calls") and last.tool_calls:
        return "continue"
    if state.get("error"):
        return "error"
    return "respond"
```

---

## How LangGraph Differs from a DAG

This is the single most common interview trap. Interviewers will ask: "LangGraph is a DAG, right?"

**No.** LangGraph supports cycles. That is its defining characteristic.

| Aspect | DAG (Prefect, Airflow, Dagster) | LangGraph |
|--------|-------------------------------|-----------|
| Cycles | Forbidden | Required for agent loops |
| State | Passed via return values between tasks | Shared typed state with merge strategies |
| LLM calls | One of many task types | First-class, with built-in streaming |
| Human-in-loop | Not natively supported | `interrupt()` at any node |
| Checkpointing | At task boundaries | At every node with configurable checkpointer |
| Conditional routing | Yes, but acyclic | Yes, with cycles back to earlier nodes |

LangGraph is closer to a **UML state machine** than a data pipeline. The agent is the state machine, and LLM calls are the events that trigger state transitions.

---

## Compiling the Graph

Nodes and edges declare intent. The `compile()` step freezes the graph into an executable:

```python
app = graph.compile(
    checkpointer=MemorySaver(),      # persist state between runs
    interrupt_before=["output"],      # pause before final answer
)

result = await app.ainvoke(
    {"messages": [{"role": "user", "content": "Book a flight to London"}]},
    config={"configurable": {"thread_id": "THREAD-001"}},
)
```

The compiled graph (called `CompiledStateGraph`) is what runs. It handles:
- State initialisation with defaults
- Checkpointing after every node
- Streaming via `async for` events
- Interrupt/resume for human approvals

---

## Production-Oriented State Schema Design

A good state schema is the difference between a debuggable system and a tangled mess. Rules of thumb:

1. **Separate transient from persistent fields.** Transient fields (e.g., `current_loop_count`) should not be merged summarily. Use explicit overwrites.

2. **Use `operator.add` for message lists.** Messages are append-only. Never overwrite the message list — you will lose history.

3. **Add an `error` field.** Every production graph needs a way to signal errors without crashing:

```python
class ProductionState(TypedDict):
    messages: Annotated[List[dict], operator.add]
    error: str | None
    retries: int
    max_retries: int
    final_output: dict | None
```

4. **Keep state serialisable.** LangGraph checkpoints the state to a database (SQLite, Postgres). If a field cannot be JSON-serialised, checkpointing will fail. Use `str` or `dict` instead of custom objects, or write a custom reducer.

---

## Common Mistakes

- **Mutating state inside a node.** Return a new dict with the fields you want to change. Mutating the input state directly causes undefined behaviour when combined with checkpointing.
- **Forgetting the cycle.** If your agent pattern is ReAct, the tool-executor node must have an edge back to the reason node. Missing this edge terminates the agent after one tool call.
- **Overwriting instead of appending.** Without `operator.add` on the messages field, each node replaces the entire message list. You lose conversation history across nodes.
- **Not using Annotated for reducers.** LangGraph's reducer pattern is optional but essential for complex state. Every field you expect to accumulate needs a reducer.

---

## Interview Takeaway

LangGraph StateGraph is a **typed state machine for agentic workflows**. The three pillars — state schema, nodes, edges — give you the building blocks for any agent topology: ReAct loops, orchestrator-worker, supervisor, human-in-the-loop, multi-agent. When an interviewer asks "how would you build a customer support agent?", your first step should be to draw a state diagram, not to write a chain of LLM calls.

The graph is the control plane. The LLM is just one of many node types that operate on the state.

---

*Next in series: Building Nodes and Conditional Edges with add_node and add_condition — turning the mental model into working code.*

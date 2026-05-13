# Checkpointing and Memory: Persisting Agent State Across Turns

A demo agent forgets everything between runs. A production agent remembers — not just conversation history, but the entire graph state: which nodes executed, what intermediate results were produced, where the agent paused, and what happened before the last crash.

LangGraph achieves this through **checkpointing**. Every node execution produces a snapshot of the full state, persisted to a **checkpointer** (in-memory, SQLite, Postgres). When the agent resumes — whether for a new turn, after a crash, or after a human approval — it restores the exact state from the checkpoint.

This post covers the checkpointing architecture, the available backends, and how to design state for persistence.

---

## Why Checkpointing Matters

Without checkpointing, an agent:

- **Loses context** between turns. User says "follow up on that ticket" and the agent has no memory of which ticket.
- **Cannot resume** after a crash. Mid-agent crash means starting from scratch.
- **Cannot pause** for human-in-the-loop. No pause without persistence.
- **Cannot replay** for debugging. No record of what the agent saw at each step.

Checkpointing solves all four. It is not optional for production.

---

## The Checkpointer Interface

Every checkpointer implements the `BaseCheckpointSaver` interface:

```python
from langgraph.checkpoint.base import BaseCheckpointSaver

class MyCheckpointer(BaseCheckpointSaver):
    async def get(self, config) -> Checkpoint | None: ...
    async def put(self, config, checkpoint: Checkpoint) -> None: ...
    async def list(self, config, *, limit=None) -> AsyncIterator[Checkpoint]: ...
```

LangGraph ships with three implementations.

### 1. MemorySaver (development only)

```python
from langgraph.checkpoint.memory import MemorySaver

checkpointer = MemorySaver()
graph = builder.compile(checkpointer=checkpointer)
```

Data lives in process memory. Lost on restart. Use for testing and local development only.

### 2. SqliteSaver (single-instance production)

```python
from langgraph.checkpoint.sqlite import SqliteSaver

checkpointer = SqliteSaver.from_conn_string("checkpoints.db")
graph = builder.compile(checkpointer=checkpointer)
```

Data persists to disk. Suitable for single-process agents. Not suitable for distributed deployments (SQLite does not handle concurrent writes well).

### 3. PostgresSaver (production, multi-instance)

```python
from langgraph.checkpoint.postgres import PostgresSaver

checkpointer = PostgresSaver.from_conn_string(
    "postgresql://user:pass@host:5432/langgraph"
)
await checkpointer.setup()  # creates tables
graph = builder.compile(checkpointer=checkpointer)
```

Supports concurrent access, transactional checkpointing, and cross-process resumption. The production choice for any multi-instance deployment.

---

## How Checkpointing Works

At runtime, every node execution produces a checkpoint:

```python
# Each time a node completes, LangGraph:
# 1. Captures the full state dict
# 2. Serialises it to JSON
# 3. Writes to the configured checkpointer
# 4. Links the checkpoint to the previous one (forming a chain)
```

The checkpoint chain looks like:

```
Thread: THREAD-001
  ├── checkpoint_0: START → agent (input state)
  ├── checkpoint_1: agent → tools (after LLM call)
  ├── checkpoint_2: tools → agent (after tool execution)
  ├── checkpoint_3: agent → END (after final LLM call)
  └── ... next turn continues from checkpoint_3
```

### Thread IDs

Every run is scoped to a **thread** — an application-level concept that groups related turns:

```python
config = {"configurable": {"thread_id": "TKT-12345"}}

# First turn
result = await graph.ainvoke(
    {"messages": [("user", "What's the status of my ticket?")]},
    config=config,
)

# Second turn (same thread — agent remembers)
result = await graph.ainvoke(
    {"messages": [("user", "And what about the refund?")]},
    config=config,
)
```

The checkpointer uses the thread ID to look up the previous state. The agent resumes with the full context from earlier turns.

### State Initialisation

On the first call for a thread, the graph initialises the state with defaults:

```python
class AgentState(TypedDict):
    messages: Annotated[List[BaseMessage], operator.add]
    retries: int = 0
    user_name: str = ""
    thread_metadata: dict = {}
```

On subsequent calls, the checkpointer loads the persisted state and merges the new input.

---

## Beyond Messages: What to Persist

Messages are obvious. But production agents have more state:

```python
class ProductionAgentState(TypedDict):
    messages: Annotated[List[BaseMessage], operator.add]
    # ── Business state ──
    ticket_id: str
    order_id: str | None
    customer_tier: str          # "standard", "premium", "vip"
    # ── Agent execution state ──
    retries: int
    max_retries: int
    current_step: str           # "classification", "research", "resolution"
    # ── Pending state ──
    pending_approval: dict | None
    human_feedback: str | None
    # ── Diagnostics ──
    last_error: str | None
    total_tokens_used: int
```

All of these persist through checkpointing. The agent can crash mid-tool-call, and on resume, it knows exactly where it left off.

---

## Manual State Management with get_state and update_state

Sometimes you need to inspect or modify state outside the graph execution:

```python
# Get current state for a thread
current = await graph.aget_state(config)
print(current.values)
# { "messages": [...], "ticket_id": "TKT-12345", "retries": 2 }

# Get the state at a specific checkpoint (for replay/history)
history = []
async for state in graph.aget_state_history(config):
    history.append(state)

# Update state manually (e.g., inject human feedback)
await graph.aupdate_state(
    config,
    {"human_feedback": "Approve the refund", "pending_approval": None},
)
```

The `update_state` method is how human-in-the-loop works — the human provides input, and the agent resumes from the updated state.

---

## Checkpointing Strategies

### 1. Checkpoint after every node (default)

Every node produces a checkpoint. Maximum granularity, maximum storage.

```python
graph.compile(checkpointer=checkpointer)
```

### 2. Checkpoint at specific nodes only

Use `interrupt_after` and `interrupt_before` to control checkpointing:

```python
graph.compile(
    checkpointer=checkpointer,
    interrupt_before=["human_approval"],
    interrupt_after=["tool_executor"],
)
```

This checkpoints only after the tool executor and before the human approval node, reducing storage for long-running graphs.

### 3. Disable checkpointing for transient nodes

Some nodes (e.g., a simple formatting step) don't need checkpointing. Wrap them in a non-checkpointed subgraph or merge them into the previous node.

---

## State Serialisation Rules

Checkpointing serialises state to JSON. Everything in the state must be JSON-serialisable:

| Type | Serialises | Notes |
|------|-----------|-------|
| `str`, `int`, `float`, `bool`, `None` | Yes | |
| `list`, `dict` | Yes | |
| `BaseMessage` (LangChain) | Yes | Built-in serialisation |
| `datetime` | Yes (to ISO string) | |
| `Decimal` | No | Convert to `float` or `str` |
| `numpy` array | No | Convert to `list` |
| Custom objects | No | Implement serialisation or store as `dict` |
| `set` | No | Convert to `list` |

A common mistake is storing Pydantic models or dataclass instances directly in state. Convert to dicts before returning from nodes, or use custom reducers.

---

## Checkpoint Pruning and Retention

Production systems accumulate checkpoints fast. A graph with 10 nodes running 5 minutes of conversation produces ~30 checkpoints per thread. Over thousands of threads, storage grows quickly.

```python
# PostgresSaver supports time-based retention
await checkpointer.setup(ttl=timedelta(days=30))
```

For custom retention:

```python
# Prune old checkpoints manually
async for state in graph.aget_state_history(config):
    if state.parent_id and state.created_at < cutoff:
        await checkpointer.delete(state.config)
```

Build checkpoint cleanup into your daily operations pipeline.

---

## Common Mistakes

- **Running without a checkpointer in production.** The graph will work locally but lose all state on restart. Always compile with a checkpointer.
- **Forgetting the thread_id.** Without a thread ID, every call starts a new thread with empty state. The agent has no memory between turns.
- **Storing non-serialisable objects.** A `datetime` or `numpy` array in state will crash the checkpoint write. Serialise everything to JSON-safe types.
- **Checkpointing too frequently.** Every-node checkpointing is fine for most graphs, but if your graph has 100+ nodes, consider reducing the checkpoint frequency.
- **Not handling checkpoint migration.** If you add a field to the state schema, old checkpoints won't have it. Provide defaults in the state schema or handle missing fields in nodes.

---

## Interview Takeaway

Checkpointing is what separates a demo agent from a production system. A Lead AI Engineer should be able to describe the checkpointer interface, compare backends (MemorySaver vs SqliteSaver vs PostgresSaver), explain the thread ID model, and design state schemas that serialise cleanly. When asked "how does your agent survive a crash?", the answer should begin with "LangGraph checkpoints after every node execution..."

The checkpointer is also the foundation for human-in-the-loop, multi-turn conversations, and debugging. Master checkpointing, and you master agent state management.

---

*Next in series: Human-in-the-Loop with LangGraph Interrupts — pausing and resuming agent execution for approvals.*

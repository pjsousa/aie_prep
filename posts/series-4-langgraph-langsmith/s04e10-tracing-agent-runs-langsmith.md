# Tracing Agent Runs with LangSmith

You have built a LangGraph agent with nodes, edges, tools, and checkpointing. It works in development. In production, it will fail in ways you never anticipated — the LLM calls the wrong tool, the router infinite-loops, a tool returns garbage, the state gets corrupted.

Without observability, debugging these failures is guessing. LangSmith provides **distributed tracing** for every LangGraph execution: every LLM call, every tool invocation, every node transition, every token. This is not optional for production. It is the difference between a 10-minute fix and a 3-day outage.

---

## What LangSmith Tracing Captures

When you enable tracing, every agent run produces a **trace** — a tree of spans:

```
Run: "Customer support agent" (thread: TKT-12345)
├── Node: classify_ticket
│   ├── LLM: gpt-4o (temperature: 0, tokens: 142)
│   │   └── Tool Call: classify_ticket_schema
│   └── Duration: 1.2s
├── Node: research_kb
│   ├── Tool: search_knowledge_base (input: "refund policy premium")
│   │   └── Duration: 0.8s
│   └── Tool: get_customer_tier (input: "CUST-98765")
│       └── Duration: 0.3s
├── Node: draft_response
│   ├── LLM: gpt-4o (tokens: 256)
│   └── Duration: 2.1s
└── Node: human_approval [INTERRUPTED]
    └── Paused: waiting for manager approval
```

Each span shows:
- **Duration** — where is the agent spending time?
- **Token count** — how many tokens per LLM call?
- **Input/Output** — what did each node receive and produce?
- **Error state** — did anything fail?
- **Latency breakdown** — which node is the bottleneck?

---

## Setup: Enable Tracing

Two environment variables:

```python
import os

os.environ["LANGSMITH_TRACING"] = "true"          # enable tracing
os.environ["LANGSMITH_API_KEY"] = "your-api-key"  # from langsmith SDK
```

Optional configuration:

```python
os.environ["LANGSMITH_PROJECT"] = "customer-support-agent"  # project grouping
os.environ["LANGSMITH_ENDPOINT"] = "https://api.smith.langchain.com"  # default
```

Once set, every LangChain/LangGraph call is automatically traced. No decorators needed.

---

## Tracing with LangGraph

LangGraph integrates deeply with LangSmith. Every compiled graph generates a trace with:

- **Root run** — the entire `ainvoke` or `astream` call.
- **Child runs** — one per node execution.
- **LLM spans** — inside nodes that call `ChatModel.invoke()`.
- **Tool spans** — inside `ToolNode` or `@tool` decorated functions.
- **Retry spans** — if the graph retries a node.
- **Interrupt spans** — human-in-the-loop pauses.

```python
from langgraph.graph import StateGraph, START, END

# Enable tracing before graph execution
os.environ["LANGSMITH_TRACING"] = "true"

builder = StateGraph(AgentState)
builder.add_node("classify", classify_node)
builder.add_node("respond", respond_node)
builder.add_edge(START, "classify")
builder.add_edge("classify", "respond")
builder.add_edge("respond", END)

graph = builder.compile(checkpointer=MemorySaver())

# This entire execution is traced
await graph.ainvoke(
    {"messages": [("user", "My internet is down")]},
    config={"configurable": {"thread_id": "trace-demo"}},
)
```

Open LangSmith UI → find the run → inspect the trace tree.

---

## The Trace Tree: What to Look For

### 1. Latency waterfall

The trace shows a Gantt chart of node execution. Look for:
- **Slow nodes** — which node takes the longest? Often the LLM call, but sometimes a tool hitting a slow API.
- **Sequential bottlenecks** — a node that waits for a previous node when it could run in parallel.

### 2. Token usage per node

```python
# In the LangSmith UI, each LLM span shows:
{
  "input_tokens": 452,
  "output_tokens": 128,
  "model": "gpt-4o",
  "temperature": 0
}
```

High input tokens suggest context window bloat. Monitor per-thread token growth to set context window limits.

### 3. Tool call analysis

Each tool invocation shows:
- The exact input arguments.
- The output (or error).
- Duration.

Pattern to watch: **tool call loops** where the LLM repeatedly calls the same tool with slightly different arguments because the first result was not helpful.

### 4. Error tracking

Failed tool calls, LLM timeouts, and node exceptions appear with full stack traces:

```python
{
  "status": "error",
  "error_type": "ValueError",
  "message": "Invalid tool arguments: expected 'ticket_id', got 'id'"
}
```

---

## Manual Tracing with traceable

Beyond LangGraph's auto-tracing, you can instrument any Python function with the `@traceable` decorator:

```python
from langsmith import traceable

@traceable(name="fetch_customer_data")
def get_customer(customer_id: str) -> dict:
    response = requests.get(f"https://api.company.com/customers/{customer_id}")
    response.raise_for_status()
    return response.json()

@traceable(name="calculate_refund_amount")
def calculate_refund(order_id: str, reason: str) -> float:
    # Business logic
    ...
    return amount
```

These custom spans appear in the LangSmith trace tree alongside the graph nodes, LLM calls, and tools.

---

## Organising Traces with Projects and Tags

### Projects

Group related traces into projects:

```python
os.environ["LANGSMITH_PROJECT"] = "customer-support-v2"
```

Use different projects for:
- `customer-support-dev` — development testing.
- `customer-support-staging` — pre-production validation.
- `customer-support-prod` — live traffic.

### Tags

Add metadata to individual runs:

```python
await graph.ainvoke(
    input_data,
    config={
        "configurable": {"thread_id": "TKT-12345"},
        "tags": ["experiment:prompt-v3", "team:billing", "region:eu"],
    },
)
```

Filter in LangSmith by tags: "Show me all runs from the billing team using prompt-v3."

### Metadata

Structured key-value pairs:

```python
await graph.ainvoke(
    input_data,
    config={
        "metadata": {
            "customer_tier": "premium",
            "ticket_category": "billing",
            "agent_version": "2.1.0",
            "a_b_test": "prompt-a",
        }
    },
)
```

---

## Querying Traces Programmatically

LangSmith provides a Python SDK to query traces:

```python
from langsmith import Client

client = Client()

# Get runs from the last 24 hours
runs = client.list_runs(
    project_name="customer-support-prod",
    start_time=datetime.utcnow() - timedelta(hours=24),
    filter="eq('status', 'error')",
)

for run in runs:
    print(f"Run {run.id}: error in {run.name} at {run.start_time}")
    print(f"  Error: {run.error}")
    print(f"  Token count: {run.total_tokens}")
```

### Common queries

```python
# Slow runs (>10 seconds)
slow_runs = client.list_runs(
    filter="and(eq('status', 'success'), gt('latency', 10))",
)

# Runs with high token usage
expensive_runs = client.list_runs(
    filter="gt('total_tokens', 5000)",
)

# Runs for a specific thread
thread_runs = client.list_runs(
    filter="eq('thread_id', 'TKT-12345')",
    order_by="-start_time",
)
```

---

## Production Alerting with Traces

Connect LangSmith to your alerting pipeline. When error rates spike or latency exceeds thresholds:

```python
import time

def check_trace_health():
    client = Client()
    five_minutes_ago = datetime.utcnow() - timedelta(minutes=5)

    recent = client.list_runs(
        project_name="customer-support-prod",
        start_time=five_minutes_ago,
    )

    total = 0
    errors = 0
    for run in recent:
        total += 1
        if run.error:
            errors += 1

    error_rate = errors / total if total > 0 else 0
    if error_rate > 0.05:  # >5% error rate
        send_pagerduty_alert(f"Agent error rate: {error_rate:.1%}")
```

---

## Trace Sampling for High-Volume Systems

Full tracing for every request can be expensive (storage, API calls). Use sampling:

```python
import random

SAMPLE_RATE = 0.1  # trace 10% of requests

if random.random() < SAMPLE_RATE:
    os.environ["LANGSMITH_TRACING"] = "true"
else:
    os.environ["LANGSMITH_TRACING"] = "false"

await graph.ainvoke(input_data, config=config)
```

Or use LangSmith's built-in sampling in the SDK configuration.

---

## Common Mistakes

- **Not setting LANGSMITH_API_KEY.** Without the API key, tracing silently fails. Check `LANGSMITH_TRACING` is `true` and the key is set.
- **Forgetting to set LANGSMITH_PROJECT.** All traces go to the default project. Without project separation, development and production traces mix.
- **Overlooking async tracing.** LangGraph is async. Ensure you use `await` on all invocations so the trace completes properly.
- **Not tagging runs.** Without tags and metadata, finding specific runs later requires manual searching.
- **Ignoring trace latency.** Adding tracing adds ~50-200ms per LLM call. For latency-sensitive applications, use sampling.

---

## Interview Takeaway

Tracing is the first observability investment for any production agent system. A Lead AI Engineer should set up LangSmith tracing before writing the second node — not as an afterthought. When asked "how do you debug an agent that produces wrong answers?", the answer should be "I look at the LangSmith trace to inspect every LLM call, tool invocation, and state transition."

LangSmith tracing is also the foundation for evaluation, feedback, and A/B testing — the next topics in this series.

---

*Next in series: Evaluation Datasets in LangSmith — testing agent behaviour with structured datasets.*

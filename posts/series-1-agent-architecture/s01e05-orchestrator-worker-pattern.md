# The Orchestrator-Worker Pattern: The Workhorse of Production Agents

**Series:** Agent Architecture & Design Patterns  
**Reading time:** ~5 min  
**Target:** Lead AI Engineer — FTSE 100 Hyper-automation

---

The orchestrator-worker pattern is the most common production multi-agent architecture, and for good reason. It's the sweet spot between the rigid simplicity of a chain and the chaotic flexibility of a mesh. Every major framework implements a version of it: LangGraph's supervisor pattern, CrewAI's hierarchical process, and OpenAI Agents SDK's handoff system.

If you can design, implement, and debug this pattern, you can build 80% of production agent systems.

## The Pattern

```
                    ┌────────────────────────┐
                    │     ORCHESTRATOR       │
                    │  (plans, delegates,     │
                    │   monitors, aggregates) │
                    └──────┬─────────────┬───┘
                           │             │
              ┌────────────┼──────┬──────┼────────────┐
              ▼            ▼      ▼      ▼            ▼
        ┌──────────┐ ┌────────┐ ┌──────┐ ┌──────────┐
        │ Worker A │ │Worker B│ │ ... │ │ Worker N │
        │(expert 1)│ │(exp 2) │ │      │ │(expert N)│
        └──────────┘ └────────┘ └──────┘ └──────────┘
              │            │      │            │
              └────────────┼──────┼────────────┘
                           ▼      ▼
                    ┌────────────────────────┐
                    │     ORCHESTRATOR       │
                    │  (synthesizes results) │
                    └────────────────────────┘
```

**Orchestrator responsibilities:**
- Receive the user's request
- Plan the work (break into subtasks)
- Select which worker(s) to invoke
- Pass context to workers
- Collect and synthesize results
- Handle failures and retries
- Produce the final response

**Worker responsibilities:**
- Execute a focused, well-scoped task
- Return structured results
- Report errors clearly

## Why Not Just One Agent?

A monolithic agent with 50 tools fails in predictable ways:

- **Tool confusion** — The LLM picks wrong tools when the registry is large
- **Context pollution** — All tool schemas eat into your context window
- **No specialization** — One prompt must handle billing, tech support, account management, and compliance
- **Hard to test** — A change to one tool can affect decisions about completely unrelated tools

Orchestrator-worker solves this by *narrowing scope at every level*. The orchestrator only needs to know which worker to call, not every tool each worker exposes. Each worker has a tiny prompt and a handful of tools.

## Implementation: The Orchestrator

```python
from pydantic import BaseModel
from typing import Literal

class RoutingDecision(BaseModel):
    """Structured output from the orchestrator's routing LLM call."""
    next_worker: Literal["billing", "tech_support", "account", "escalate", "respond"]
    context_summary: str
    priority: Literal["low", "medium", "high"]

async def orchestrator_loop(
    user_input: str,
    state: AgentState,
    workers: dict[str, WorkerAgent]
) -> str:
    max_rounds = 5

    for round_num in range(max_rounds):
        # Step 1: Plan — LLM decides what to do
        decision = await routing_llm.invoke(
            messages=format_orchestrator_prompt(user_input, state),
            response_format=RoutingDecision
        )

        if decision.next_worker == "respond":
            # Step 5: Synthesize and return
            return await synthesizer.invoke(state)

        if decision.next_worker == "escalate":
            return await escalate_to_human(state)

        # Step 2: Select worker and prepare context
        worker = workers[decision.next_worker]
        worker_context = {
            "user_input": user_input,
            "orchestrator_instructions": decision.context_summary,
            "conversation_history": state.recent_history(),
            "priority": decision.priority
        }

        # Step 3: Execute worker
        try:
            worker_result = await worker.run(worker_context)
        except WorkerError as e:
            state.log_error(decision.next_worker, str(e))
            continue  # Try a different worker or re-route

        # Step 4: Collect result
        state.add_worker_result(decision.next_worker, worker_result)
        # Loop: orchestrator sees the result and decides next step

    return await fallback_handler(state)
```

Key design decisions:

- **Structured routing** — Use typed outputs (`RoutingDecision`) instead of free text routing. This makes the orchestrator's decisions auditable and parseable
- **Maximum rounds** — Hard limit prevents infinite delegation loops
- **Worker errors are not fatal** — The orchestrator sees the error and can pick a different worker or strategy

## The Worker Abstraction

Workers should be *narrow* and *focused*:

```python
class WorkerAgent:
    def __init__(
        self,
        name: str,
        system_prompt: str,
        tools: list[Tool],
        output_schema: type[BaseModel]
    ):
        self.name = name
        self.system_prompt = system_prompt
        self.tools = tools
        self.output_schema = output_schema

    async def run(self, context: dict) -> BaseModel:
        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": json.dumps(context)}
        ]

        response = await llm.chat(
            messages=messages,
            tools=[t.openai_schema for t in self.tools],
            response_format=self.output_schema  # structured output
        )

        # Validate and return typed result
        return self.output_schema.model_validate(
            json.loads(response.choices[0].message.content)
        )
```

Each worker has:
- **Its own system prompt** — Tiny, focused, domain-specific
- **Its own tools** — Only the tools relevant to its domain
- **Its own output schema** — The orchestrator knows what shape to expect

This makes workers independently testable. You can unit-test a billing worker without involving the tech support worker at all.

## Framework Mappings

| Concept | LangGraph | CrewAI | OpenAI SDK |
|---------|-----------|--------|------------|
| Orchestrator | Supervisor node | Manager agent (`hierarchical` process) | Primary agent with handoffs |
| Workers | Sub-graph nodes | `Agent` with `role` and `goal` | Handoff target agents |
| Routing | Conditional edge | Manager LLM decides delegation | `handoffs` parameter |
| Result collection | State aggregation | Task outputs | Tool call outputs |

## Production Patterns

### 1. Dynamic Worker Selection

Don't always invoke all workers. The orchestrator should choose based on the request:

```python
class RoutingDecision(BaseModel):
    selected_workers: list[str]  # e.g., ["billing", "account"]
    rationale: str
```

### 2. Parallel Worker Execution

When a request needs multiple specialists (e.g., "I need a refund and my account password reset"), run workers in parallel:

```python
async def fan_out(decision: RoutingDecision, workers: dict, context: dict) -> dict:
    tasks = {
        name: workers[name].run(context)
        for name in decision.selected_workers
    }
    results = await asyncio.gather(*tasks.values(), return_exceptions=True)
    return {name: r for name, r in zip(tasks.keys(), results)}
```

### 3. Worker Callback Pattern

For long-running workers, stream progress back to the orchestrator:

```python
async def worker_with_progress(context: dict) -> AsyncIterator[dict]:
    yield {"status": "started", "worker": "billing"}
    result = await lookup_invoice(context["user_id"])
    yield {"status": "partial", "data": result}
    final = await process_refund(result)
    yield {"status": "complete", "data": final}
```

The orchestrator can show progress to the user or handle partial failures.

## Common Pitfalls

| Pitfall | Symptom | Fix |
|---------|---------|-----|
| Orchestrator is too smart | Latency spikes, high cost | Simplify routing (few categories, strict schema) |
| Workers are too broad | Same problems as monolithic agent | Each worker should have 1-3 tools max |
| Missing timeout | One hung worker blocks all | Per-worker timeout + orchestrator-level timeout |
| Context overload | Passing entire history to every worker | Summarize context per delegation |
| No fallback | Worker failure → unhandled exception | Try-catch in orchestrator, reroute or escalate |

## The Interview Takeaway

The orchestrator-worker pattern is your answer to any multi-agent architecture question in a production context:

> *"For enterprise-grade systems, I use the orchestrator-worker pattern. A single orchestrator agent classifies, plans, and delegates to narrow specialist workers. Each worker has a focused prompt, minimal tools, and a typed output schema. The orchestrator synthesizes results and handles errors by re-routing or escalating. This pattern maps directly to LangGraph's supervisor sub-graphs, CrewAI's hierarchical process, and OpenAI's handoff system. It's auditable, testable, and scales to dozens of workers without the chaos of a mesh topology."*

---

**Next in series:** *Agent Memory Patterns: Buffer, Summarization, RAG*

# Multi-Agent Delegation Topologies: When Agents Talk to Agents

**Series:** Agent Architecture & Design Patterns  
**Reading time:** ~5 min  
**Target:** Lead AI Engineer — FTSE 100 Hyper-automation

---

A single agent loop is powerful, but production systems quickly outgrow one agent. You need specialization: one agent for billing, another for technical support, a third for account management. The question is *how* they coordinate.

The topology you choose determines your system's scalability, fault tolerance, and complexity ceiling. A Lead AI Engineer must understand the four fundamental patterns — chain, mesh, supervisor, and broadcast — and know when each applies.

## The Four Topologies

### 1. Chain: Sequential Handoff

```
Agent A ──► Agent B ──► Agent C ──► Output
```

Each agent performs its task and passes the result to the next. No back-and-forth. No branching.

**When to use:** Pipelines where each stage depends on the previous — data extraction → enrichment → formatting → delivery.

**Implementation example (OpenAI Agents SDK handoffs):**

```python
from agents import Agent, Runner

extractor = Agent(name="Extractor", instructions="Extract key fields from the input.")
enricher = Agent(name="Enricher", instructions="Enrich the extracted data from the CRM.")
formatter = Agent(name="Formatter", instructions="Format as JSON for the downstream API.")

result = Runner.run_streamed(extractor, input=user_message)
# Handoff to enricher, then to formatter via handoffs parameter
```

**Pros:** Simple to reason about, easy to debug (each step is a function call).  
**Cons:** Brittle — one failure breaks the chain. No ability to revisit earlier steps.

### 2. Mesh: Any-to-Any Communication

```
     ┌──► Agent B ◄──┐
     │               │
Agent A ◄──► Agent C ◄──► Agent D
     │               │
     └──► Agent E ◄──┘
```

Any agent can call any other agent. This is the most flexible but least structured pattern.

**When to use:** Research and analysis tasks where agents need to collaborate freely — a research team where one agent finds papers, another critiques them, a third synthesizes findings.

**Implementation:** AutoGen's `GroupChat` or custom message bus.

```python
class MessageBus:
    def __init__(self):
        self.agents = {}
        self.message_queue = asyncio.Queue()

    async def broadcast(self, sender: str, message: dict):
        for name, agent in self.agents.items():
            if name != sender:
                await agent.receive(sender, message)

    async def run(self):
        while True:
            sender, recipient, message = await self.message_queue.get()
            if recipient == "all":
                await self.broadcast(sender, message)
            else:
                await self.agents[recipient].receive(sender, message)
```

**Pros:** Maximum flexibility, emergent coordination.  
**Cons:** No guarantees about convergence. Difficult to debug (non-deterministic). Hard to audit for compliance. **Avoid in regulated environments.**

### 3. Supervisor: Central Router (Most Common in Production)

```
           ┌──────────────┐
           │  SUPERVISOR  │
           │  (Router)    │
           └──────┬───────┘
                  │
         ┌────────┼────────┐
         ▼        ▼        ▼
     ┌──────┐ ┌──────┐ ┌──────┐
     │Worker│ │Worker│ │Worker│
     │  A   │ │  B   │ │  C   │
     └──────┘ └──────┘ └──────┘
         │        │        │
         └────────┼────────┘
                  ▼
           ┌──────────────┐
           │  Supervisor   │
           │  (Aggregate)  │
           └──────────────┘
```

A supervisor agent receives the user's request, decides which worker agent(s) to route to, collects their responses, and assembles the final answer.

**When to use:** Customer support (route to billing vs. tech support), document processing (classify → route → specialist review), code generation (architect → implementer → reviewer).

**Implementation (LangGraph supervisor pattern):**

```python
from langgraph.graph import StateGraph, MessageGraph

class AgentState(TypedDict):
    messages: list
    next_agent: str

def supervisor_node(state: AgentState) -> AgentState:
    """LLM decides which worker should handle this request."""
    prompt = f"""Given the conversation, select the next agent:
    - billing_agent: handles payments, invoices, refunds
    - tech_agent: handles technical issues, bugs, outages
    - account_agent: handles account changes, upgrades, cancellations
    - FINISH: if the request is fully handled

    Conversation: {state['messages'][-1]}"""
    decision = llm.invoke(prompt)
    state["next_agent"] = parse_decision(decision)
    return state

def routing_edge(state: AgentState):
    return state["next_agent"]

graph = StateGraph(AgentState)
graph.add_node("supervisor", supervisor_node)
graph.add_node("billing_agent", billing_node)
graph.add_node("tech_agent", tech_node)
graph.add_node("account_agent", account_node)
graph.set_entry_point("supervisor")
graph.add_conditional_edges("supervisor", routing_edge)
```

**Pros:** Auditable (all decisions flow through supervisor), predictable, works well with compliance requirements.  
**Cons:** Supervisor is a bottleneck and single point of failure. Latency adds one extra LLM call per routing decision.

### 4. Broadcast: One-to-Many Fan-Out

```
         ┌──────────────┐
         │   Broadcaster │
         └──────┬───────┘
                │
     ┌──────────┼──────────┐
     ▼          ▼          ▼
 ┌──────┐  ┌──────┐  ┌──────┐
 │Agent │  │Agent │  │Agent │
 │  A   │  │  B   │  │  C   │
 └──┬───┘  └──┬───┘  └──┬───┘
    │         │         │
    └─────────┼─────────┘
              ▼
       ┌──────────────┐
       │   Aggregator  │
       └──────────────┘
```

Send the same input to all agents, collect results, then aggregate.

**When to use:** Redundant checking (have two agents answer the same question and compare), ensemble reasoning, data validation (multiple agents check different aspects of the same document).

**Implementation:**

```python
async def broadcast_and_aggregate(task: str, agents: list[Agent]) -> str:
    # Fan-out: all agents work in parallel
    results = await asyncio.gather(
        *[agent.run(task) for agent in agents]
    )

    # Aggregate: compare and synthesize
    differences = find_disagreements(results)
    if differences:
        return await reconciliation_agent.synthesize(results)
    return results[0]  # unanimous
```

**Pros:** Built-in redundancy, parallel execution, ensemble accuracy.  
**Cons:** Expensive (N agents × LLM cost). Requires reconciliation logic. If agents disagree, who decides?

## Decision Framework

| Topology | Scalability | Auditability | Cost | Debuggability | Best For |
|----------|-------------|--------------|------|---------------|----------|
| Chain | Medium | High | Low | High | Deterministic pipelines |
| Mesh | Low | Low | High | Low | Research, exploration |
| Supervisor | High | High | Medium | High | Production customer-facing |
| Broadcast | Medium | Medium | High | Medium | Quality-critical decisions |

## FTSE 100 Production Considerations

In a regulated enterprise, **supervisor** is the default topology for customer-facing agents:

1. **Audit trail** — Every routing decision is logged with the supervisor's reasoning
2. **Access control** — Workers can be scoped to specific data domains (billing agent can't touch HR records)
3. **Graceful degradation** — If a worker fails, the supervisor can retry with a different worker or escalate to human
4. **Compliance** — A single "nervous system" (the supervisor) can be reviewed, tested, and approved

Mesh topologies are effectively banned in most regulated settings — you can't audit a conversation that bounces arbitrarily between agents.

## The Interview Takeaway

When asked about multi-agent architectures, a Lead should:

1. **Name and sketch** the four topologies on a whiteboard
2. **Give a real example** of when each is appropriate
3. **Lead with the supervisor topology** as the production default
4. **Explain the tradeoffs** — why mesh is powerful but dangerous, why chain is simple but brittle
5. **Connect to frameworks** — LangGraph supervisor pattern, CrewAI hierarchical process, OpenAI handoffs

> *"For a production customer support system in a regulated industry, I'd use a supervisor topology. A single router agent classifies the request and delegates to specialist workers (billing, tech support, account management). The supervisor provides a single audit point, workers can be developed and tested independently, and if a worker fails, the supervisor can reroute or escalate. The cost is one extra LLM call per interaction for routing, but that's negligible compared to the reliability and compliance benefits."*

---

**Next in series:** *The Orchestrator-Worker Pattern: The Workhorse of Production Agents*

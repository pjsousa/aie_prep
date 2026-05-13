# Multi-Agent Supervision with LangGraph

Single-agent ReAct loops handle simple tool-use tasks. Production systems at FTSE 100 scale demand more: a billing agent that knows nothing about technical support, a triage agent that routes tickets based on intent, and a supervisor that decides which specialist handles what.

LangGraph supports this through the **supervisor pattern** — one graph node acts as an orchestrator that delegates sub-tasks to specialised agent sub-graphs. This is the framework-native implementation of the orchestrator-worker topology from Series 1.

---

## The Supervisor Pattern

The core idea: the supervisor is a node (or sub-graph) that maintains the overall agenda. It decides what to do next, which specialist agent to invoke, and whether the task is complete.

```
  User Input
      │
      ▼
┌─────────────┐
│  SUPERVISOR  │  ← LLM with full context
│  (orchestrates) │
└──────┬──────┘
       │
       ├──→ [Billing Agent]    ──→ result ──→ SUPERVISOR
       ├──→ [Tech Support Agent] ──→ result ──→ SUPERVISOR
       ├──→ [Research Agent]   ──→ result ──→ SUPERVISOR
       └──→ [END]              (task complete)
```

In LangGraph, each "specialist agent" is itself a compiled `StateGraph`. The supervisor calls them as if they were tools.

---

## Design Option 1: Supervisor Calls Agents as Tools

The most natural LangGraph pattern: wrap each agent as a `@tool` that the supervisor LLM can invoke.

```python
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent

# ── Specialist Agents ──
billing_agent = create_react_agent(
    model=ChatOpenAI(model="gpt-4o"),
    tools=[invoice_lookup, process_refund, payment_retry],
    prompt="You are a billing specialist. Handle invoice questions and payments.",
)
billing_agent_app = billing_agent.compile(checkpointer=MemorySaver())

tech_support_agent = create_react_agent(
    model=ChatOpenAI(model="gpt-4o"),
    tools=[knowledge_base_search, ticket_escalation, remote_diagnostics],
    prompt="You are a technical support specialist. Diagnose and resolve technical issues.",
)
tech_support_app = tech_support_agent.compile(checkpointer=MemorySaver())

# ── Wrap Agents as Tools ──
@tool
def billing_specialist(query: str) -> str:
    """Handle billing and payment questions. Use for invoices, refunds, payment issues."""
    result = billing_agent_app.invoke(
        {"messages": [("user", query)]},
        config={"configurable": {"thread_id": f"billing-{uuid4()}"}},
    )
    return result["messages"][-1].content

@tool
def tech_support_specialist(query: str) -> str:
    """Handle technical issues: troubleshooting, errors, system access."""
    result = tech_support_app.invoke(
        {"messages": [("user", query)]},
        config={"configurable": {"thread_id": f"tech-{uuid4()}"}},
    )
    return result["messages"][-1].content

# ── Supervisor ──
supervisor = create_react_agent(
    model=ChatOpenAI(model="gpt-4o"),
    tools=[billing_specialist, tech_support_specialist],
    prompt="""You are a customer support supervisor.
Classify the user's issue and route to the appropriate specialist.
If the issue spans multiple domains, coordinate between specialists.
When all issues are resolved, summarize for the user.""",
)
supervisor_app = supervisor.compile(checkpointer=MemorySaver())
```

The supervisor LLM sees `billing_specialist` and `tech_support_specialist` as tools. It decides which to call based on the user's request. The specialist agents run independently and return their results.

### Pros and Cons of Tool-Wrapped Agents

| Pros | Cons |
|------|------|
| Simple — reuse existing Agent Executor | Shared parent checkpoint if not scoped |
| Supervisor has natural tool-choice LLM logic | Isolated state between agents |
| Each agent can have its own tools, prompt, model | No direct state sharing between agents |

---

## Design Option 2: Supervisor as a Graph Node

For tighter integration, the supervisor is a node in the graph that routes to other graph nodes:

```python
from langgraph.graph import StateGraph, START, END

class MultiAgentState(TypedDict):
    messages: Annotated[List[BaseMessage], operator.add]
    active_agent: str | None
    agent_results: Annotated[dict, operator.or_]  # merge dicts
    next: str

# ── Supervisor Node ──
supervisor_llm = ChatOpenAI(model="gpt-4o")

def supervisor_node(state: MultiAgentState) -> dict:
    # Build a prompt that asks the supervisor to choose the next agent
    system = """You are a supervisor managing a multi-agent customer support system.
Available agents: billing_agent, tech_agent, research_agent.
Based on the conversation, choose the next agent to handle the request.
If the request is fully handled, respond with FINISHED."""
    
    response = supervisor_llm.invoke([
        {"role": "system", "content": system},
        *state["messages"],
    ])
    return {"messages": [response]}

# ── Specialist Nodes ──
def billing_node(state: MultiAgentState) -> dict:
    result = billing_agent_app.invoke(state)
    return {"messages": result["messages"], "agent_results": {"billing": result}}

def tech_node(state: MultiAgentState) -> dict:
    result = tech_support_app.invoke(state)
    return {"messages": result["messages"], "agent_results": {"tech": result}}

# ── Router ──
def supervisor_router(state: MultiAgentState) -> str:
    last = state["messages"][-1]
    if isinstance(last, AIMessage) and last.content:
        content = last.content.upper()
        if "BILLING" in content:
            return "billing_agent"
        elif "TECH" in content:
            return "tech_agent"
        elif "FINISHED" in content:
            return END
    return "supervisor"  # ask again

# ── Build ──
builder = StateGraph(MultiAgentState)
builder.add_node("supervisor", supervisor_node)
builder.add_node("billing_agent", billing_node)
builder.add_node("tech_agent", tech_node)

builder.add_edge(START, "supervisor")
builder.add_conditional_edges("supervisor", supervisor_router, {
    "billing_agent": "billing_agent",
    "tech_agent": "tech_agent",
    END: END,
})
builder.add_edge("billing_agent", "supervisor")
builder.add_edge("tech_agent", "supervisor")

graph = builder.compile(checkpointer=MemorySaver())
```

The supervisor decides which agent runs next. Each agent returns results to the supervisor for the next decision. The loop continues until FINISHED.

---

## Design Option 3: Shared State with Sub-Graphs

When agents need to share intermediate results (e.g., research → draft → review), use LangGraph's `StateGraph` as a sub-graph:

```python
# Each sub-graph reads/writes to the shared parent state
def create_research_subgraph():
    builder = StateGraph(ResearchState)
    builder.add_node("search_kb", search_kb_node)
    builder.add_node("summarize", summarize_node)
    builder.add_edge(START, "search_kb")
    builder.add_edge("search_kb", "summarize")
    builder.add_edge("summarize", END)
    return builder.compile(checkpointer=MemorySaver())

# In the parent graph, invoke the sub-graph as a single node
def research_node(state: ParentState) -> dict:
    sub_graph = create_research_subgraph()
    result = sub_graph.invoke({
        "query": state["messages"][-1].content,
        "user_id": state["user_id"],
    })
    return {"research_results": result["summary"]}
```

Sub-graphs are powerful but increase complexity. Use them when the parent graph needs fine-grained control over intermediate results.

---

## Error Handling in Multi-Agent Systems

### Per-agent timeout

Each agent call should have a timeout. A research agent that hangs blocks the entire graph:

```python
async def timed_research_node(state: MultiAgentState) -> dict:
    try:
        result = await asyncio.wait_for(
            research_agent_app.ainvoke(state),
            timeout=30.0,
        )
        return {"messages": result["messages"]}
    except asyncio.TimeoutError:
        return {
            "messages": [AIMessage(content="Research agent timed out. Proceeding with available data.")],
            "agent_results": {"research": {"error": "timeout"}},
        }
```

### Agent failure escalation

When a specialist agent fails, the supervisor should decide whether to retry, escalate, or fallback:

```python
def supervisor_router(state: MultiAgentState) -> str:
    last = state["messages"][-1]
    last_result = state.get("agent_results", {}).get(
        state.get("last_agent"), {}
    )
    
    if last_result.get("error"):
        if state.get("retries", 0) < 2:
            return state["last_agent"]  # retry
        else:
            return "human_escalation"   # escalate to human
    
    # Normal routing
    if isinstance(last, AIMessage):
        content = last.content.upper()
        if "BILLING" in content:
            return "billing_agent"
        elif "TECH" in content:
            return "tech_agent"
        elif "FINISHED" in content:
            return END
    return "supervisor"
```

---

## Observability: Tracing Multi-Agent Runs

Multi-agent systems are harder to debug than single-agent loops. LangSmith tracing is essential:

```python
os.environ["LANGSMITH_TRACING"] = "true"
os.environ["LANGSMITH_PROJECT"] = "multi-agent-support"
```

The trace shows:
- The supervisor's decision-making process
- Each specialist agent's full execution tree
- Shared state at each step
- Which agent returned what
- Total tokens and latency per agent

Each sub-graph invocation appears as a nested trace under the parent run.

---

## Production Patterns

### 1. Agent registry

For systems with many specialist agents, use a registry pattern:

```python
AGENT_REGISTRY = {
    "billing": {
        "agent": billing_agent_app,
        "description": "Handles invoices, payments, refunds",
        "max_retries": 2,
        "timeout_seconds": 30,
    },
    "tech_support": {
        "agent": tech_support_app,
        "description": "Technical troubleshooting and diagnostics",
        "max_retries": 1,
        "timeout_seconds": 60,
    },
    "research": {
        "agent": research_agent_app,
        "description": "Knowledge base research and document analysis",
        "max_retries": 3,
        "timeout_seconds": 120,
    },
}

# Dynamic tool creation from registry
for name, config in AGENT_REGISTRY.items():
    @tool
    def make_agent_tool(name=name, config=config):
        """Closure to create a tool for each agent."""
        ...
```

### 2. Supervisor context window management

The supervisor sees all messages from all agents. For long conversations, the context window fills up. Strategies:
- Summarise agent results before feeding back to the supervisor.
- Use a separate state field for "supervisor_summary" that truncates old history.
- Set `max_turns` to prevent infinite loops.

---

## Common Mistakes

- **Agents sharing the same thread_id.** Each specialist agent needs its own thread ID for checkpoint isolation. Use `uuid4()` per invocation.
- **Infinite supervisor loops.** Without a `max_turns` or `FINISHED` detection, the supervisor can loop forever routing between agents.
- **Flat state schema.** When state is shared across agents, all fields are visible to all nodes. Use namespaced fields (e.g., `billing_result`, `tech_result`) to avoid collisions.
- **Ignoring the supervisor's context window.** Every agent result appended to messages increases token usage. Summarise when possible.
- **Single model for all agents.** The supervisor and specialist agents can (and should) use different models — a cheaper model for routing, a more capable model for complex tasks.

---

## Interview Takeaway

Multi-agent supervision is the orchestrator-worker pattern implemented in LangGraph. A Lead AI Engineer should be able to describe three design options (agents as tools, supervisor node with router, sub-graphs with shared state) and the tradeoffs between them. When asked "design a customer support system with multiple specialists", start with the supervisor pattern, explain how routing works, how errors propagate, and how to trace through the full execution tree.

The supervisor pattern scales from 2 agents to 20. The same architecture that routes to billing vs tech support can route to data analysis, report generation, compliance checking, and email composition agents.

---

*Next in series: Pydantic Structured Output in LangGraph — typed, validated outputs from your agent graphs.*

# The Lead AI Engineer's Framework Decision Matrix: LangGraph vs OpenAI SDK vs CrewAI

**Series 7 · Agent Framework Tradeoff Synthesis | Read time: ~12 min**

You are the Lead AI Engineer for a hyper-automation initiative at an FTSE 100 enterprise. Your team needs to deliver agentic systems — some trivial, some deeply complex. The first question you will face in any architecture review is: *which framework, and why?*

This article builds the decision matrix that a Lead AI Engineer carries in their head. We compare LangGraph, OpenAI Agents SDK, and CrewAI across five axes: state management, complexity ceiling, observability, production readiness, and MCP support. The output is a crisp, interview-ready mental model you can deploy in any architecture discussion.

---

## Why Three Frameworks? (The AutoGen Cut)

Before we compare, understand the landscape. Four frameworks dominate the agent ecosystem: LangGraph, OpenAI Agents SDK, CrewAI, and AutoGen. We cut AutoGen deliberately.

AutoGen is the least deployed in production at FTSE 100 scale. It introduces conversational agent patterns that overlap with LangGraph's supervision topology, but with a more academic API and weaker production tooling. Given limited prep time, three frameworks — each covering a distinct design point — is the stronger signal to an interviewer.

| Framework | Core Metaphor | Best For |
|-----------|--------------|----------|
| LangGraph | Explicit state graph | Complex workflows, conditional branching, persistent state |
| OpenAI Agents SDK | Agent loop + handoffs | Simple single-agent, tool use, guardrails |
| CrewAI | Role-based crews | Rapid multi-agent prototyping, agent-as-persona |

The decision matrix makes this concrete.

---

## Axis 1: State Management

State management is the single most important axis. It determines how your agent remembers context, routes decisions, and handles multi-turn interactions.

### LangGraph: Explicit StateGraph

LangGraph models state as a typed schema that flows through every node. You define the shape up front, and every node reads from and writes to the same state object.

```python
from typing import TypedDict, Annotated, List
from langgraph.graph import StateGraph, END
import operator

class AgentState(TypedDict):
    messages: Annotated[List[dict], operator.add]
    customer_id: str
    ticket_id: str
    approval_status: str
    draft_response: str

graph = StateGraph(AgentState)
graph.add_node("classify", classify_ticket)
graph.add_node("research", research_kb)
graph.add_node("draft", draft_response)
graph.add_node("approval", human_approval)
graph.add_node("send", send_email)
graph.add_node("revise", revise_draft)

graph.add_conditional_edges(
    "approval",
    lambda state: "send" if state["approval_status"] == "approved" else "revise"
)
```

The explicit schema means:
- Every node's contract is visible in the type definition.
- State mutations are traceable — you can replay any run and inspect every intermediate state.
- Conditional routing is deterministic and testable.

**Tradeoff:** More boilerplate. You must define the schema before you build.

### OpenAI Agents SDK: Implicit Agent Loop State

The SDK keeps state internal to the agent loop. Each turn appends to a conversation history managed by the framework.

```python
from agents import Agent, Runner

agent = Agent(
    name="Support Agent",
    instructions="You handle customer support tickets. "
                "Research the knowledge base before drafting responses. "
                "Do NOT send without approval.",
    tools=[research_tool, draft_tool, send_tool]
)

result = Runner.run_sync(agent, f"Ticket #{ticket_id}: {query}")
```

The loop is simple: LLM → tool call → observation → next LLM call. You don't manage state directly — the framework does it.

**Tradeoff:** You lose visibility into intermediate state. You cannot easily pause, inspect, or branch mid-loop. For simple tool-use flows this is a feature; for complex workflows it's a constraint.

### CrewAI: Crew-Level Implicit State

CrewAI manages state at the crew level. Each agent has its own context (role + backstory + goals), and tasks pass outputs between agents sequentially or through a manager.

```python
from crewai import Agent, Task, Crew, Process

researcher = Agent(role="Lead Researcher", goal="...", backstory="...")
writer = Agent(role="Outreach Writer", goal="...", backstory="...")
scheduler = Agent(role="Scheduler", goal="...", backstory="...")

research_task = Task(description="Research the lead", agent=researcher)
write_task = Task(description="Write email", agent=writer)
schedule_task = Task(description="Schedule meeting", agent=scheduler)

crew = Crew(
    agents=[researcher, writer, scheduler],
    tasks=[research_task, write_task, schedule_task],
    process=Process.sequential
)
```

State is implicit — the output of one task becomes context for the next. There is no shared state object or conditional routing within a crew.

**Tradeoff:** You cannot model complex branching. CrewAI is designed for pipelines, not state machines.

### Decision Rule

| If your agent needs... | Pick |
|------------------------|------|
| Conditional branching, persistent state, human-in-the-loop | LangGraph |
| Simple tool-use with minimal state management | OpenAI SDK |
| Role-based pipeline with no branching | CrewAI |

---

## Axis 2: Complexity Ceiling

Complexity ceiling answers: *how complicated a system can this framework express before it fights you?*

### LangGraph — High Ceiling

LangGraph can express arbitrary directed graphs with cycles, conditional edges, parallel branches, and subgraphs. There is essentially no ceiling — you can model any workflow expressible as a state machine. This includes:

- Loops (e.g., revise → re-approve → resend)
- Parallel forks (e.g., research multiple sources simultaneously)
- Nested subgraphs (e.g., each agent in a supervisor topology is its own graph)

```python
# Parallel research fork
builder = StateGraph(AgentState)
builder.add_node("research_a", lambda s: research(s, source="kb"))
builder.add_node("research_b", lambda s: research(s, source="ticket_history"))
builder.add_node("synthesize", lambda s: synthesize(s))
builder.add_edge(["research_a", "research_b"], "synthesize")
```

The cost is API surface — LangGraph's API is larger and steeper.

### OpenAI Agents SDK — Medium Ceiling

The SDK's handoff mechanism lets you create a DAG-like structure: agent A hands off to agent B, which hands off to agent C. This is sufficient for sequential workflows with clear handoff points.

```python
triage_agent = Agent(name="Triage", handoffs=[billing_agent, support_agent])
billing_agent = Agent(name="Billing", handoffs=[refund_agent])
refund_agent = Agent(name="Refund", tools=[process_refund])
```

You cannot model cycles, shared state between agents, or parallel execution via handoffs. The SDK is designed for a tree of agent calls, not arbitrary graphs.

### CrewAI — Low Ceiling

CrewAI supports two process types: sequential and hierarchical. Sequential is a linear chain. Hierarchical has a manager agent that delegates to workers.

Both are pipeline patterns. You cannot model:
- Conditional routing (skip a task based on output)
- Loops (repeat a task until condition met)
- Parallel tasks (run two tasks simultaneously and merge)

### Decision Rule

| Complexity Level | Framework | Example |
|-----------------|-----------|---------|
| Simple tool-use, 1 agent | OpenAI SDK | "Research and summarize this URL" |
| Sequential pipeline, 2-3 agents | CrewAI | "Research → Write → Schedule" |
| Complex graph, cycles, conditional | LangGraph | "Ticket resolution with revision loop" |

---

## Axis 3: Observability

An unobservable agent is a production incident waiting to happen. Each framework offers a different tier of observability.

### LangGraph + LangSmith — Full Stack

LangSmith provides:
- Run-level traces with full state snapshots
- Token usage, latency, LLM call details per node
- Evaluation datasets with custom evaluators
- Comparison view for A/B testing agent versions

```python
from langsmith import traceable
from langsmith.evaluation import evaluate

@traceable
def my_agent_run(input: dict) -> dict:
    # Full trace captured automatically
    return run_agent(input)

# Evaluation
evaluate(
    my_agent_run,
    data="support-ticket-eval",
    evaluators=[response_quality, hallucination_check]
)
```

LangGraph's explicit state model means every state transition is automatically logged. You can replay any run step-by-step.

### OpenAI Agents SDK — Built-In Tracing

The SDK includes tracing out of the box:

```python
from agents import set_tracing_export

# Traces are captured automatically for every run
result = Runner.run_sync(agent, input)
```

You get agent loop traces, tool call details, and token counts. The tracing is sufficient for debugging and basic monitoring — but it lacks LangSmith's evaluation framework, custom evaluators, and version comparison.

### CrewAI — Event Emitters

CrewAI provides callback-based observability:

```python
from crewai import Crew
from crewai.callbacks import CrewCallback

class MyCallback(CrewCallback):
    def on_task_start(self, task, agent, **kwargs):
        print(f"Task {task.description} starting on {agent.role}")

    def on_task_end(self, task, output, **kwargs):
        print(f"Task complete: {output}")

crew = Crew(
    agents=[...],
    tasks=[...],
    callbacks=[MyCallback()]
)
```

You get structured events for task lifecycle, but no built-in trace viewer, evaluation pipeline, or comparison tool.

### Decision Rule

| Observability Need | Framework Pair |
|-------------------|----------------|
| Full eval pipeline, custom evaluators, A/B comparison | LangGraph + LangSmith |
| Debug-level traces, basic monitoring | OpenAI SDK (built-in) |
| Custom event pipeline, integrate with existing observability | CrewAI + callbacks |

---

## Axis 4: Production Readiness

Production readiness considers deployment, error handling, scaling, and operational complexity.

### OpenAI Agents SDK — Simplest to Deploy

The SDK has the lowest deployment surface. An agent is a Python function call. You can wrap it in a FastAPI endpoint in minutes.

```python
from fastapi import FastAPI
from agents import Agent, Runner

app = FastAPI()
agent = Agent(name="Support", tools=[...])

@app.post("/agent")
async def handle_ticket(ticket: TicketInput):
    result = await Runner.run(agent, ticket.query)
    return {"response": result.final_output}
```

No state persistence layer to manage (unless you add one). No graph compilation step. The tradeoff is that you cannot pause and resume agent runs — each invocation is a complete loop.

### LangGraph — Most Control

LangGraph requires a runtime. You compile the graph and invoke it, optionally with a checkpointer for persistence.

```python
from langgraph.checkpoint.memory import MemorySaver

checkpointer = MemorySaver()
app = graph.compile(checkpointer=checkpointer)

# Invoke with thread_id for state persistence
result = app.invoke(
    {"messages": [{"role": "user", "content": query}]},
    config={"configurable": {"thread_id": ticket_id}}
)
```

You need:
- A checkpointer backend (in-memory for dev, SQLite/PostgreSQL for prod)
- Graph compilation as a deployment step
- Thread management for concurrent conversations

This is more operational overhead but enables human-in-the-loop, pause/resume, and run replay.

### CrewAI — Fastest to Prototype

CrewAI has the least deployment ceremony. Define agents, tasks, crew, call `kickoff()`. The framework handles execution orchestration.

```python
result = crew.kickoff(inputs={"lead_name": lead_name})
```

The tradeoff: limited control over execution, no built-in pause/resume, and the implicit process flow makes debugging harder in production.

### Decision Rule

| Production Concern | Winner |
|--------------------|--------|
| Zero-to-deployment speed | CrewAI |
| Debugging complex failures | LangGraph (replay + state snapshots) |
| Minimal operational overhead | OpenAI SDK |
| Human-in-the-loop / pause-resume | LangGraph |

---

## Axis 5: MCP Support

Model Context Protocol (MCP) is the universal tool integration layer. A Lead AI Engineer should design systems where tools are framework-agnostic.

All three frameworks can consume MCP tools, but the integration depth varies.

### LangGraph — Easiest to Extend

LangGraph's tool node accepts any callable, including MCP client wrappers. Because LangGraph gives you full control over the tool-calling loop, you can wire MCP tools with custom error handling, retry logic, and auth.

```python
from langgraph.prebuilt import ToolNode
from my_mcp_client import McpClient

mcp = McpClient("api-gateway")
tools = [mcp.get_tool("get_customer"), mcp.get_tool("create_ticket")]
tool_node = ToolNode(tools)
graph.add_node("tools", tool_node)
```

### OpenAI Agents SDK — Native Function Tool

MCP tools map naturally to the SDK's `function_tool` decorator:

```python
from agents import function_tool
from my_mcp_client import McpClient

mcp = McpClient("api-gateway")

@function_tool
async def get_customer(customer_id: str) -> dict:
    return await mcp.call("get_customer", {"id": customer_id})

agent = Agent(name="...", tools=[get_customer])
```

### CrewAI — Tool Attachment

CrewAI agents accept tools as a list. MCP tools work as long as they implement the tool interface:

```python
researcher = Agent(
    role="Researcher",
    tools=[mcp_tool_1, mcp_tool_2]
)
```

All three work. LangGraph gives the most control over the tool-calling lifecycle; OpenAI SDK gives the cleanest integration for simple tools.

---

## The Decision Matrix

| Axis | LangGraph | OpenAI SDK | CrewAI |
|------|-----------|------------|--------|
| **State management** | Explicit StateGraph — full control | Implicit agent loop — simple | Implicit task output — minimal |
| **Complexity ceiling** | Arbitrary graphs (high) | DAG with handoffs (medium) | Sequential/hierarchical (low) |
| **Observability** | +LangSmith: full eval stack | Built-in tracing | Event callbacks |
| **Production readiness** | Most control, most ops | Simplest deployment | Fastest prototype |
| **MCP support** | Full control over tool lifecycle | Clean function_tool integration | Drop-in via tool list |

---

## The Interview Talking Point Template

When an interviewer asks "Why this framework?", use this template from the coach's section 3.2:

> *"For a simple single-agent tool-use workflow with light guardrails, I'd reach for **OpenAI Agents SDK** — less boilerplate, built-in tracing, and the handoff mechanism is clean. For anything with conditional branching, persistent state, or human-in-the-loop, **LangGraph** wins because the explicit state graph makes complex flows testable and debuggable. **CrewAI** is my go-to when I need role-based multi-agent collaboration fast — it trades control for speed, which is the right call for early prototyping or when agents map naturally to roles."*

This template covers all three frameworks in one breath, shows clear decision criteria, and demonstrates production awareness.

---

## The Test: 5 Interview Questions

Check your understanding by answering these:

1. **"You need an agent that can call 3 APIs, with no conditional logic. Which framework?"** → OpenAI SDK. Minimal boilerplate, built-in tracing, one agent loop.

2. **"Your agent needs a human approval step, and if rejected, it must revise and resubmit. Which framework?"** → LangGraph. The cycle requires a state machine with conditional edges. Only LangGraph handles loops naturally.

3. **"You need 3 agents collaborating on a pipeline — research, then write, then review. But there's no branching. Which framework?"** → CrewAI. The sequential process maps exactly to CrewAI's design. You get it working in minutes.

4. **"You're building a platform where different teams will write agents using different frameworks. How do you share tools?"** → MCP. Build one MCP server that exposes all internal APIs. Every framework can consume it.

5. **"LangGraph vs CrewAI for multi-agent — what's your actual decision rule?"** → If the multi-agent workflow is a pipeline with clear role boundaries, CrewAI. If agents need to share state, route conditionally, or loop, LangGraph. CrewAI trades control for speed; LangGraph trades speed for control.

---

## Closing Takeaway

The Lead AI Engineer's job is not to master one framework — it's to know which framework *for which job*. Carry the decision matrix in your head. When the skeptical architect asks "Why not just use X for everything?", you have a five-axis answer ready.

In the next post, we put this matrix to work in a mock interview — answering the top 5 agent architecture questions live.

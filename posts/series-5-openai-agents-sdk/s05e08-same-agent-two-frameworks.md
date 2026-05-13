# The Same Agent, Two Frameworks: Building a Research Assistant with OpenAI Agents SDK and LangGraph

A research assistant agent that takes a topic, searches the web, summarizes findings, generates a structured report, and emails it — implemented identically in both the OpenAI Agents SDK and LangGraph. Same agent, two frameworks. The goal is not to declare a winner but to understand what each framework reveals and conceals.

## The Agent Specification

```
Input:  Research topic (string)
Steps:
  1. Search the web for the latest information on the topic
  2. Summarize the top 3 results
  3. Generate a structured report with title, findings, and sources
  4. Email the report to a predefined address
Output: Confirmation message with report summary
```

## Implementing in OpenAI Agents SDK

The SDK approach defines one agent per capability, chains them with handoffs, and lets the runner manage the loop:

```python
import asyncio
from agents import Agent, Runner, function_tool, trace
from agents.hosted_tools import WebBrowserTool
import smtplib
from email.message import EmailMessage

# ── Function Tools ──────────────────────────────────────────

@function_tool
async def search_web(query: str) -> list[dict]:
    """Search the web for information on the given query."""
    # In production, use a real search API (SerpAPI, Bing, etc.)
    return [
        {"title": "Result 1", "snippet": "Summary of result 1..."},
        {"title": "Result 2", "snippet": "Summary of result 2..."},
        {"title": "Result 3", "snippet": "Summary of result 3..."},
    ]

@function_tool
async def send_email_report(
    recipient: str, subject: str, body: str
) -> str:
    """Send an email report."""
    msg = EmailMessage()
    msg.set_content(body)
    msg["Subject"] = subject
    msg["To"] = recipient
    # In production: configure SMTP server
    # with smtplib.SMTP("smtp.company.com") as s:
    #     s.send_message(msg)
    return f"Email sent to {recipient} with subject '{subject}'"

# ── Agents ──────────────────────────────────────────────────

search_agent = Agent(
    name="SearchAgent",
    instructions=(
        "You are a web search specialist. "
        "Use the search_web tool to find information. "
        "Present the top results clearly."
    ),
    tools=[search_web, WebBrowserTool()],
)

summarizer_agent = Agent(
    name="SummarizerAgent",
    instructions=(
        "You are a research summarizer. "
        "Read the search results and produce a concise summary "
        "of the top 3 findings. Include source attribution."
    ),
)

report_agent = Agent(
    name="ReportAgent",
    instructions=(
        "You are a report writer. Generate a structured report "
        "with the following sections:\n"
        "- Title\n"
        "- Key Findings (3 bullet points)\n"
        "- Detailed Analysis\n"
        "- Sources\n"
        "Use the send_email_report tool to deliver the final report."
    ),
    tools=[send_email_report],
)

# Orchestrator — routes to search → summarize → report
orchestrator = Agent(
    name="ResearchOrchestrator",
    instructions=(
        "You run a research pipeline:\n"
        "1. First, handoff to SearchAgent to gather information.\n"
        "2. Then, handoff to SummarizerAgent to condense findings.\n"
        "3. Finally, handoff to ReportAgent to write and email the report.\n"
        "Execute these steps in order."
    ),
    handoffs=[search_agent, summarizer_agent, report_agent],
)

# ── Run ─────────────────────────────────────────────────────

async def run_sdk():
    with trace("research_assistant_sdk"):
        result = await Runner.run(
            orchestrator,
            "Latest advancements in solid-state battery technology",
        )
    print(result.final_output)

asyncio.run(run_sdk())
```

**What the SDK reveals:**
- The agent topology — each agent has a clear role
- The handoff chain — orchestrator delegates to search → summarize → report
- Tool definitions — `@function_tool` makes the contract visible

**What the SDK conceals:**
- The loop iterations — how many times did the LLM call tools before producing output?
- The state between steps — what data passes from SearchAgent to SummarizerAgent? It is entirely in the conversation history.
- Error recovery — if search fails, does the pipeline continue or abort? The SDK returns the error as a tool message and the LLM decides.
- Validation — did the report contain all required sections? Only the LLM's adherence to instructions enforces this.

## Implementing in LangGraph

The LangGraph implementation builds the same pipeline as an explicit state machine:

```python
import operator
from typing import TypedDict, Annotated, List
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver
from langgraph.prebuilt import ToolNode
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, AIMessage, ToolMessage
from langchain_core.tools import tool

# ── State Schema ────────────────────────────────────────────

class ResearchState(TypedDict):
    topic: str
    search_results: List[dict]
    summary: str
    report: str
    email_status: str
    messages: Annotated[List, operator.add]
    errors: List[str]

# ── Tools ───────────────────────────────────────────────────

@tool
def search_web(query: str) -> list[dict]:
    """Search the web for information."""
    return [
        {"title": "Result 1", "snippet": "Summary of result 1..."},
        {"title": "Result 2", "snippet": "Summary of result 2..."},
        {"title": "Result 3", "snippet": "Summary of result 3..."},
    ]

@tool
def send_email_report(recipient: str, subject: str, body: str) -> str:
    """Send an email report."""
    return f"Email sent to {recipient} with subject '{subject}'"

tools = [search_web, send_email_report]
tool_node = ToolNode(tools)
model = ChatOpenAI(model="gpt-4o").bind_tools(tools)

# ── Node Functions ──────────────────────────────────────────

def search_node(state: ResearchState) -> dict:
    """Search the web for the given topic."""
    result = model.invoke([
        HumanMessage(
            content=f"Search the web for: {state['topic']}. "
                    f"Use the search_web tool to find information."
        )
    ])
    return {"messages": [result]}

def execute_tools(state: ResearchState) -> dict:
    """Execute any tool calls from the last AI message."""
    result = tool_node.invoke(state)
    return {"messages": [result]}

def summarize_node(state: ResearchState) -> dict:
    """Summarize search results."""
    search_content = "\n".join(
        f"{r['title']}: {r['snippet']}"
        for r in state.get("search_results", [])
    )
    result = model.invoke([
        HumanMessage(
            content=f"Summarize these findings:\n{search_content}"
        )
    ])
    return {
        "summary": result.content,
        "messages": [result],
    }

def report_node(state: ResearchState) -> dict:
    """Generate structured report."""
    prompt = (
        f"Write a structured report on '{state['topic']}':\n"
        f"## Key Findings\n\n"
        f"## Detailed Analysis\n{state['summary']}\n\n"
        f"## Sources\n"
    )
    result = model.invoke([HumanMessage(content=prompt)])
    return {"report": result.content, "messages": [result]}

def email_node(state: ResearchState) -> dict:
    """Send the report via email."""
    result = model.invoke([
        HumanMessage(
            content=f"Send an email with subject 'Research Report: {state['topic']}' "
                    f"and body:\n{state['report']}"
        )
    ])
    return {"messages": [result], "email_status": "sent"}

def route_after_search(state: ResearchState) -> str:
    """Determine next step after search."""
    last_message = state["messages"][-1]
    if hasattr(last_message, "tool_calls") and last_message.tool_calls:
        return "tools"
    if state.get("search_results"):
        return "summarize"
    return "search"  # retry

# ── Build Graph ────────────────────────────────────────────

builder = StateGraph(ResearchState)

builder.add_node("search", search_node)
builder.add_node("tools", execute_tools)
builder.add_node("summarize", summarize_node)
builder.add_node("report", report_node)
builder.add_node("email", email_node)

builder.set_entry_point("search")
builder.add_conditional_edges("search", route_after_search)
builder.add_edge("tools", "search")
builder.add_edge("summarize", "report")
builder.add_edge("report", "email")
builder.add_edge("email", END)

graph = builder.compile(checkpointer=MemorySaver())

# ── Run ─────────────────────────────────────────────────────

async def run_langgraph():
    config = {"configurable": {"thread_id": "research-001"}}
    state = {
        "topic": "Latest advancements in solid-state battery technology",
        "search_results": [],
        "summary": "",
        "report": "",
        "email_status": "",
        "messages": [],
        "errors": [],
    }

    async for event in graph.astream_events(state, config, version="v2"):
        if event["event"] == "on_chain_end":
            print(f"Node completed: {event['name']}")

    final_state = graph.get_state(config)
    print(final_state.values["report"])
    print(f"Email: {final_state.values['email_status']}")

asyncio.run(run_langgraph())
```

**What LangGraph reveals:**
- The exact state at every step — `search_results`, `summary`, `report`, `email_status` are separate keys you can inspect
- The routing logic — `route_after_search` is visible Python code, not an LLM prompt
- Error recovery — you can add fallback edges for each node
- Iteration count — the loop cycles through search → tools → search until no more tool calls
- Validation — you can add a `validate_report` node before `email` that checks for required sections

**What LangGraph conceals:**
- The agent topology is implicit in the graph structure — you read edges to understand the flow
- Tool binding requires manual `bind_tools` and `ToolNode` — the framework does not auto-discover tools
- The code is ~3x longer for the same pipeline

## Side-by-Side Comparison

| Dimension | OpenAI SDK (60 lines) | LangGraph (130 lines) |
|---|---|---|
| Agent definition | `Agent(...)` per role | `StateGraph` + node functions |
| Tool registration | `@function_tool` decorator | `@tool` decorator + `ToolNode` |
| Handoff/routing | `handoffs=[...]` (LLM decides) | Conditional edge function (code decides) |
| State visibility | Hidden (message list) | Explicit (TypedDict keys) |
| Error handling | Tool message → model decides | Custom edge → error handler node |
| Testing a single step | Must run full agent | Unit-test each node function |
| Debugging | Trace dashboard | State inspection at any point |
| Adding validation | Output guardrail decorator | Extra node + conditional edge |
| Hosted tools (Code Interpreter, Web) | Native | Not supported |
| Checkpointing | Not built-in | MemorySaver / SqliteSaver |
| Human-in-the-loop | Not supported | `interrupt()` / `Command(resume=True)` |

## The Same Failure, Two Debugging Experiences

Consider: the search tool returns zero results.

**SDK debugging:** You open the trace. You see the LLM called `search_web` with `query="..."` and received an empty list. The LLM then produced "No results found" as text and stopped. You read the trace messages to understand why.

```python
# You see this in the trace:
# span tool.call: search_web(query="solid-state battery 2025") → []
# span llm.call: "I couldn't find any results. Try a different query?"
```

**LangGraph debugging:** You inspect the state after the search + tools cycle:

```python
state = graph.get_state(config)
print(state.values["search_results"])  # []
print(state.values["errors"])          # []
# You add a conditional edge: if no results, go to retry_search node
```

Then add a retry node with a modified query:

```python
def retry_search_node(state: ResearchState) -> dict:
    modified_query = f"{state['topic']} 2025 latest developments"
    result = model.invoke([
        HumanMessage(content=f"Search again: {modified_query}")
    ])
    return {"messages": [result]}

builder.add_node("retry_search", retry_search_node)
builder.add_conditional_edges(
    "tools",
    lambda s: "retry_search" if not s.get("search_results") else "summarize",
)
```

The LangGraph debugging path is more code but gives you surgical control. The SDK path is faster but relies on the LLM to handle the failure — which may or may not work.

## Production Decisions for This Agent

### Decision 1: Should search be retryable?

- **SDK**: The LLM automatically retries if you tell it to in instructions: `"If search returns no results, try a different query."` This works but is not guaranteed.
- **LangGraph**: Add a `MAX_RETRIES` counter to state, a `retry_search` node, and a conditional edge that routes to `error_handler` after 3 failures. Deterministic and observable.

### Decision 2: Should email sending be idempotent?

- **SDK**: The function tool runs once per call. If the LLM calls it twice (possible with retry logic), two emails send. You need idempotency keys inside the function tool.
- **LangGraph**: The `email_status` state key prevents re-execution. A conditional edge checks `email_status` before entering the email node.

### Decision 3: Should the report be validated before sending?

- **SDK**: Add an output guardrail on `report_agent` that checks for required sections.
- **LangGraph**: Add a `validate_report` node with explicit schema checks, and a conditional edge that routes to `report` (retry generation) or `email` (pass).

## Decision Matrix: SDK vs LangGraph for This Agent

| Requirement | Better Fit | Why |
|---|---|---|
| Prototype in 1 hour | SDK | 60 lines, no graph wiring |
| Production with retry logic | LangGraph | Explicit retry state + edges |
| Compliance (audit trail of every step) | LangGraph | Full state history |
| Uses hosted web browser | SDK | Native WebBrowserTool |
| Has PII in the report | SDK | Simpler to add PII guardrails |
| Report validation before email | LangGraph | Validate node + conditional edge |
| Reusing this pipeline for 20 topics/day | Either | Both stateless — scale horizontally |
| Debugging a rare failure at 2 AM | LangGraph | State inspection without replay |

## The Integrated Architecture (Both Frameworks)

For a real FTSE 100 deployment, the most pragmatic architecture combines both:

```
                    ┌─────────────────────────────┐
                    │   API Gateway / Trigger      │
                    └─────────────┬───────────────┘
                                  │
                    ┌─────────────▼───────────────┐
                    │   Request Classifier         │
                    │   (OpenAI SDK — fast path)   │
                    └─────────────┬───────────────┘
                                  │
              ┌───────────────────┼───────────────────┐
              │ Simple research   │ Complex research   │
              ▼                   ▼                   ▼
    ┌──────────────────┐  ┌─────────────────────────────┐
    │ SDK Agent        │  │ LangGraph Pipeline          │
    │ (search → report)│  │ (search → validate →        │
    │ trace()          │  │  summarize → review → email)│
    │ Guardrail: output│  │ Checkpointer: Postgres      │
    └──────────────────┘  │ Human-in-loop: if doubt    │
                          └─────────────────────────────┘
                                   │
                          ┌────────▼────────┐
                          │  Evaluation      │
                          │  (LangSmith)     │
                          └─────────────────┘
```

- **Simple** (known topic, standard format) → SDK agent, 100ms, zero infra
- **Complex** (ambiguous topic, requires validation, compliance) → LangGraph, full state machine, checkpoints, HITL
- **Evaluation** → LangSmith cross-cut for both paths

## Key Takeaways

1. **The SDK is faster to build.** 60 lines vs 130 lines for the same pipeline. The gap widens with complexity — the SDK stays linear, LangGraph grows with each conditional branch.

2. **LangGraph is easier to debug.** Every state key is inspectable. Every decision point is visible Python code. The SDK's hidden message list becomes opaque when things go wrong.

3. **Hosted tools are an SDK advantage.** WebBrowserTool and CodeInterpreterTool do not exist in LangGraph. If you need them, the SDK is the pragmatic choice.

4. **State management is LangGraph's killer feature.** Explicit state keys, persistence, and checkpointing are table stakes for long-running, multi-step compliance workflows.

5. **Both frameworks need LangSmith for evaluation.** SDK tracing shows you what happened. LangSmith tells you whether it was correct. They are complementary.

## Interview Takeaway

"When an interviewer asks me to design a research agent, I start with the requirements. If the requirement is 'working by end of day,' I use the OpenAI SDK. If it's 'auditable, retryable, and compliant,' I use LangGraph. And if it's both — different paths for different requests — I use both."

This answer demonstrates framework-level thinking. You are not an SDK developer or a LangGraph developer. You are an engineer who chooses the right tool for each job — which is exactly what a Lead AI Engineer does.

The kick-off prompt for this post: *"Build the same research agent (web search → summarize → generate report → email) in both OpenAI Agents SDK and LangGraph. Show the code side by side, compare state management approaches, debugging experience, deployment complexity, and operational characteristics. End with a decision matrix: 'Use OpenAI SDK when X, LangGraph when Y.'"*

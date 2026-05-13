# Customer Support Ticket Agent: A Complete LangGraph + LangSmith Production System

*Series 4 Showcase — 15 min read*

This article ties together every concept from the LangGraph + LangSmith series into a single production system: an agent that takes a support ticket, researches a knowledge base, drafts a response, gets human approval, and sends via email — with revision cycles if the human rejects the draft.

We will cover:

1. State schema design
2. Graph topology (nodes, edges, conditional routing)
3. Tool integration (knowledge base search, email send)
4. Checkpointing for multi-turn approval
5. Human-in-the-loop with interrupts
6. LangSmith tracing for full observability
7. Evaluation datasets and custom evaluators
8. Guardrails with feedback
9. A/B testing prompt versions

---

## System Overview

```
                 User submits ticket
                        │
                        ▼
              ┌──────────────────┐
              │   CLASSIFY       │
              │   ticket type    │
              └────────┬─────────┘
                       │
              ┌────────▼─────────┐
              │   RESEARCH       │
              │   KB search      │
              └────────┬─────────┘
                       │
              ┌────────▼─────────┐
              │   DRAFT          │
              │   response       │
              └────────┬─────────┘
                       │
              ┌────────▼─────────┐
              │   GUARDRAIL      │
              │   compliance     │
              └────────┬─────────┘
                       │
              ┌────────▼─────────┐
              │   HUMAN APPROVAL │◄── Interrupt point
              │   (pause here)   │
              └────────┬─────────┘
                       │
              ┌────────▼─────────┐
         ┌────┤   ROUTE DECISION │
         │    └────────┬─────────┘
         │             │
         │    ┌────────▼─────────┐
         │    │   SEND EMAIL     │
         │    └────────┬─────────┘
         │             │
         │    ┌────────▼─────────┐
         │    │      END         │
         │    └──────────────────┘
         │
         └──→ REVISE (back to DRAFT)
```

---

## 1. State Schema

The state carries everything: the ticket, research results, draft, approval status, and revision history.

```python
from typing import TypedDict, Annotated, List, Literal
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import interrupt
from pydantic import BaseModel, Field
import operator

# ── Pydantic models for structured state ──

class TicketInfo(BaseModel):
    ticket_id: str
    customer_name: str
    customer_email: str
    category: str           # "billing" | "technical" | "account" | "general"
    description: str
    priority: str           # "low" | "medium" | "high" | "critical"

class ResearchResult(BaseModel):
    kb_articles: list[str]
    relevant_policies: list[str]
    similar_tickets: list[str]

class DraftResponse(BaseModel):
    subject: str
    body: str
    tone: str
    includes_disclaimer: bool = False

class ApprovalDecision(BaseModel):
    approved: bool
    reviewer: str
    feedback: str | None = None
    timestamp: str

# ── Graph State ──

class AgentState(TypedDict):
    # Messages for the LLM
    messages: Annotated[List[dict], operator.add]

    # Business state
    ticket: TicketInfo | None
    research: ResearchResult | None
    draft: DraftResponse | None
    approval: ApprovalDecision | None
    revision_count: int

    # Control flow
    error: str | None
    guardrail_violations: list[str]
    next_step: str
```

---

## 2. Tool Definitions

Three tools: knowledge base search, email sender, and ticket lookup.

```python
from langchain_core.tools import tool

@tool
def search_knowledge_base(query: str, top_k: int = 5) -> list[dict]:
    """Search the internal knowledge base for articles matching the query."""
    results = vector_store.similarity_search(query, k=top_k)
    return [
        {"title": r.metadata["title"], "content": r.page_content[:500]}
        for r in results
    ]

@tool
def send_email_response(to: str, subject: str, body: str) -> dict:
    """Send an email response to the customer."""
    email_service = EmailService()
    message_id = email_service.send(
        to=to,
        subject=subject,
        body=body,
        template="support_response",
    )
    return {"message_id": message_id, "status": "sent", "to": to}

@tool
def lookup_ticket_history(ticket_id: str) -> dict:
    """Look up previous interactions for this ticket."""
    history = ticket_db.get_history(ticket_id)
    return {
        "ticket_id": ticket_id,
        "previous_interactions": [
            {"timestamp": h["created_at"], "summary": h["summary"]}
            for h in history[-5:]  # last 5
        ],
    }
```

---

## 3. LLM Binding

```python
from langchain_openai import ChatOpenAI

llm = ChatOpenAI(model="gpt-4o", temperature=0)

# Structured output LLMs for specific nodes
classify_llm = llm.with_structured_output(TicketInfo)
draft_llm = llm.with_structured_output(DraftResponse)
```

---

## 4. Nodes

### 4.1 Classify Node

```python
async def classify_ticket(state: AgentState) -> dict:
    """Classify the incoming ticket into a category and priority."""
    user_message = state["messages"][-1]["content"]

    ticket = classify_llm.invoke(f"""Classify this support ticket:
--- 
{user_message}
---
Extract: ticket_id (infer if missing), customer_name, customer_email,
category (billing/technical/account/general), priority (low/medium/high/critical),
and a brief description.""")

    return {
        "ticket": ticket,
        "next_step": "research",
    }
```

### 4.2 Research Node

```python
async def research_ticket(state: AgentState) -> dict:
    """Search the knowledge base for relevant articles."""
    ticket = state["ticket"]

    # Search for relevant articles
    kb_results = await search_knowledge_base.ainvoke(
        f"{ticket.category} {ticket.description}"
    )

    # Look up ticket history
    history = await lookup_ticket_history.ainvoke(ticket.ticket_id)

    research = ResearchResult(
        kb_articles=[r["title"] for r in kb_results],
        relevant_policies=[],  # populated by a second search if needed
        similar_tickets=history.get("previous_interactions", []),
    )

    return {"research": research}
```

### 4.3 Draft Node

```python
async def draft_response(state: AgentState) -> dict:
    """Draft a response based on ticket and research."""
    ticket = state["ticket"]
    research = state["research"]

    context = f"""
Ticket: {ticket.description}
Category: {ticket.category}
Priority: {ticket.priority}

Relevant KB articles: {', '.join(research.kb_articles)}
Previous interactions: {len(research.similar_tickets)}
"""

    draft = draft_llm.invoke(f"""
Based on this context, draft a response to the customer.
{context}

The response must:
- Address the customer's issue directly
- Be professional and helpful
- Include the standard disclaimer: "This is an automated response from ACME Corp Support."
- Suggest next steps if applicable
""")

    return {"draft": draft}
```

### 4.4 Guardrail Node

```python
GUARDRAIL_CHECKS = [
    ("prohibited_commitments", [
        r"we guarantee", r"100%", r"definitely will",
        r"promise.*refund", r"legal.*obligation",
    ]),
    ("pii_leakage", [
        r"\b\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}\b",  # credit card
        r"\b\d{3}-\d{2}-\d{4}\b",                       # SSN
    ]),
    ("missing_disclaimer", []),  # custom check below
]

async def guardrail_node(state: AgentState) -> dict:
    """Run output guardrails on the draft response."""
    draft = state["draft"]
    violations = []

    # Pattern-based checks
    for check_name, patterns in GUARDRAIL_CHECKS:
        for pattern in patterns:
            if re.search(pattern, draft.body, re.IGNORECASE):
                violations.append(check_name)

    # Custom check: missing disclaimer
    if "automated response" not in draft.body.lower():
        violations.append("missing_disclaimer")

    # PII redaction (auto-fix for some violations)
    cleaned_body = draft.body
    if "pii_leakage" in violations:
        # Redact credit card numbers
        cleaned_body = re.sub(
            r"\b(\d{4})[- ]?(\d{4})[- ]?(\d{4})[- ]?(\d{4})\b",
            r"\1-****-****-\4",
            cleaned_body,
        )
        violations.remove("pii_leakage")  # auto-fixed

    if violations:
        return {
            "guardrail_violations": violations,
            "draft": DraftResponse(
                subject=draft.subject,
                body=cleaned_body,
                tone=draft.tone,
                includes_disclaimer="automated response" in cleaned_body.lower(),
            ),
            "error": f"Guardrail violations: {', '.join(violations)}",
        }

    return {"guardrail_violations": []}
```

### 4.5 Human Approval Node (Interrupt)

```python
async def human_approval_node(state: AgentState) -> dict:
    """Pause and wait for human approval."""
    draft = state["draft"]

    approval_data = {
        "ticket_id": state["ticket"].ticket_id,
        "customer": state["ticket"].customer_name,
        "category": state["ticket"].category,
        "draft_subject": draft.subject,
        "draft_preview": draft.body[:300],
        "guardrail_violations": state.get("guardrail_violations", []),
        "revision_count": state["revision_count"],
    }

    # Interrupt — graph pauses here
    human_input = interrupt(
        approval_data,
        description="Manager approval required before sending response",
    )

    decision = ApprovalDecision(
        approved=human_input.get("approved", False),
        reviewer=human_input.get("reviewer", "unknown"),
        feedback=human_input.get("feedback"),
        timestamp=datetime.utcnow().isoformat(),
    )

    return {"approval": decision}
```

### 4.6 Send Email Node

```python
async def send_email_node(state: AgentState) -> dict:
    """Send the approved draft to the customer."""
    ticket = state["ticket"]
    draft = state["draft"]

    result = await send_email_response.ainvoke(
        to=ticket.customer_email,
        subject=draft.subject,
        body=draft.body,
    )

    return {
        "messages": [
            {"role": "assistant", "content": f"Response sent to {ticket.customer_email}. Message ID: {result['message_id']}"}
        ],
        "next_step": "completed",
    }
```

---

## 5. Conditional Edges (Router)

```python
def route_after_guardrail(state: AgentState) -> str:
    """If guardrails found issues that weren't auto-fixed, send for human review."""
    if state.get("guardrail_violations"):
        return "human_approval"  # human decides what to do
    return "human_approval"  # even without violations, we need approval

def route_after_approval(state: AgentState) -> str:
    """Route based on human approval decision."""
    approval = state.get("approval")
    if not approval:
        return "human_approval"  # still waiting

    if approval.approved:
        return "send_email"

    # Rejected: check revision limit
    if state["revision_count"] >= 3:
        return "send_email"  # max revisions reached, send as-is
    return "revise"

def route_after_revise(state: AgentState) -> str:
    """After revision, go back to guardrails then approval."""
    return "draft_response"
```

---

## 6. Build and Compile the Graph

```python
# ── Build Graph ──
builder = StateGraph(AgentState)

# Add nodes
builder.add_node("classify", classify_ticket)
builder.add_node("research", research_ticket)
builder.add_node("draft_response", draft_response)
builder.add_node("guardrail", guardrail_node)
builder.add_node("human_approval", human_approval_node)
builder.add_node("send_email", send_email_node)
builder.add_node("revise", revise_node)  # defined below

# Add edges
builder.add_edge(START, "classify")
builder.add_edge("classify", "research")
builder.add_edge("research", "draft_response")
builder.add_edge("draft_response", "guardrail")
builder.add_conditional_edges(
    "guardrail",
    route_after_guardrail,
    {"human_approval": "human_approval"},
)
builder.add_conditional_edges(
    "human_approval",
    route_after_approval,
    {
        "send_email": "send_email",
        "revise": "revise",
    },
)
builder.add_edge("revise", "draft_response")  # cycle back
builder.add_edge("send_email", END)

# Compile with checkpointing (required for interrupts)
checkpointer = SqliteSaver.from_conn_string("ticket_agent.db")
graph = builder.compile(checkpointer=checkpointer)
```

### Revise Node

```python
async def revise_node(state: AgentState) -> dict:
    """Revise the draft based on human feedback."""
    feedback = state["approval"].feedback

    if feedback is None:
        feedback = "Please improve the response and resubmit."

    draft = state["draft"]

    # Use the LLM to revise based on feedback
    revised = draft_llm.invoke(f"""
Revise this draft response based on the feedback received.

Original subject: {draft.subject}
Original body: {draft.body}

Feedback: {feedback}

Revision requirements:
- Address the specific feedback points
- Maintain professional tone
- Keep the standard disclaimer
- This is revision #{state['revision_count'] + 1} of 3 max
""")

    return {
        "draft": revised,
        "revision_count": state["revision_count"] + 1,
    }
```

---

## 7. Running the Agent

```python
# ── Enable LangSmith Tracing ──
import os
os.environ["LANGSMITH_TRACING"] = "true"
os.environ["LANGSMITH_PROJECT"] = "customer-support-agent"
os.environ["LANGSMITH_API_KEY"] = "your-api-key"

# ── Invoke ──
thread_config = {"configurable": {"thread_id": "TKT-67890"}}

async for event in graph.astream_events(
    {
        "messages": [
            {
                "role": "user",
                "content": "I was charged twice for my premium subscription. My account is CUST-456. I need a refund.",
            }
        ],
        "revision_count": 0,
    },
    config=thread_config,
    version="v1",
):
    event_type = event["event"]
    name = event.get("name", "")

    if event_type == "on_chain_interrupt":
        print(f"\n[INTERRUPT] Waiting for approval on {event['data']['ticket_id']}")
        print(f"  Draft preview: {event['data']['draft_preview'][:100]}...")

    elif event_type == "on_chat_model_stream":
        print(event["data"]["chunk"].content, end="", flush=True)

    elif event_type == "on_chain_end" and name in graph.nodes:
        print(f"\n[END] Node completed: {name}")
```

### Resume after human approval

```python
# Human approves
await graph.aupdate_state(
    thread_config,
    {
        "approval": ApprovalDecision(
            approved=True,
            reviewer="manager@company.com",
            feedback="Looks good, but mention the refund timeline.",
            timestamp=datetime.utcnow().isoformat(),
        )
    },
    as_node="human_approval",
)

# Or human rejects
await graph.aupdate_state(
    thread_config,
    {
        "approval": ApprovalDecision(
            approved=False,
            reviewer="manager@company.com",
            feedback="The tone is too formal. Make it friendlier and explain in simpler terms.",
            timestamp=datetime.utcnow().isoformat(),
        )
    },
    as_node="human_approval",
)

# Resume
async for event in graph.astream_events(None, config=thread_config, version="v1"):
    # Continue processing...
    pass
```

---

## 8. LangSmith Observability

The trace for a full run shows:

```
Run: ticket-agent-TKT-67890
├── classify_ticket (LLM, 1.2s, 142 tokens)
├── research_ticket
│   ├── search_knowledge_base (tool, 0.8s)
│   └── lookup_ticket_history (tool, 0.3s)
├── draft_response (LLM, 2.1s, 356 tokens)
├── guardrail_node (chain, 0.05s)
│   └── [Guardrail check: 0 violations]
├── human_approval [INTERRUPTED]
│   └── Paused for 3m 42s
├── revise_node (LLM, 1.8s, 298 tokens)      [if rejected]
├── draft_response (LLM, 1.5s, 267 tokens)   [revised draft]
├── guardrail_node (chain, 0.04s)
├── human_approval [INTERRUPTED]              [second approval]
│   └── Paused for 1m 12s
└── send_email (tool, 0.5s)
```

Each span shows inputs, outputs, duration, token counts, and errors.

---

## 9. Evaluation Dataset

Create an evaluation dataset covering the scenarios:

```python
from langsmith import Client

client = Client()

dataset = client.create_dataset(
    dataset_name="ticket-agent-eval-v1",
    description="50 ticket scenarios covering billing, technical, account, and general categories.",
)

examples = [
    {
        "inputs": {
            "messages": [{"role": "user", "content": "I was charged twice for my subscription. Need refund."}],
        },
        "reference_outputs": {
            "expected_category": "billing",
            "expected_tool_calls": ["search_knowledge_base", "lookup_ticket_history"],
            "expected_action": "process_refund",
            "needs_approval": True,
        },
        "metadata": {"category": "billing", "difficulty": "medium"},
    },
    # ... 49 more examples
]
client.create_examples(dataset_id=dataset.id, examples=examples)
```

### Custom evaluators

```python
def routing_accuracy_evaluator(run, example):
    """Check that the ticket was classified to the correct category."""
    expected = example.reference_outputs.get("expected_category")
    if not expected:
        return {"key": "routing_accuracy", "score": 1.0}

    # Find the classify node output from the run
    classify_node = find_node_output(run, "classify")
    actual = classify_node.get("ticket", {}).get("category")
    return {
        "key": "routing_accuracy",
        "score": 1.0 if actual == expected else 0.0,
        "comment": f"Expected {expected}, got {actual}",
    }

def email_sent_evaluator(run, example):
    """Check that an email was sent for approved tickets."""
    # Find if send_email tool was called
    email_calls = find_tool_calls(run, "send_email_response")
    if not email_calls:
        return {"key": "email_sent", "score": 0.0, "comment": "No email was sent"}
    return {"key": "email_sent", "score": 1.0}
```

### Run evaluation

```python
from langsmith.evaluation import evaluate

def agent_eval_fn(inputs):
    result = graph.invoke(
        inputs,
        config={"configurable": {"thread_id": f"eval-{uuid4()}"}},
    )
    return result

results = evaluate(
    agent_eval_fn,
    data="ticket-agent-eval-v1",
    evaluators=[
        routing_accuracy_evaluator,
        compliance_evaluator,       # from earlier post
        email_sent_evaluator,
    ],
    experiment_prefix="v1-prod",
)
```

---

## 10. Guardrails with Feedback

Every guardrail violation is recorded as LangSmith feedback:

```python
def record_guardrail_feedback(run_id, violation, draft):
    client.create_feedback(
        run_id=run_id,
        key="guardrail_violation",
        score=0.0,
        comment=f"Guardrail triggered: {violation}",
        source_info={
            "draft_preview": draft.body[:200],
            "auto_fixed": "pii_leakage" in draft.body,
        },
    )

# In guardrail_node:
for violation in violations:
    record_guardrail_feedback(run_id, violation, draft)
```

Analyzing feedback patterns:

```python
violations = client.list_feedback(
    project_name="customer-support-agent",
    feedback_type="guardrail_violation",
    start_time=datetime.utcnow() - timedelta(days=7),
)

from collections import Counter
violation_types = Counter(fb.comment for fb in violations)
print(violation_types.most_common(5))
```

---

## 11. A/B Testing Prompt Versions

Compare two prompt versions for the draft node:

```python
def evaluate_draft_prompt(hub_prompt_version):
    """Evaluate a specific prompt version from the Hub."""
    prompt_template = hub.pull("ticket-draft-prompt", version=hub_prompt_version)

    def agent_fn(inputs):
        # Override the draft_response node with the tested prompt
        result = graph.invoke(inputs, config={"configurable": {"thread_id": str(uuid4())}})
        return result

    results = evaluate(
        agent_fn,
        data="ticket-agent-eval-v1",
        evaluators=[compliance_evaluator, helpfulness_evaluator],
        experiment_prefix=f"draft-prompt-{hub_prompt_version}",
        metadata={"prompt_version": hub_prompt_version},
    )
    return results.summary()

# Run A/B
v3_scores = evaluate_draft_prompt("v3")
v4_scores = evaluate_draft_prompt("v4")

print(f"V3 compliance: {v3_scores['compliance']['mean']:.2%}")
print(f"V4 compliance: {v4_scores['compliance']['mean']:.2%}")
```

---

## Production Readiness Checklist

```
□ LangSmith tracing enabled for all runs
□ Evaluation dataset with 50+ scenarios
□ CI gate: routing accuracy > 90%, compliance > 95%
□ Guardrails for PII, commitments, missing disclaimer
□ Guardrail violations → LangSmith feedback
□ Human-in-the-loop for all outbound email
□ Revision limit (max 3) to prevent infinite cycles
□ Checkpointing with SqliteSaver (or PostgresSaver for multi-instance)
□ A/B testing pipeline for prompt changes
□ Prompt versioning via LangSmith Hub
□ Error handling in every node (try/except with error state)
□ Alerting on guardrail violation rate spikes
□ Audit trail via checkpoint history for compliance
```

---

## Architecture Diagram (Text)

```
                    ┌──────────────┐
                    │   START      │
                    └──────┬───────┘
                           │
                    ┌──────▼───────┐
                    │  CLASSIFY    │  ───→ TicketInfo (Pydantic)
                    │  (LLM)       │
                    └──────┬───────┘
                           │
                    ┌──────▼───────┐
                    │  RESEARCH    │  ───→ search_kb, lookup_history
                    │  (tools)     │
                    └──────┬───────┘
                           │
                    ┌──────▼───────┐
                    │  DRAFT       │  ───→ DraftResponse (Pydantic)
                    │  (LLM)       │
                    └──────┬───────┘
                           │
                    ┌──────▼───────┐
                    │  GUARDRAIL   │  ───→ compliance, PII, disclaimer
                    │  (check)     │
                    └──────┬───────┘
                           │
                    ┌──────▼───────┐
              ┌─────┤ HUMAN        │  ───→ INTERRUPT (pause)
              │     │ APPROVAL     │
              │     └──────┬───────┘
              │            │
              │     ┌──────▼───────┐
              │     │  ROUTER      │
              │     └──────┬───────┘
              │            │
              │    ┌───────┴──────────┐
              │    │                  │
         ┌────┴────▼───┐     ┌───────▼──────┐
         │  REVISE     │     │  SEND EMAIL  │  ───→ Tool: send_email
         │  (fix draft)│     │  (tool)      │
         └────┬────▲───┘     └───────┬──────┘
              │    │                 │
              └────┘                 │
           (back to DRAFT)    ┌──────▼──────┐
                              │    END      │
                              └─────────────┘


LangSmith Integration:
├── Tracing: every node, tool, LLM call
├── Feedback: guardrail violations
├── Evaluation: dataset + custom evaluators
├── Hub: prompt versioning
└── Comparison: A/B test prompt versions
```

---

## Key Design Decisions

### Why a custom graph instead of create_react_agent?

The Agent Executor works for simple ReAct loops. This system has:
- Non-linear topology (approval → revise → draft → approval)
- Multiple structured output schemas per node
- Explicit interrupt points for human-in-the-loop
- Custom guardrail checks between drafting and approval

A custom graph gives control over every state transition.

### Why Pydantic models in state?

Every node produces typed, validated output. If the LLM hallucinates a field, Pydantic catches it. If the state changes schema, the migration is explicit.

### Why SqliteSaver over MemorySaver?

MemorySaver loses state on restart. SqliteSaver persists interrupt states across process boundaries. In production, use PostgresSaver for concurrent access.

### Why a revision limit?

Without a limit, a rejected draft can cycle indefinitely. Three revisions is the sweet spot: enough for meaningful improvement, few enough to prevent stagnation.

---

## Interview Takeaway

This system demonstrates every LangGraph + LangSmith pattern in one production workflow:
- **StateGraph** with typed Pydantic state
- **Nodes and edges** including conditional routing for approval decisions
- **ToolNode** for knowledge base search and email sending
- **Checkpointing** for multi-turn approval persistence
- **Interrupts** for human-in-the-loop
- **Streaming events** for real-time UI updates
- **Tracing** every node, tool, and LLM call
- **Evaluation datasets** with custom evaluators
- **Guardrails** with LangSmith feedback loop
- **A/B testing** prompt versions via the Hub

When an interviewer asks "design a production customer support agent", start with a state diagram, define the Pydantic schemas, walk through the interrupt/resume flow for approvals, and describe how tracing + evaluation + feedback create a continuous improvement loop.

Each piece matters. The graph is the skeleton. Tracing is the nervous system. Evaluation is the immune system. Guardrails are the reflexes. Together, they make an agent that is observable, testable, safe, and improvable.

---

*End of Series 4: LangGraph + LangSmith — 17 posts covering the full framework depth.*

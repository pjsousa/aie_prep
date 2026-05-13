# From Zero to Production: Choosing Your Agent Framework for an FTSE 100 Hyper-Automation Initiative

**Series 7 · Agent Framework Tradeoff Synthesis | Read time: ~15 min**

You are the Lead AI Engineer at a FTSE 100 financial services institution. The board has approved a hyper-automation initiative: identify 20 business processes, automate them with AI agents, and deliver measurable efficiency gains within 12 months.

The processes range from trivial ("send a password reset email") to complex ("investigate a suspicious transaction, draft a SAR report, route it through compliance, get two approvals, file with the regulator, and log everything for audit").

You cannot use one framework for everything. This article walks through the real decision process: how an FTSE 100 hyper-automation initiative selects, deploys, and coexists with all four technologies — OpenAI Agents SDK, LangGraph, CrewAI, and MCP.

---

## Part 1: Requirements Analysis

Before touching code, catalogue your workloads. In our FTSE 100 initiative, the 20 processes fall into four categories:

| Category | Count | Example | Complexity |
|----------|-------|---------|------------|
| **Simple automations** | 8 | Password reset, status check, form fill | Single agent, 1-3 tools, no branching |
| **Complex workflows** | 5 | Suspicious activity report, mortgage application | Multi-step, conditional branching, human approval, audit trail |
| **Multi-agent pipelines** | 4 | Supplier onboarding, employee offboarding | Sequential role-based tasks, 3-5 agents |
| **Cross-platform integrations** | 3 | Unified reporting, cross-system data sync | Requires tools from 5+ internal APIs |

Each category maps naturally to a different architecture approach.

---

## Part 2: The Framework Allocation

### 2.1 Simple Automations → OpenAI Agents SDK

The 8 simple automations all share a profile:
- Single agent
- 1-3 tool calls
- No human approval
- No conditional branching
- Stateless — each request is independent

**Why OpenAI Agents SDK:**

```python
from agents import Agent, Runner, function_tool
from fastapi import FastAPI

app = FastAPI()

@function_tool
async def reset_password(user_id: str) -> dict:
    # Call internal IAM API
    return await iam_client.reset_password(user_id)

@function_tool
async def check_account_status(user_id: str) -> str:
    status = await crm_client.get_user_status(user_id)
    return f"Account status: {status}"

password_reset_agent = Agent(
    name="Password Reset Agent",
    instructions="Reset user passwords. Verify identity first.",
    tools=[reset_password, check_account_status]
)

@app.post("/agents/password-reset")
async def handle_reset(request: PasswordResetRequest):
    result = await Runner.run(password_reset_agent, request.query)
    return {"response": result.final_output}
```

Deployment is a single FastAPI endpoint. No state persistence. No graph compilation. No checkpointer. The SDK's built-in tracing covers debugging needs.

**Decision rationale:** For these 8 automations, LangGraph would be over-engineering. The explicit state schema, graph nodes, and checkpointer buy nothing. CrewAI's role-based abstraction adds ceremony where none is needed. The SDK gives minimum viable abstraction.

**Production considerations:**
- Deploy as a single service with 8 agent endpoints
- Built-in tracing for debugging
- Rate limiting per agent at the API gateway
- Prometheus metrics on request latency, tool call volume

### 2.2 Complex Workflows → LangGraph + LangSmith

The 5 complex workflows are the high-risk, high-value targets. They share:
- Multi-step processes with conditional branching
- Human-in-the-loop approval gates
- Full audit trail requirement
- State persistence across minutes or hours
- Revision loops (rejected → revise → resubmit)

**Why LangGraph:**

Take the Suspicious Activity Report (SAR) workflow — the most complex automation in scope.

```python
from typing import TypedDict, Annotated, List
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.postgres import PostgresSaver
import operator

class SARState(TypedDict):
    transaction_id: str
    account_id: str
    amount: float
    risk_score: float
    transaction_history: List[dict]
    sar_draft: str
    compliance_feedback: str
    compliance_approval: str      # "pending" | "approved" | "rejected"
    mlro_approval: str            # "pending" | "approved" | "rejected"
    filed_with_regulator: bool
    audit_log: Annotated[List[str], operator.add]
    revision_count: int

builder = StateGraph(SARState)

# Phase 1: Investigation
builder.add_node("investigate", investigate_transaction)
builder.add_node("check_histories", get_account_history)
builder.add_node("calculate_risk", calculate_risk_score)

# Phase 2: Drafting
builder.add_node("draft_sar", draft_sar_report)
builder.add_node("compliance_review", compliance_approval)  # interrupt
builder.add_node("mlro_review", mlro_approval)              # interrupt

# Phase 3: Resolution
builder.add_node("revise_sar", revise_based_on_feedback)
builder.add_node("file_regulator", file_with_regulator)
builder.add_node("notify_compliance", notify_compliance_team)

# Phase 4: Conditional routing
builder.add_conditional_edges(
    "compliance_review",
    lambda s: "approved" if s["compliance_approval"] == "approved" else "revise",
    {"approved": "mlro_review", "revise": "revise_sar"}
)

builder.add_conditional_edges(
    "mlro_review",
    lambda s: "approved" if s["mlro_approval"] == "approved" else "revise",
    {"approved": "file_regulator", "revise": "revise_sar"}
)

builder.add_conditional_edges(
    "revise_sar",
    lambda s: "escalate" if s["revision_count"] >= 3 else "compliance_review",
    {"compliance_review": "compliance_review", "escalate": "notify_compliance"}
)

builder.set_entry_point("investigate")
builder.add_edge("investigate", "check_histories")
builder.add_edge("check_histories", "calculate_risk")
builder.add_edge("calculate_risk", "draft_sar")
builder.add_edge("draft_sar", "compliance_review")
builder.add_edge("file_regulator", "notify_compliance")
builder.add_edge("notify_compliance", END)

# Persistence with PostgreSQL checkpointer
checkpointer = PostgresSaver.from_conn_string(CONN_STRING)
graph = builder.compile(checkpointer=checkpointer)
```

**Why this matters for FTSE 100:**

| Requirement | LangGraph Mechanism |
|-------------|-------------------|
| Audit trail | Full state snapshots at every node — replayable |
| Human approval | Native interrupt — pause for hours, resume from checkpoint |
| Revision limit | Conditional edge on `revision_count` |
| Compliance sign-off | Dual approval gates (Compliance → MLRO) |
| Regulator filing | Separate node with idempotency check |
| Financial ops | PostgreSQL checkpointer — not in-memory |

**LangSmith integration:**

```python
from langsmith import traceable
from langsmith.evaluation import evaluate

@traceable(project="sar-workflow")
def run_sar_workflow(transaction_id: str) -> dict:
    return graph.invoke(
        {"transaction_id": transaction_id},
        config={"configurable": {"thread_id": transaction_id}}
    )

# Nightly evaluation against historical SAR cases
evaluate(
    run_sar_workflow,
    data="sar-quality-dataset",
    evaluators=[
        regulator_compliance_check,   # Does draft meet FCA requirements?
        completeness_check,            # All required fields populated?
        timeliness_check               # Time from trigger to filing?
    ]
)
```

**Production considerations:**
- One LangGraph service per complex workflow (5 services)
- PostgreSQL for checkpointer state
- LangSmith tracing in prod (sampled to 10% at high volume)
- Nightly eval pipeline with alerts on score drops
- Circuit breaker: if approval interrupt exceeds 24h, escalate

### 2.3 Multi-Agent Pipelines → CrewAI

The 4 multi-agent pipelines follow a sequential pattern with clear role boundaries.

Example — Supplier Onboarding:

1. **Compliance Checker** — validates supplier credentials, sanctions list, KYC docs
2. **Contract Generator** — creates contract from templates based on supplier category
3. **Approval Router** — routes contract to appropriate signatory
4. **Provisioner** — creates accounts, assigns roles, sends welcome kit

**Why CrewAI:**

```python
from crewai import Agent, Task, Crew, Process
from crewai.callbacks import CrewCallback

compliance = Agent(
    role="Compliance Checker",
    goal="Validate supplier meets all regulatory requirements",
    backstory="10 years in financial compliance. Sanctions expert.",
    tools=[sanctions_check, kyc_validator, risk_scorer]
)

contract_gen = Agent(
    role="Contract Generator",
    goal="Generate a compliant contract from templates",
    backstory="Legal document specialist for procurement",
    tools=[contract_template_lib, clause_database]
)

approval_router = Agent(
    role="Approval Router",
    goal="Route contract to correct signatory",
    backstory="Expert in organizational authority matrices",
    tools=[authority_matrix, notification_service]
)

provisioner = Agent(
    role="Provisioner",
    goal="Set up supplier in all systems",
    backstory="Systems integration specialist",
    tools=[iam_provisioner, erp_api, vendor_portal]
)

check_task = Task(
    description="Validate {supplier_name} credentials and sanctions status",
    expected_output="Compliance report with pass/fail and risk score",
    agent=compliance
)

contract_task = Task(
    description="Generate contract for {supplier_category} supplier",
    expected_output="Contract document ready for signature",
    agent=contract_gen
)

approval_task = Task(
    description="Route contract to {signatory_level} for signature",
    expected_output="Approval status and signed contract",
    agent=approval_router
)

provision_task = Task(
    description="Set up supplier access and send welcome",
    expected_output="Provisioning confirmation",
    agent=provisioner
)

onboarding_crew = Crew(
    agents=[compliance, contract_gen, approval_router, provisioner],
    tasks=[check_task, contract_task, approval_task, provision_task],
    process=Process.sequential,
    callbacks=[AuditTrailCallback()]  # <-- production observability
)

result = onboarding_crew.kickoff(inputs={"supplier_name": name, ...})
```

**Why not LangGraph for these?** LangGraph *could* handle this, but the pipeline is purely sequential — no branching, no loops, no shared mutable state. CrewAI's role-based abstraction makes the code readable by non-AI engineers. When a compliance officer reviews the automation, they read "Compliance Checker → Contract Generator → Approval Router → Provisioner" — that maps directly to their mental model of the process.

**Why not OpenAI SDK?** Four distinct roles with different tools and personas would require either one complex agent with 10+ tools and a long system prompt, or a handoff chain. Either approach adds complexity without benefit. CrewAI's role-based architecture is the natural fit.

**Production considerations:**
- Deploy each crew as a separate service
- Custom callbacks for audit logging (every task start, end, and error)
- Timeout per task: if a task exceeds 5 minutes, abort and escalate
- CrewAI's sequential process supports retries per task

### 2.4 Cross-Platform Integrations → MCP

The 3 cross-platform integrations need to call APIs from 5+ internal systems. Without a unifying layer, every agent would need to implement auth, error handling, and rate limiting per API — once per framework.

**Why MCP:**

```
┌─────────────────────────────────────────────────────────┐
│                   Enterprise MCP Server                  │
│                                                         │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐  │
│  │  CRM     │ │ Billing  │ │  IAM     │ │ Reporting│  │
│  │  Tools   │ │  Tools   │ │  Tools   │ │  Tools   │  │
│  └────┬─────┘ └────┬─────┘ └────┬─────┘ └────┬─────┘  │
│       │            │            │            │          │
│  ┌────┴────────────┴────────────┴────────────┴────┐     │
│  │         Auth Layer (OAuth2 Client Creds)        │     │
│  └─────────────────────┬──────────────────────────┘     │
│  ┌─────────────────────┴──────────────────────────┐     │
│  │     Rate Limiter (token bucket per API)         │     │
│  └─────────────────────┬──────────────────────────┘     │
│  ┌─────────────────────┴──────────────────────────┐     │
│  │     Audit Logger (every tool call logged)       │     │
│  └─────────────────────┬──────────────────────────┘     │
│                        │                                │
│           MCP Protocol (SSE Transport)                   │
└────────────────────────┼────────────────────────────────┘
                         │
         ┌───────────────┼───────────────┐
         ▼               ▼               ▼
┌──────────────┐ ┌──────────────┐ ┌──────────────┐
│  LangGraph   │ │ OpenAI SDK   │ │   CrewAI     │
│  Agents      │ │  Agents      │ │  Crews       │
└──────────────┘ └──────────────┘ └──────────────┘
```

```
# MCP Server for a CRM tool
@mcp.tool()
async def get_customer(customer_id: str) -> dict:
    token = await auth_layer.get_token("crm")
    async with rate_limiter("crm", rpm=100):
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.get(
                    f"{CRM_BASE}/customers/{customer_id}",
                    headers={"Authorization": f"Bearer {token}"}
                )
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPStatusError as e:
            raise McpError(
                code="upstream_error",
                message=f"CRM API error: {e.response.status_code}",
                details={"status": e.response.status_code, "body": e.response.text}
            )

    await audit_logger.log("crm.get_customer", {"customer_id": customer_id})
    return data
```

**Three frameworks, one tool layer:**

```python
# Same MCP server consumed by all three frameworks

# LangGraph
tool_node = ToolNode([mcp.get_tool("get_customer"), mcp.get_tool("create_ticket")])

# OpenAI SDK
@function_tool
async def get_customer(customer_id: str) -> dict:
    return await mcp.call("get_customer", {"customer_id": customer_id})

# CrewAI
analyst = Agent(role="Analyst", tools=[mcp.get_tool("get_customer")])
```

**Production considerations for the MCP server:**
- SSE transport for containerized deployment
- OAuth2 client credentials with automatic token refresh
- Token bucket rate limiter — 100 req/min per API, 429 responses returned as MCP errors
- Structured error responses: `{code, message, details, retry_after}`
- Every tool call logged to Splunk with correlation ID
- Health endpoint: `/health` returns status of each upstream API
- Circuit breaker: if an API returns 5xx > 5% in 1 minute, open circuit for 30s

---

## Part 3: The Enterprise Architecture

The full architecture shows all four technologies coexisting in one platform:

```
                          ┌──────────────────────┐
                          │   API Gateway         │
                          │  (Rate Limit / Auth)  │
                          └────────┬─────────────┘
                                   │
              ┌────────────────────┼────────────────────┐
              ▼                    ▼                    ▼
   ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐
   │  OpenAI SDK       │  │  LangGraph       │  │  CrewAI          │
   │  8 Simple Agents  │  │  5 Complex       │  │  4 Pipeline      │
   │  (stateless)      │  │  Workflows       │  │  Crews           │
   │                   │  │  (stateful)      │  │  (role-based)    │
   │  - Password reset │  │  - SAR filing    │  │  - Supplier      │
   │  - Status check   │  │  - Mortgage app  │  │    onboarding    │
   │  - Form fill      │  │  - Claims adj.   │  │  - Employee      │
   │  - ...            │  │  - ...           │  │    offboarding   │
   └────────┬──────────┘  └────────┬─────────┘  │  - ...           │
            │                      │             └────────┬─────────┘
            │                      │                      │
            └──────────────────────┼──────────────────────┘
                                   │
                    ┌──────────────▼──────────────┐
                    │      MCP Server              │
                    │  (Universal Tool Layer)      │
                    │                              │
                    │  CRM  │  Billing │  IAM  │   │
                    │  ERP  │  HR      │  MDM  │   │
                    └──────────────────────────────┘
                                   │
                    ┌──────────────▼──────────────┐
                    │      Internal API Mesh       │
                    │  (REST / gRPC / Kafka)       │
                    └──────────────────────────────┘
```

---

## Part 4: The Decision Flowchart

When a new process enters the pipeline:

```
New Process
    │
    ▼
Does it need a human approval step?
    │
    ├── YES ──► Does it have conditional branching or loops?
    │              │
    │              ├── YES ──► LangGraph (state machine + interrupt)
    │              └── NO  ──► LangGraph (still best for audit; 
    │                            could use SDK with external approval queue)
    │
    └── NO  ──► Is it a single agent with 1-5 tools?
                   │
                   ├── YES ──► Does it need cross-API integration?
                   │              │
                   │              ├── YES ──► OpenAI SDK + MCP tools
                   │              └── NO  ──► OpenAI SDK (native tools)
                   │
                   └── NO  ──► Does it involve distinct roles 
                               (researcher, writer, approver)?
                                │
                                ├── YES ──► Is there any branching?
                                │              │
                                │              ├── NO  ──► CrewAI
                                │              └── YES ──► LangGraph 
                                │                       (branching + roles)
                                │
                                └── NO  ──► LangGraph (catch-all for 
                                           complex unknown patterns)
```

---

## Part 5: The Talking Point Template

When the interviewer asks about your framework strategy, deliver this:

> *"In our FTSE 100 hyper-automation initiative, we mapped 20 processes to four architecture patterns. Simple single-agent automations — like password reset or account status checks — went to **OpenAI Agents SDK** for the lowest boilerplate. Complex workflows with human approval, conditional branching, and audit requirements — like our SAR filing process — went to **LangGraph** with LangSmith for full observability and eval pipelines. Multi-agent pipelines with clear role boundaries — like supplier onboarding — went to **CrewAI** for development speed and business-readable code. And as a universal integration layer, we built one **MCP server** that exposes 10 internal APIs as tools consumed by all three frameworks. The result: 20 automations, 4 technology choices, one unified platform."*

---

## Part 6: Production Operational Model

| Concern | OpenAI SDK | LangGraph | CrewAI | MCP Server |
|---------|-----------|-----------|--------|------------|
| **Deployment** | Single FastAPI service | One service per workflow | One service per crew | Redundant Kubernetes deployment |
| **State** | None (stateless) | PostgreSQL checkpointer | In-memory (task outputs) | Stateless |
| **Scaling** | Horizontal (stateless) | Thread isolation per run | Per-crew instances | Horizontal (stateless) |
| **Observability** | Built-in tracing | LangSmith (traces + evals) | Custom callbacks | Structured logging + metrics |
| **Resilience** | Retry per tool call | Checkpoint replay | Task-level retry | Circuit breaker per API |
| **Audit** | Application-level | Full state snapshots | Callback events | Every tool call logged |
| **Cost** | OpenAI token cost | LangSmith + tokens | Tokens per agent | Infrastructure only |

---

## Closing Takeaway

The Lead AI Engineer's superpower is not framework expertise — it's framework *placement*. Knowing when to reach for the SDK's simplicity, when to invest in LangGraph's state machine, when to use CrewAI's role-based speed, and when to abstract with MCP.

At FTSE 100 scale, dogmatic one-framework choices fail. The real architecture is a portfolio: the right tool for each process, wired together through a universal integration layer.

This concludes the Agent Framework Tradeoff Synthesis series. You now have:
- A decision matrix comparing all three frameworks across five axes
- Mock interview answers for the five most common questions
- A complete enterprise architecture decision narrative

Go build. And own the architecture conversation.

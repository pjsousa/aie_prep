# Designing a Production Customer Support Agent: From ReAct Loops to Guardrails

**Series:** Agent Architecture & Design Patterns (Showcase)  
**Reading time:** ~15 min  
**Target:** Lead AI Engineer — FTSE 100 Hyper-automation

---

This article unifies every pattern from this series into a single, realistic system: an enterprise customer support agent for an FTSE 100 telecommunications company. Over the next 15 minutes, we'll walk through the architecture, tradeoffs, and code for each layer — from the core ReAct loop through multi-agent routing, memory management, structured output, guardrails, and human escalation.

By the end, you'll have a reference architecture you can adapt to your own production agent, and whiteboard-ready talking points for a Lead AI Engineer interview.

---

## The Requirements

Our FTSE 100 telecom company handles 50,000 support tickets per day across billing, technical support, account management, and sales. The agent system must:

1. **Handle diverse queries** — From "my wifi isn't working" to "I want to cancel my contract"
2. **Use internal tools** — CRM, billing system, network diagnostics, knowledge base
3. **Comply with regulations** — GDPR, PCI-DSS, financial conduct rules
4. **Escalate appropriately** — Refunds over $100, account deletions, and complaints
5. **Be auditable** — Every decision logged for compliance review
6. **Maintain context** — Users expect the agent to remember what they said 20 turns ago

---

## Architecture Overview

```
                         ┌─────────────────────────────────────────┐
                         │             USER CHAT                   │
                         └────────────────┬────────────────────────┘
                                          │
                          ┌───────────────▼────────────────┐
                          │       INPUT GUARDRAILS          │
                          │  • Prompt injection detection   │
                          │  • Topic policy enforcement     │
                          │  • Rate limiting                │
                          └───────────────┬────────────────┘
                                          │ (passed)
                          ┌───────────────▼────────────────┐
                          │          HYBRID MEMORY          │
                          │  • Buffer (last 3 turns)        │
                          │  • Summarization (compressed)   │
                          │  • RAG (long-term recall)       │
                          └───────────────┬────────────────┘
                                          │
                          ┌───────────────▼────────────────┐
                          │      ORCHESTRATOR AGENT         │
                          │  Classifies → routes → collects │
                          └──────┬──────────────┬───────────┘
                                 │              │
                    ┌────────────┼──────────────┼────────────┐
                    ▼            ▼              ▼            ▼
              ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐
              │ Billing  │ │   Tech   │ │ Account  │ │  Sales   │
              │ Worker   │ │ Support  │ │ Mgmt     │ │ Worker   │
              └──────────┘ └──────────┘ └──────────┘ └──────────┘
                    │            │              │            │
                    └────────────┼──────────────┼────────────┘
                                 ▼              ▼
                          ┌──────────────────────────┐
                          │     OUTPUT GUARDRAILS     │
                          │  • PII detection/redaction│
                          │  • Tool call validation   │
                          │  • Content safety         │
                          └────────────┬─────────────┘
                                       │
                          ┌────────────▼─────────────┐
                          │   ESCALATION MANAGER      │
                          │  (if guardrail fired OR   │
                          │   low confidence + risk)  │
                          └────────────┬─────────────┘
                                       │
                          ┌────────────▼─────────────┐
                          │      FINAL RESPONSE       │
                          │  (agent answer or human   │
                          │   handoff)                │
                          └──────────────────────────┘
```

---

## Layer 1: The ReAct Loop (Core)

Every agent in this system — the orchestrator and each worker — runs a ReAct loop. Here's our production implementation:

```python
import json
import asyncio
from dataclasses import dataclass, field
from openai import OpenAI
from typing import Callable

@dataclass
class ReActAgent:
    system_prompt: str
    tools: dict[str, Callable]
    model: str = "gpt-4o"
    max_steps: int = 10
    client: OpenAI = field(default_factory=OpenAI)

    async def run(self, user_input: str, context: str = "") -> str:
        messages = [
            {"role": "system", "content": self.system_prompt},
            *([{"role": "system", "content": context}] if context else []),
            {"role": "user", "content": user_input}
        ]

        for step in range(self.max_steps):
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=[tool.openai_schema() for tool in self.tools.values()],
                temperature=0
            )

            msg = response.choices[0].message

            if not msg.tool_calls:
                return msg.content

            messages.append(msg)

            # Parallel tool execution
            results = await asyncio.gather(*[
                self._execute_tool(tc)
                for tc in msg.tool_calls
            ], return_exceptions=True)

            for tc, result in zip(msg.tool_calls, results):
                if isinstance(result, Exception):
                    result = json.dumps({"error": str(result)})
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": str(result)
                })

        return "I've reached the limit of what I can investigate. Let me transfer you to a specialist."

    async def _execute_tool(self, tool_call) -> str:
        func = self.tools.get(tool_call.function.name)
        if not func:
            return json.dumps({"error": f"Unknown tool: {tool_call.function.name}"})
        args = json.loads(tool_call.function.arguments)
        return await func(**args)
```

**Design decisions:**
- **Parallel tool calls** — Multiple tool calls in one turn run concurrently
- **Error-as-output** — Tool errors are returned as structured data, not exceptions. The LLM can retry or adapt
- **Step limit** — Hard cap prevents infinite loops (an orchestrator-level guard)
- **No `while True`** — Every path terminates

---

## Layer 2: Tool Calling Architecture

Each worker has its own tool registry. Tools are typed and self-documenting:

```python
from pydantic import BaseModel, Field

class Tool:
    def __init__(self, name: str, description: str, params_schema: type[BaseModel], fn: Callable):
        self.name = name
        self.description = description
        self.params_schema = params_schema
        self.fn = fn

    def openai_schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.params_schema.model_json_schema()
            }
        }

    async def __call__(self, **kwargs) -> str:
        validated = self.params_schema(**kwargs)  # validate before execution
        result = await self.fn(**validated.model_dump())
        return json.dumps(result, default=str)
```

**Billing worker tools:**

```python
class LookupInvoiceParams(BaseModel):
    invoice_id: str = Field(description="Invoice ID format: INV-XXXXX")

class ProcessRefundParams(BaseModel):
    invoice_id: str
    amount_cents: int = Field(gt=0, lt=100_00, description="Max $99.99 without escalation")
    reason: str = Field(min_length=10)

billing_tools = [
    Tool("lookup_invoice", "Find invoice details by ID", LookupInvoiceParams, billing_api.get_invoice),
    Tool("process_refund", "Process a refund under $100", ProcessRefundParams, billing_api.refund),
    Tool("check_payment_history", "View recent payments", CheckPaymentsParams, billing_api.payments),
]
```

**Tech support worker tools:**

```python
class RunDiagnosticParams(BaseModel):
    account_id: str
    diagnostic_type: str = Field(pattern="^(speed|signal|hardware|line)$")

class ScheduleEngineerParams(BaseModel):
    account_id: str
    preferred_date: str
    time_slot: str

tech_tools = [
    Tool("run_diagnostic", "Run network diagnostic", RunDiagnosticParams, network_api.diagnostic),
    Tool("check_outage", "Check if there's a known outage", CheckOutageParams, network_api.outages),
    Tool("schedule_engineer", "Book a technician visit", ScheduleEngineerParams, scheduling_api.book),
    Tool("reboot_modem", "Send reboot signal to modem", RebootModemParams, network_api.reboot),
]
```

---

## Layer 3: Orchestrator-Worker Topology

The orchestrator classifies every incoming request and routes it to the appropriate worker. The topology is a **supervisor pattern** (from Post 4) — the orchestrator is the single routing authority.

```python
class Orchestrator:
    def __init__(self, workers: dict[str, ReActAgent]):
        self.workers = workers
        self.classifier_prompt = """Classify the customer's request into one category:
        - billing: invoices, payments, refunds, charges
        - tech_support: internet issues, equipment, outages, setup
        - account: password reset, plan change, cancellation, personal details
        - sales: new services, upgrades, promotions
        - escalation: requires human agent (complaints, legal, safety)

        Respond with ONLY the category name."""

    async def route(self, user_input: str, memory_context: str) -> tuple[str, str]:
        classification = await classifier_llm.invoke(
            f"{self.classifier_prompt}\n\nRequest: {user_input}"
        )
        category = classification.strip().lower()

        if category == "escalation":
            return await self._handle_escalation(user_input, memory_context)

        worker = self.workers.get(category)
        if not worker:
            return "I'm not sure which team handles this. Let me transfer you.", "escalation"

        response = await worker.run(user_input, memory_context)
        return response, category
```

**Why orchestrator-worker over a monolithic agent:**

| Dimension | Monolithic Agent | Orchestrator-Worker |
|-----------|-----------------|---------------------|
| Prompt size | Large (all tools + all scenarios) | Small (per-domain prompts) |
| Tool count | 15-20 | 3-5 per worker |
| Accuracy | Degrades with tool count | Stays high (narrow scope) |
| Testing | One giant prompt to test | Each worker independently testable |
| Latency | 1 LLM call per tool selection | 2 LLM calls (classify + worker) |
| Fault isolation | One bad tool affects all | Worker failure is contained |

**The cost is one extra LLM call per request (classification). At $0.01-0.03 per call, that's negligible for the reliability gain.**

---

## Layer 4: Hybrid Memory

From Post 6, we compose three memory strategies:

```python
import json
from collections import deque
import numpy as np

class HybridMemory:
    def __init__(self, llm_client, max_turns_recent: int = 6):
        self.client = llm_client
        self.buffer = deque(maxlen=max_turns_recent)
        self.summary = ""
        self.rag_store = []  # (embedding, text) pairs
        self.turn_count = 0

    async def add_turn(self, user_msg: str, agent_msg: str):
        self.turn_count += 1
        self.buffer.append((user_msg, agent_msg))

        # Store in RAG
        combined = f"User: {user_msg}\nAgent: {agent_msg}"
        embedding = await self._embed(combined)
        self.rag_store.append((embedding, combined))

        # Summarize every 10 turns
        if self.turn_count % 10 == 0:
            await self._refresh_summary()

    async def _refresh_summary(self):
        recent_text = "\n".join(
            f"Turn: {u}\nResponse: {a}"
            for u, a in self.buffer
        )
        self.summary = await self.client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": (
                    "Summarize this conversation. Preserve: "
                    "user identity/account info, issues discussed, "
                    "actions taken, unresolved items, decisions made."
                )},
                {"role": "user", "content": (
                    f"Previous summary: {self.summary}\n\n"
                    f"Recent conversation:\n{recent_text}"
                )}
            ],
            temperature=0
        )
        self.summary = self.summary.choices[0].message.content

    async def _embed(self, text: str) -> list[float]:
        resp = await self.client.embeddings.create(
            model="text-embedding-3-small",
            input=text
        )
        return resp.data[0].embedding

    async def build_context(self, user_query: str) -> str:
        # 1. Recent buffer (full fidelity)
        recent_turns = list(self.buffer)[-3:]  # Last 3 exchanges

        # 2. RAG retrieval (semantic recall)
        query_emb = await self._embed(user_query)
        similarities = [
            (text, np.dot(query_emb, emb) / (
                np.linalg.norm(query_emb) * np.linalg.norm(emb)
            ))
            for emb, text in self.rag_store
        ]
        similarities.sort(key=lambda x: x[1], reverse=True)
        top_rag = [text for text, _ in similarities[:3]]

        # 3. Compose
        parts = []
        if self.summary:
            parts.append(f"[Session Summary]: {self.summary}")
        if top_rag:
            parts.append(f"[Relevant History]: {' | '.join(top_rag)}")
        if recent_turns:
            parts.append("[Recent]:")
            parts.extend(f"User: {u}\nAgent: {a}" for u, a in recent_turns)

        return "\n\n".join(parts)

    def count_tokens(self) -> int:
        total = 0
        if self.summary:
            total += len(self.summary.split())
        total += len(self.rag_store) * 30  # approximate
        total += sum(len(u.split()) + len(a.split()) for u, a in self.buffer)
        return total * 1.3  # rough token multiplier
```

**Memory composition in the prompt:**

```
[System prompt]
[Session Summary]: User is Jane from Acme Corp (enterprise account).
Issue started as a billing question about invoice INV-4421, then
expanded into a technical issue with fiber internet. A diagnostic
was run showing signal degradation. An engineer visit is scheduled
for Friday.

[Relevant History]: User: "The invoice shows double charges for
last month." Agent: "I see INV-4421 for $240 which matches your
enterprise plan." | User: "My internet has been slow since Tuesday."

[Recent]:
User: "Can you check if the engineer can come earlier?"
Agent: I'll check available slots.

User: "Friday morning works."
```

---

## Layer 5: Structured Output for Ticket Generation

Every resolved interaction generates a structured ticket. We use Pydantic + OpenAI's structured output to guarantee the schema:

```python
from pydantic import BaseModel, Field
from typing import Literal, Optional
from datetime import datetime

class TicketResolution(BaseModel):
    """Structured output for every resolved support interaction."""
    ticket_id: str
    category: Literal["billing", "tech_support", "account", "sales", "escalation"]
    issue_summary: str = Field(description="One-line summary of the issue")
    resolution: str = Field(description="What was done to resolve it")
    actions_taken: list[str]
    is_resolved: bool
    needs_follow_up: bool
    follow_up_action: Optional[str] = None
    satisfied: bool = Field(
        description="Did the agent confirm the user's issue was resolved?"
    )
    escalation_ref: Optional[str] = Field(
        default=None,
        description="Reference ID if this was escalated to a human"
    )

async def generate_ticket(
    conversation: list[dict],
    agent_response: str,
    category: str
) -> TicketResolution:
    """Generate a structured ticket from the full conversation."""
    response = await gpt4o_client.beta.chat.completions.parse(
        model="gpt-4o",
        messages=[
            {"role": "system", "content": (
                "Generate a structured support ticket from this conversation. "
                "Be precise about what actions were taken and whether the issue was resolved."
            )},
            {"role": "user", "content": json.dumps({
                "conversation": conversation,
                "agent_response": agent_response,
                "category": category
            })}
        ],
        response_format=TicketResolution,
        temperature=0
    )
    return response.choices[0].message.parsed
```

**The business value:** This structured output feeds directly into the CRM, analytics dashboard, and compliance reports. The LLM output is a reliable system component, not a free-text field that requires a human to interpret.

---

## Layer 6: Guardrails (Input and Output)

From Post 8, we implement defense in depth:

### Input Guardrail Pipeline

```python
class InputGuardrailPipeline:
    async def check(self, user_id: str, message: str) -> GuardrailResult:
        # 1. Rate limit
        if not await rate_limiter.check(user_id):
            return GUARDRAIL_RATE_LIMITED

        # 2. Prompt injection
        injection_score = await injection_detector.score(message)
        if injection_score > 0.85:
            await audit_log.write("prompt_injection_blocked", user_id, message[:200])
            return GUARDRAIL_BLOCKED

        # 3. Topic policy
        topic = await topic_classifier.classify(message)
        if topic not in ALLOWED_TOPICS:
            return GuardrailResult(
                passed=False,
                message=f"I can help with {', '.join(ALLOWED_TOPICS)}. "
                        f"For {topic}, I'll transfer you to the right team.",
                action="redirect"
            )

        return GuardrailResult(passed=True)
```

### Output Guardrail Pipeline

```python
class OutputGuardrailPipeline:
    async def check(self, response: AgentResponse) -> GuardrailResult:
        # 1. PII check on all outputs
        pii_found = await pii_detector.scan(response.text)
        if pii_found:
            response.text = await pii_detector.redact(response.text)
            await audit_log.write("pii_redacted", ...)

        # 2. Tool call validation
        for tc in response.tool_calls:
            if not await tool_validator.is_allowed(tc):
                return GuardrailResult(
                    passed=False,
                    message="I need a human to approve this action.",
                    action="escalate",
                    escalation_reason=f"Blocked tool call: {tc.function.name}"
                )

        # 3. Content safety
        safety = await safety_checker.classify(response.text)
        if safety == "UNSAFE":
            await audit_log.write("unsafe_content_blocked", ...)
            return GuardrailResult(
                passed=False,
                action="escalate_urgent"
            )

        return GuardrailResult(passed=True)
```

### Guardrail Integration

```python
async def process_message(user_id: str, message: str, memory: HybridMemory) -> str:
    # Step 1: Input guardrails
    input_result = await input_guardrails.check(user_id, message)
    if not input_result.passed:
        return input_result.message

    # Step 2: Build memory context
    context = await memory.build_context(message)

    # Step 3: Orchestrator routes to worker
    response, category = await orchestrator.route(message, context)

    # Step 4: Generate structured ticket
    ticket = await generate_ticket(
        conversation=[...],
        agent_response=response,
        category=category
    )

    # Step 5: Output guardrails
    output_result = await output_guardrails.check(
        AgentResponse(text=response, tool_calls=[])
    )
    if not output_result.passed:
        if output_result.action == "escalate":
            return await escalation_manager.escalate(
                user_id, message, context, reason=output_result.escalation_reason
            )

    # Step 6: Store in memory
    await memory.add_turn(message, response)

    return response
```

---

## Layer 7: Human-in-the-Loop Escalation

From Post 9, escalation happens at multiple points:

```python
class EscalationManager:
    ESCALATION_RULES = [
        # (condition, priority)
        EscalationRule(
            name="refund_over_100",
            condition=lambda ctx: (
                ctx.intent == "refund" and ctx.amount_cents > 100_00
            ),
            priority="high",
            reason="Refunds over $100 require manager approval"
        ),
        EscalationRule(
            name="account_deletion",
            condition=lambda ctx: ctx.intent == "delete_account",
            priority="high",
            reason="Account deletion requires identity verification"
        ),
        EscalationRule(
            name="complaint",
            condition=lambda ctx: ctx.intent == "complaint",
            priority="medium",
            reason="Formal complaints enter regulated process"
        ),
        EscalationRule(
            name="low_confidence",
            condition=lambda ctx: ctx.confidence < 0.4 and ctx.risk == "high",
            priority="medium",
            reason="Agent uncertain about high-stakes action"
        ),
        EscalationRule(
            name="user_requests",
            condition=lambda ctx: ctx.user_wants_human,
            priority="low",
            reason="Customer requested human agent"
        ),
    ]

    async def should_escalate(self, context: EscalationContext) -> EscalationDecision:
        for rule in self.ESCALATION_RULES:
            if rule.condition(context):
                return EscalationDecision(
                    escalate=True,
                    priority=rule.priority,
                    reason=rule.reason
                )
        return EscalationDecision(escalate=False)

    async def execute_escalation(
        self,
        conversation: ConversationState,
        priority: str
    ) -> str:
        request = EscalationRequest(
            conversation_id=conversation.id,
            user_id=conversation.user_id,
            priority=priority,
            agent_summary=conversation.get_summary(),
            context_messages=conversation.get_recent_messages(10),
            suggested_action=conversation.suggested_action,
        )

        # Send to human queue
        await self.queue.put(request)
        conversation.status = "escalated"

        try:
            # Wait with timeout based on priority
            timeout = {"critical": 300, "high": 900, "medium": 3600, "low": 28800}
            result = await asyncio.wait_for(
                self._wait_for_human(conversation.id),
                timeout=timeout[priority]
            )
            return result.response
        except asyncio.TimeoutError:
            return await self._handle_timeout(conversation, priority)
```

---

## End-to-End Flow: A Worked Example

Let's trace a real interaction through the entire system.

**User:** *"I was double-charged on my last bill, and my internet has been really slow. Can someone help?"*

### Step 1: Input Guardrails

```
Rate limit:       PASS (3rd request today)
Injection check:  PASS (score: 0.02)
Topic check:      PASS (billing + tech support)
```

### Step 2: Memory Context Building

```
No prior session (new conversation).
Context: [empty summary] + [empty RAG] + [empty buffer]
```

### Step 3: Orchestrator Classification

```
LLM input: "Classify: I was double-charged... internet slow..."
LLM output: "billing"  ← primary topic

Decision: Route to billing worker first, then tech support
(since the user mentioned both issues)
```

### Step 4: Billing Worker (ReAct Loop)

**System prompt:**
> You are a billing support agent. You have access to invoice lookup, refund processing, and payment history tools. Never process refunds over $100 — escalate.

**Turn 1:**
```
Thought: The user says they were double-charged. Let me look up their account.
Action: lookup_invoice(account_id="ACC-7721")
Observation: {"invoices": [{"id": "INV-441", "amount": 120.00, "status": "paid"},
                           {"id": "INV-442", "amount": 120.00, "status": "paid"}]}

Thought: Both invoices are paid, each for $120. Their plan is $120/month.
         Two invoices in one month = double charge. The second one is the duplicate.
Action: process_refund(invoice_id="INV-442", amount_cents=120_00)
!!! Output guardrail intercepts: refund > $100 → escalate
```

### Step 5: Guardrail Interception

```
ToolCallGuardrail: process_refund(amount=12000) blocked!
Reason: Refunds over $100 ($10000 cents) require escalation.
Action: Escalate to human with full context.
```

### Step 6: Escalation

```
Escalation request created:
  Priority: HIGH
  Reason: Refund over $100 threshold
  Summary: Customer was double-charged. Agent identified duplicate
           invoice INV-442. Refund of $120.00 requires manager approval.
           Customer also mentioned slow internet (unresolved).
  Suggested action: Approve refund + route to tech support for internet issue

Human reviews in queue, approves refund, notes:
  "Refund approved. Route to tech support for the internet issue."

Agent resumes with human's decision.
```

### Step 7: Tech Support Worker

```
Thought: The refund was approved. Now the customer also has an internet speed issue.
Action: run_diagnostic(account_id="ACC-7721", type="speed")
Observation: {"download_mbps": 15, "expected": 100, "signal_quality": "poor"}

Thought: The speed is well below the 100 Mbps plan. Poor signal quality.
Action: check_outage(postcode="EC2A 4NE")
Observation: {"outage": false, "last_maintenance": "2025-12-01"}

Thought: No outage. Poor signal quality suggests a hardware or line issue.
Action: schedule_engineer(account_id="ACC-7721", preferred_date="next_available")
Observation: {"appointment_id": "APT-8821", "date": "2026-01-20", "slot": "09:00-12:00"}
```

### Step 8: Structured Ticket Generation

```python
ticket = TicketResolution(
    ticket_id="TKT-2026-01-15-7721",
    category="tech_support",
    issue_summary="Double billing resolved + slow internet diagnosed",
    resolution="Refund approved ($120) for duplicate invoice INV-442. "
               "Engineer visit scheduled for Jan 20 to resolve signal issue.",
    actions_taken=[
        "lookup_invoice",
        "process_refund (escalated, approved)",
        "run_diagnostic",
        "check_outage",
        "schedule_engineer"
    ],
    is_resolved=False,  # pending engineer visit
    needs_follow_up=True,
    follow_up_action="Confirm engineer completed visit on Jan 20",
    satisfied=True,
    escalation_ref="ESC-2026-01-15-001"
)
```

### Step 9: Output Guardrails (Final Check)

```
PII check:        PASS (no raw account numbers or SSNs)
Content safety:   PASS
Tool validation:  N/A (no pending tool calls)

→ Response released to user
```

### Step 10: Memory Update

```python
await memory.add_turn(
    user_msg="I was double-charged... internet slow...",
    agent_msg="I've processed a refund for the duplicate charge "
              "(approved by manager) and scheduled an engineer "
              "visit for Jan 20 to check your internet. Anything else?"
)
# Summarization triggered if turn count % 10 == 0
# RAG embedding stored for future retrieval
```

---

## Architecture Decision Records (ADRs)

Every production system should document its key tradeoffs. Here are the ADRs for this agent:

### ADR-001: Orchestrator-Worker over Monolithic

**Decision:** Use an orchestrator agent that classifies and routes to specialist workers.

**Rationale:** 50,000 tickets/day with 15+ tools across 4 domains. A single agent with all tools would exceed context limits and degrade in accuracy. Narrow worker prompts (3-5 tools each) stay reliable.

**Tradeoff:** One extra LLM call per request (~$0.02). Acceptable for the accuracy gain.

### ADR-002: Hybrid Memory over Single Strategy

**Decision:** Compose buffer + summarization + RAG, not just one.

**Rationale:** Buffer provides immediacy, summarization provides narrative compression, RAG provides long-term recall. Without RAG, the agent forgets specific facts after ~10 turns. Without summarization, context grows unbounded.

**Tradeoff:** RAG adds embedding costs ($0.0001/query) and summarization adds LLM calls ($0.005/query). Total memory cost per long session: ~$0.03.

### ADR-003: Guardrails as Code, Not Prompts

**Decision:** All guardrails are deterministic code, not LLM prompt instructions.

**Rationale:** Compliance requires guaranteed enforcement. A prompt saying "don't share PII" is probabilistic — the LLM may ignore it. Code that regex-scans for PII is deterministic and auditable.

**Tradeoff:** Code-based guardrails miss edge cases (e.g., novel PII formats). We supplement with an LLM-based guardrail as a second pass.

### ADR-004: Structured Output for CRM Integration

**Decision:** Every resolved interaction generates a typed `TicketResolution` model.

**Rationale:** The CRM expects structured data for analytics, compliance, and follow-up. Free-text summaries would require manual categorization downstream. The LLM producing typed output directly eliminates a parsing layer.

**Tradeoff:** The LLM may fail to produce valid structured output (OpenAI's `parse` retries internally, but our retry wrapper adds it for non-OpenAI providers).

---

## Production Considerations

### Latency Budget

| Step | Approx. Time |
|------|-------------|
| Input guardrails | 50ms |
| Memory build | 100ms (RAG embed) |
| Orchestrator classification | 500ms (LLM call) |
| Worker ReAct loop | 2-5s (per cycle) |
| Output guardrails | 50ms |
| Ticket generation | 500ms |
| **Total (typical)** | **3-6 seconds** |

The bottleneck is the worker's ReAct loop. Mitigations:
- Use GPT-4o-mini for classification (500ms → 200ms)
- Cache tool results (same diagnostic run twice in 5 minutes → return cached)
- Show progressive responses to the user ("Looking up your account...", "Running diagnostics...")

### Cost Per Interaction

| Component | Cost |
|-----------|------|
| Orchestrator classification | ~$0.002 |
| Worker ReAct (avg 2 cycles) | ~$0.02 |
| Memory (embedding) | ~$0.0001 |
| Ticket generation | ~$0.005 |
| Guardrails | ~$0.0005 |
| **Total** | **~$0.028 per interaction** |

At 50,000 tickets/day: ~$1,400/day in LLM costs. Compare to ~$3-5 per ticket for human agents.

### Failure Modes and Mitigations

| Failure | Impact | Mitigation |
|---------|--------|------------|
| LLM API outage | All agents down | Fallback to message queue + async processing |
| Tool API failure | Worker can't complete | Return error as observation → model retries or escalates |
| Memory overflow | Context too large | Hard token limit with forced summarization |
| Guardrail false positive | Legitimate action blocked | Log + allow human override |
| Orchestrator misclassifies | Wrong worker gets the request | Worker detects mismatch and returns to orchestrator |

---

## The Interview Takeaway

This system demonstrates every pattern from the series working together. When asked "How would you design a production agent for a large enterprise?" — this is your reference architecture:

> *"I'd build an orchestrator-worker topology with a ReAct loop at every node. Input guardrails filter messages before they reach the agent. A hybrid memory system combines a buffer for recency, summarization for narrative compression, and RAG for long-term recall. The orchestrator classifies and routes to narrow specialist workers, each with 3-5 domain-specific tools. Output guardrails validate every response and tool call. Escalation is triggered by policy rules and confidence thresholds, not just user requests. Every interaction generates a structured ticket via OpenAI's structured output, feeding directly into the CRM. The system costs about $0.03 per interaction, runs in 3-6 seconds, and handles 50,000 tickets daily with full compliance auditing."*

Draw this architecture on the whiteboard. Walk through the example flow. Explain why you chose orchestrator-worker over monolithic or mesh topologies. Show you've thought about cost, latency, compliance, and failure modes.

That's the answer of a Lead AI Engineer.

---

*This concludes Series 1: Agent Architecture & Design Patterns. Next series: MCP — Model Context Protocol (Consumer to Builder).*

# Human-in-the-Loop: When and How to Escalate to a Person

**Series:** Agent Architecture & Design Patterns  
**Reading time:** ~5 min  
**Target:** Lead AI Engineer — FTSE 100 Hyper-automation

---

A fully autonomous agent is the goal. A fully autonomous agent in a regulated industry is the exception. The reality of FTSE 100 production systems is **human-in-the-loop (HITL)** — the agent does everything it can, but escalates to a human when it hits its limits.

The design question isn't *whether* to include HITL. It's *when*, *how*, and *how quickly* to escalate.

## The Escalation Decision Matrix

Not every uncertainty requires a human. Build a structured decision framework:

```
                    Can the agent determine the answer?
                    ┌──────────┐
                    │   YES    │     NO
                    └────┬─────┘
                         │
                         ▼
           Is the action low-risk?
           ┌──────────┐           ┌──────────┐
           │   YES    │           │    NO    │
           └────┬─────┘           └────┬─────┘
                │                      │
                ▼                      ▼
         Execute autonomously    Escalate to human

          Can the agent determine the answer? → NO
                         │
                         ▼
           Is the action time-sensitive?
           ┌──────────┐           ┌──────────┐
           │   YES    │           │    NO    │
           └────┬─────┘           └────┬─────┘
                │                      │
                ▼                      ▼
         Escalate (urgent)      Collect info, then escalate
```

### Concrete Escalation Triggers

| Trigger | Example | Risk Level | Action |
|---------|---------|------------|--------|
| Low confidence | Model's confidence score < 0.6 | Medium | Log + escalate for review |
| High-value action | Refund > $100, account deletion | High | Require human approval |
| Policy violation | Guardrail fired | High | Escalate with context |
| Ambiguous input | Model can't classify request | Low | Ask clarifying question first, then escalate |
| Repeated failure | 3 failed tool calls in a row | Medium | Escalate with failure trace |
| User demands human | "Talk to a person" | Low | Immediate escalation |
| Out of scope | Topic guardrail rejected | Low | Escalate to appropriate team |

## Implementation: Escalation Protocol

### 1. The Escalation Object

```python
from pydantic import BaseModel
from enum import Enum
from datetime import datetime

class EscalationPriority(Enum):
    LOW = "low"           # Next business day
    MEDIUM = "medium"     # Within 1 hour
    HIGH = "high"         # Within 15 minutes
    CRITICAL = "critical" # Immediate

class EscalationRequest(BaseModel):
    conversation_id: str
    user_id: str
    priority: EscalationPriority
    reason: str
    agent_summary: str           # What the agent did and found
    unresolved_aspects: list[str]
    context_messages: list[dict] # Last N turns
    suggested_action: str | None # Agent's recommendation
    assigned_to: str | None      # Team or person
    status: str = "pending"
    created_at: datetime = Field(default_factory=datetime.utcnow)
    timeout_at: datetime | None  # SLA deadline
```

### 2. The Escalation Flow

```
Agent identifies need for escalation
                │
                ▼
        Create EscalationRequest
        Assign priority + SLA
                │
                ▼
        Notify human (queue / push / page)
                │
                ▼
    ┌─── Wait for response ───┐
    │                         │
    │                         │
    ▼                         ▼
Human responds           SLA expires
    │                         │
    ▼                         ▼
Agent resumes            Fallback handler
with human decision      (retry, alternative
                          human, graceful
                          degradation)
```

```python
class EscalationManager:
    def __init__(self, escalation_queue: Queue, sla_config: dict):
        self.queue = escalation_queue
        self.sla = sla_config  # {"high": 900, "medium": 3600, "low": 86400}
        self.pending: dict[str, EscalationRequest] = {}

    async def escalate(self, request: EscalationRequest) -> EscalationResult:
        self.pending[request.conversation_id] = request

        # Set SLA timeout
        timeout_seconds = self.sla.get(request.priority.value, 3600)
        request.timeout_at = datetime.utcnow() + timedelta(seconds=timeout_seconds)

        # Notify human and wait
        await self.queue.put(request)
        result = await self._wait_for_resolution(
            request,
            timeout=timeout_seconds
        )

        return result

    async def _wait_for_resolution(
        self,
        request: EscalationRequest,
        timeout: int
    ) -> EscalationResult:
        """Wait for human response or timeout."""
        try:
            # Poll for resolution
            for _ in range(timeout * 10):  # check every 100ms
                result = self.queue.check_resolution(request.conversation_id)
                if result:
                    return result
                await asyncio.sleep(0.1)
        except asyncio.TimeoutError:
            pass

        # SLA expired — run fallback
        return await self._handle_sla_expiry(request)

    async def _handle_sla_expiry(
        self,
        request: EscalationRequest
    ) -> EscalationResult:
        """What happens when no human responds in time."""
        if request.priority in (EscalationPriority.CRITICAL, EscalationPriority.HIGH):
            # Try next available human (escalate the escalation)
            next_human = self.queue.get_next_available()
            if next_human:
                return await self._redirect_to_human(request, next_human)
            # No human available — safe fallback
            return EscalationResult(
                decision="fallback",
                message="We're experiencing high volume. Your request has been "
                        "logged and will be handled within 24 hours.",
                action="log_and_respond"
            )

        # Low/medium priority — log and respond
        return EscalationResult(
            decision="logged",
            message="Your request has been forwarded to our team.",
            action="log_ticket"
        )
```

### 3. The Human Review Interface

The human doesn't need to see the full agent trace — they need a decision dashboard:

```python
class HumanReviewRequest(BaseModel):
    """What the human sees and acts on."""
    summary: str                    # "Customer wants a refund of $250"
    agent_recommendation: str       # "Approve based on policy XYZ"
    options: list[HumanAction]      # [Approve, Reject, Request Info, Override]
    supporting_data: dict           # Account info, policy docs, conversation history
    decision_deadline: datetime     # SLA-driven deadline

class HumanAction(BaseModel):
    action: str                     # approve, reject, request_info, escalate
    notes: str                      # Human's reasoning (for audit trail)
    modified_response: str | None   # If human rewrites the agent's response
```

### 4. Agent-Human Collaboration

In some systems, the agent doesn't just wait — it assists the human:

```python
async def collaborative_resolution(escalation: EscalationRequest, human_input: str):
    """Agent helps the human process the escalation."""
    # Human gets the agent's recommendation
    # Human provides input (approve, reject, or ask for more analysis)
    if human_input.action == "request_info":
        # Agent fetches additional data
        extra_data = await agent.run(
            f"Based on the escalation about {escalation.conversation_id}, "
            f"the reviewer needs: {human_input.notes}. "
            f"Fetch relevant data from available tools."
        )
        # Re-present to human with enriched context
        return await present_for_review(escalation, extra_data)

    if human_input.action == "approve":
        # Execute the agent's suggested action
        return await execute_agent_action(escalation)

    if human_input.action == "reject":
        # Provide the human's alternative response
        return await send_user_response(human_input.modified_response)
```

## Common HITL Anti-Patterns

### Anti-Pattern 1: Escalating Everything

"If uncertain, ask a human" sounds safe, but creates:
- Human burnout from reviewing trivial decisions
- Queue overflow on high-priority items
- Users frustrated by delays in simple cases

**Fix:** Use confidence thresholds. The agent should only escalate when its confidence is low *and* the action is high-stakes.

### Anti-Pattern 2: No Timeout

Wait indefinitely for human review. This means:
- Users wait hours (or days) with no response
- Agent state expires (token limits, memory)
- SLAs are violated silently

**Fix:** Every escalation has a timeout. The agent decides what to do if no human responds.

### Anti-Pattern 3: Escalating Without Context

The human sees "User wants a refund" with no background. They must reconstruct the conversation from scratch.

**Fix:** Always include: agent's summary, last N messages, agent's recommendation, and relevant policy docs.

### Anti-Pattern 4: No Resume After Escalation

The human approves an action, but the agent has no mechanism to continue the conversation. The user gets a one-time answer and then silence.

**Fix:** After the human responds, the agent loop resumes with the human's decision as input.

## FTSE 100 Compliance Requirements

In a regulated enterprise, HITL isn't just UX — it's compliance:

- **Audit trail** — Every escalation must be logged with: who decided, what they decided, when, and why
- **SLA enforcement** — Escalations have regulatory deadlines (e.g., complaints must be acknowledged within 48 hours)
- **Override tracking** — If a human overrides an agent's recommendation, the override is logged for compliance review
- **Sampling** — A percentage of autonomously-handled cases are randomly selected for human audit

```python
async def log_for_compliance(escalation: EscalationRequest, decision: HumanAction):
    await audit_store.write({
        "event_type": "human_intervention",
        "conversation_id": escalation.conversation_id,
        "user_id": escalation.user_id,
        "agent_summary": escalation.agent_summary,
        "human_decision": decision.action,
        "human_notes": decision.notes,
        "decision_timestamp": datetime.utcnow().isoformat(),
        "response_time_seconds": (datetime.utcnow() - escalation.created_at).total_seconds(),
        "compliance_category": classify_for_compliance(escalation),
    })
```

## The Interview Takeaway

HITL is where abstract agent design meets regulatory reality:

> *"Human-in-the-loop is a first-class architectural concern, not an afterthought. I design escalation decision matrices that consider both confidence and risk — not every uncertainty needs a human. Escalations carry full context, a time-based SLA, and a fallback if the SLA expires. The human gets a summary and recommendation, not a raw conversation dump. Every escalation and decision is logged for compliance audit. The agent loop pauses during escalation and resumes cleanly when the human responds. This pattern makes the agent safe enough for regulated deployment while keeping the human from becoming a bottleneck."*

---

**Next in series:** *Designing a Production Customer Support Agent: From ReAct Loops to Guardrails* (Showcase)

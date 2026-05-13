# Handoffs in OpenAI Agents SDK: Agent-to-Agent Delegation

Handoffs are the OpenAI Agents SDK's mechanism for agent-to-agent delegation. One agent decides it cannot (or should not) handle a request and transfers control to another agent. Unlike LangGraph's supervisor pattern — which routes tasks through a central orchestrator — SDK handoffs are lightweight, agent-initiated, and require no external router.

## How Handoffs Work

Handoffs are defined at agent creation time through the `handoffs` parameter:

```python
from agents import Agent, Runner

triage_agent = Agent(
    name="TriageAgent",
    instructions="Route users to the right agent. "
                 "If they need billing help, handoff to BillingAgent. "
                 "If they need tech support, handoff to SupportAgent.",
    handoffs=["BillingAgent", "SupportAgent"],
)

billing_agent = Agent(
    name="BillingAgent",
    instructions="Handle billing inquiries. Check invoices, process refunds.",
)

support_agent = Agent(
    name="SupportAgent",
    instructions="Handle technical support issues. Diagnose and escalate.",
)
```

When the triage agent's LLM response includes tool calls to `transfer_to_BillingAgent` or `transfer_to_SupportAgent`, the SDK intercepts those calls, switches the active agent, and continues the loop.

## The Handoff Protocol

Under the hood, each handoff target generates a synthetic tool definition:

```
transfer_to_BillingAgent(input: Empty)
transfer_to_SupportAgent(input: Empty)
```

The model calls one of these like any other tool. The SDK's runner intercepts the response, replaces the active agent with the target, and preserves the conversation history so the receiving agent has full context.

Key detail: **Handoffs do not reset the conversation.** The receiving agent sees everything the previous agent saw plus the handoff marker. This is different from LangGraph's supervisor pattern where the supervisor decides routing and the worker starts with a clean task description.

## Handoff vs LangGraph Supervisor

| Aspect | OpenAI SDK Handoff | LangGraph Supervisor |
|---|---|---|
| Who decides routing | The LLM (agent self-selects) | The supervisor node (code decides) |
| Routing mechanism | Synthetic tool call | Conditional edge function |
| Context preservation | Full message history preserved | Supervisor controls what context passes |
| Error handling | Agent must be re-instructed if wrong route | Conditional fallback edges |
| Code complexity | Zero routing code | Explicit `add_condition` function |
| Observable | Hidden in LLM response | Visible in graph state |

## The Hidden Risk: LLM-Controlled Routing

The SDK puts routing decisions in the LLM's hands. This is powerful — the model can use nuanced understanding to route correctly — but it is also fragile:

```python
# Problem: LLM routes billing to support
triage_agent = Agent(
    name="TriageAgent",
    instructions="Handle general inquiries or route to the correct department.",
    handoffs=[billing_agent, support_agent],
    # No explicit routing logic — the LLM decides
)
```

If the model hallucinates a department name or misinterprets a query, the handoff goes to the wrong agent. The SDK provides no guardrail for handoff correctness out of the box.

LangGraph's `add_condition` is a Python function. You write:

```python
def router(state) -> str:
    if "billing" in state["query"].lower():
        return "billing_agent"
    return "support_agent"
```

This is deterministic and testable. The tradeoff: you must maintain the routing logic yourself.

## Handoffs with Context Passing

The SDK supports passing structured data during handoffs:

```python
from agents import Agent, Runner, handoff

def create_billing_handoff():
    return handoff(
        agent=billing_agent,
        input_type=BillingContext,  # Pydantic model
        on_handoff=lambda ctx: print(f"Handoff with context: {ctx}"),
    )

triage_agent = Agent(
    name="TriageAgent",
    instructions="Route to billing with collected information.",
    handoffs=[create_billing_handoff()],
)
```

This is the SDK equivalent of LangGraph's state passing across supervisor edges — but structured as a typed handoff input rather than shared state keys.

## Production Patterns

**Pattern 1: Triage → Specialist → Done**

```
User Query → TriageAgent → (handoff) → BillingAgent → (response) → Done
```

Use when routing decisions are simple and specialist agents are independent.

**Pattern 2: Triage → Specialist → Escalate**

```
User Query → TriageAgent → SupportAgent → (handoff) → SeniorSupportAgent
```

Chain handoffs for escalating complexity. Each agent delegates upward.

**Pattern 3: Handoff with Validation Guardrail**

Combine handoffs with output guardrails to catch misrouting:

```python
from agents import GuardrailFunctionOutput, Runner

async def validate_handoff(agent, output):
    # Check if the output suggests correct routing
    if "billing" in str(output) and agent.name == "SupportAgent":
        return GuardrailFunctionOutput(
            output_info="Mismatch detected",
            tripwire_triggered=True,
        )
    return GuardrailFunctionOutput(tripwire_triggered=False)
```

## When Handoffs Beat the Supervisor Pattern

- **Prototyping speed**: Zero routing code. Define agents, list handoffs, done.
- **Evolving requirements**: Agents decide routing dynamically. No need to update a central router when adding new specialists.
- **Narrow, well-defined boundaries**: When each agent's domain is clearly separable (billing vs support vs sales), the LLM routes accurately.

## When the Supervisor Pattern Wins

- **Regulated domains**: FTSE 100 compliance requires auditable, deterministic routing. A Python `if/elif` in a conditional edge is auditable. An LLM decision is not.
- **Complex routing rules**: "Route to A if premium customer and amount > 1000, else B." The LLM may get this wrong. A function will not.
- **Testing and simulation**: LangGraph's conditional edge can be unit-tested with known inputs. SDK handoffs require integration tests with the actual model.

## Interview Takeaway

The interviewer asks: "How do you delegate work between agents in the OpenAI SDK?" Your answer: "Handoffs — each agent declares its handoff targets, and the LLM decides when to transfer. It's agent-initiated delegation." Then contrast: "LangGraph uses a supervisor node with explicit conditional edges. Handoffs are faster to build; supervisor routing is more auditable."

Knowing when to use each — and being able to state the tradeoff in one sentence — is the exact reasoning a Lead AI Engineer is expected to demonstrate.

The kick-off prompt for this post: *"Unique to the SDK. Lighter than LangGraph supervisor pattern. When to use each."*

# Guardrails in OpenAI Agents SDK: Input and Output Safety

The OpenAI Agents SDK provides a built-in guardrail system with two hooks: `InputGuardrail` runs before the agent processes a message, and `OutputGuardrail` runs after the agent produces a response. Both can trip a "tripwire" that stops execution, making guardrails a first-class primitive rather than an afterthought.

## The Guardrail Primitive

Every guardrail wraps a check function that returns a `GuardrailFunctionOutput`:

```python
from agents import (
    Agent, Runner, InputGuardrail, GuardrailFunctionOutput,
    RunContextWrapper, input_guardrail,
)

@input_guardrail
async def pii_guardrail(
    ctx: RunContextWrapper, agent: Agent, input: str
) -> GuardrailFunctionOutput:
    """Reject input containing PII."""
    import re
    email_pattern = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'
    if re.search(email_pattern, input):
        return GuardrailFunctionOutput(
            output_info="Input contains email address",
            tripwire_triggered=True,
        )
    return GuardrailFunctionOutput(tripwire_triggered=False)


agent = Agent(
    name="SafeAgent",
    instructions="Respond to user inquiries.",
    input_guardrails=[pii_guardrail],
)

result = await Runner.run(agent, "My email is john@example.com")
# Tripwire triggered → execution stops, no LLM call made
```

When `tripwire_triggered=True`, the SDK raises an exception. The LLM never processes the input. No tokens wasted.

## Output Guardrails: Catching Hallucinations Before They Reach the User

Output guardrails follow the same pattern but run on the agent's final output:

```python
from agents import output_guardrail

@output_guardrail
async def fact_check_guardrail(
    ctx: RunContextWrapper, agent: Agent, output: str
) -> GuardrailFunctionOutput:
    """Reject output containing unverified claims."""
    if "according to" not in output.lower() and "citation" not in output.lower():
        return GuardrailFunctionOutput(
            output_info="Output lacks citation",
            tripwire_triggered=True,
        )
    return GuardrailFunctionOutput(tripwire_triggered=False)


agent = Agent(
    name="ResearchAgent",
    instructions="Answer factually with citations.",
    output_guardrails=[fact_check_guardrail],
)
```

An output guardrail fires *after* the LLM generates a response but *before* the response is returned to the caller. This is critical for compliance: you can detect policy violations, hallucinated data, or format errors without sending bad output downstream.

## The Full Flow

```
User Input → InputGuardrails → [LLM Call] → OutputGuardrails → Response
                 |                    |            |
            Tripwire?            Tool Calls?  Tripwire?
                 |                    |            |
              Raise               Execute      Raise
```

Input guardrails short-circuit before the LLM. Output guardrails short-circuit after the LLM but before the consumer sees the result. This two-layer design means you protect both ends of the pipeline.

## Guardrails vs LangGraph's Approach

LangGraph has no built-in guardrail primitive. You implement the same behavior with:

1. **Custom nodes** — Add a "validate_input" node before the LLM node, and a "validate_output" node after it.
2. **Conditional edges** — Route to an error handler if validation fails.
3. **State-based checks** — Inspect state keys for policy violations.

```python
# LangGraph equivalent — manual guardrail
def validate_input_node(state: AgentState) -> AgentState:
    if re.search(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', state["input"]):
        state["error"] = "PII detected"
    return state

graph.add_node("validate_input", validate_input_node)
graph.add_conditional_edges(
    "validate_input",
    lambda s: "error_handler" if s.get("error") else "llm_node",
)
```

| Concern | OpenAI SDK Guardrail | LangGraph Equivalent |
|---|---|---|
| Input check | `InputGuardrail` (decorator) | Custom node + conditional edge |
| Output check | `OutputGuardrail` (decorator) | Custom node + conditional edge |
| Short-circuit | Automatic (tripwire) | Manual (route to END or error node) |
| Error handling | `tripwire_triggered` exception | Custom error state + handler node |
| Composability | List of guardrails per agent | Function composition in node |
| Audit log | Must implement separately | State machine logs every step |

## Production Patterns for FTSE 100 Compliance

**Pattern 1: PII + Toxicity + Topic Drift (Input Stack)**

```python
agent = Agent(
    name="CompliantAgent",
    instructions="...",
    input_guardrails=[
        pii_guardrail,
        toxicity_guardrail,
        topic_drift_guardrail,  # Reject off-topic queries
    ],
)
```

Guardrails run in order. If any trips, execution stops. No LLM call is made for rejected inputs — important for cost control at FTSE 100 scale.

**Pattern 2: Structured Output + Format Validation (Output Stack)**

```python
@output_guardrail
async def schema_guardrail(
    ctx, agent, output
) -> GuardrailFunctionOutput:
    """Verify output conforms to expected schema."""
    try:
        parsed = json.loads(output)
        assert "ticket_id" in parsed
        assert "category" in parsed
        return GuardrailFunctionOutput(tripwire_triggered=False)
    except (json.JSONDecodeError, AssertionError):
        return GuardrailFunctionOutput(
            output_info="Output does not conform to ticket schema",
            tripwire_triggered=True,
        )
```

**Pattern 3: Rate-Limit Guardrail (Custom Context)**

Guardrails can access `RunContextWrapper` for external state:

```python
@input_guardrail
async def rate_limit_guardrail(ctx, agent, input):
    user_id = ctx.context.get("user_id")
    if await rate_limiter.is_rate_limited(user_id):
        return GuardrailFunctionOutput(
            output_info="Rate limit exceeded",
            tripwire_triggered=True,
        )
    return GuardrailFunctionOutput(tripwire_triggered=False)
```

## The Limitation: No Streaming Guardrails

One important gap: output guardrails run on the *final response string*, not on individual tokens. If you stream the agent's response token-by-token, a policy-violating token can reach the user before the guardrail runs. For streaming use cases, LangGraph's node-based approach lets you inspect partial state mid-stream.

## Interview Takeaway

When an interviewer asks "How do you prevent an agent from producing harmful output?", walk through the two-layer guardrail architecture: input guardrails block bad requests before the LLM, output guardrails catch bad responses after the LLM. Then contrast with LangGraph — "SDK guardrails are declarative and zero-boilerplate; LangGraph requires a custom validation node with a conditional edge. The SDK approach is faster to implement; the LangGraph approach gives you more control over the failure flow and is easier to audit."

The kick-off prompt for this post: *"Built-in guardrail system. Compare with LangGraph's custom guardrail approach."*

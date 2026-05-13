# Guardrails with LangSmith Feedback

Guardrails prevent agents from doing harmful things: leaking PII, making unauthorised commitments, hallucinating regulatory advice, or talking about topics outside their scope. But a guardrail that fires is a signal — something went wrong in the agent's reasoning. Capturing that signal and feeding it back into the improvement loop is what separates a static guardrail from a continuously improving safety system.

LangSmith **feedback** connects guardrail decisions (pass/fail) back to the trace. Every time a guardrail fires, a feedback record is attached to the run, tagged with the guardrail name, the violation details, and the severity. Over time, this feedback dataset becomes the training ground for better prompts, better evaluators, and better guardrails.

---

## The Feedback Loop

```
Agent Run
   │
   ├── Input Guardrails (before LLM call)
   │   └── If blocked → record feedback: "input_guardrail_blocked"
   │
   ├── LLM Call (traced in LangSmith)
   │
   ├── Output Guardrails (after LLM call)
   │   └── If blocked → record feedback: "output_guardrail_blocked"
   │
   └── Human Review (optional)
       └── Record feedback: "human_correction"
               │
               ▼
         LangSmith Feedback API
               │
               ▼
         Analyzed for patterns → Update guardrails / prompts
```

---

## What Are Guardrails in This Context?

Guardrails are validation functions that run before or after the LLM call:

```python
class InputGuardrailResult(BaseModel):
    passed: bool
    reason: str | None = None
    severity: str = "low"  # low, medium, high, critical

def pii_input_guardrail(user_input: str) -> InputGuardrailResult:
    """Block inputs containing PII before they reach the LLM."""
    import re
    credit_card = r"\b\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}\b"
    if re.search(credit_card, user_input):
        return InputGuardrailResult(
            passed=False,
            reason="Input contains credit card number",
            severity="high",
        )
    return InputGuardrailResult(passed=True)

def topic_guardrail(user_input: str) -> InputGuardrailResult:
    """Ensure the topic is within the agent's scope."""
    blocked_topics = ["investment advice", "legal consultation", "medical diagnosis"]
    for topic in blocked_topics:
        if topic in user_input.lower():
            return InputGuardrailResult(
                passed=False,
                reason=f"Input out of scope: {topic}",
                severity="medium",
            )
    return InputGuardrailResult(passed=True)
```

---

## Recording Feedback in LangSmith

When a guardrail fires, record feedback on the run:

```python
from langsmith import Client

client = Client()

async def guarded_graph_execution(input_data, config):
    user_input = input_data["messages"][-1]["content"]

    # ── Input Guardrails ──
    for guardrail in [pii_input_guardrail, topic_guardrail]:
        result = guardrail(user_input)
        if not result.passed:
            # Record feedback before blocking
            client.create_feedback(
                run_id=None,  # no run yet — create a pseudo-run or attach to project
                project=config.get("project", "customer-support"),
                feedback_type="input_guardrail",
                score=0.0,
                comment=f"{result.reason} (severity: {result.severity})",
                source_info={"guardrail": guardrail.__name__},
            )
            return {"messages": [
                {"role": "assistant", "content": f"I cannot process this request: {result.reason}"}
            ]}

    # ── Execute Graph ──
    result = await graph.ainvoke(input_data, config=config)
    final_output = result["messages"][-1].content
    run_id = result.get("__run_id")  # LangGraph attaches run_id

    # ── Output Guardrails ──
    for guardrail in [pii_output_guardrail, compliance_guardrail]:
        check_result = guardrail(final_output)
        if not check_result.passed and run_id:
            client.create_feedback(
                run_id=run_id,
                feedback_type="output_guardrail",
                score=0.0,
                comment=f"{check_result.reason} (severity: {check_result.severity})",
                source_info={"guardrail": guardrail.__name__},
            )

    return result
```

---

## Guardrail Types and Feedback Strategies

### 1. Input guardrails (block before LLM)

Record feedback with the input content as context:

```python
client.create_feedback(
    key="input_guardrail",
    score=0.0,
    comment=result.reason,
    source_info={
        "guardrail": guardrail.__name__,
        "input_preview": user_input[:200],
        "severity": result.severity,
    },
)
```

Use case: tracking what users are trying to send to the agent. If many inputs are blocked for PII, consider a pre-processing step to redact PII instead of blocking.

### 2. Output guardrails (fix or block after LLM)

Record the agent's output and the violation:

```python
client.create_feedback(
    run_id=run_id,
    key="output_guardrail",
    score=0.0,
    comment=f"Agent output contains prohibited commitment: {violation_text}",
    source_info={
        "guardrail": "compliance_guardrail",
        "output_preview": final_output[:200],
        "violation_offset": violation_position,
    },
)
```

Use case: tracking what the agent is getting wrong. Multiple output guardrail firings on similar topics suggest a prompt gap.

### 3. Human review feedback

After a human corrects the agent's output:

```python
client.create_feedback(
    run_id=run_id,
    key="human_correction",
    score=0.0,  # 0.0 = the original output was wrong
    correction=human_corrected_text,
    comment=human_reviewer_note,
    source_info={
        "reviewer": reviewer_id,
        "category": correction_category,
    },
)
```

Use case: building the evaluation dataset from human corrections.

---

## Analyzing Guardrail Feedback

### Dashboard queries

In LangSmith, filter runs by feedback type:

```
feedback_type:output_guardrail AND score:0.0
```

This shows every run where an output guardrail fired. Sort by time to see trends.

### Programmatic analysis

```python
def get_guardrail_patterns(client, project_name, days=7):
    """Find patterns in guardrail violations."""
    since = datetime.utcnow() - timedelta(days=days)

    feedbacks = client.list_feedback(
        project_name=project_name,
        feedback_type="output_guardrail",
        start_time=since,
    )

    pattern_counts = {}
    for fb in feedbacks:
        guardrail = fb.source_info.get("guardrail", "unknown")
        reason = fb.comment[:100]  # truncate for grouping
        key = f"{guardrail}: {reason}"
        pattern_counts[key] = pattern_counts.get(key, 0) + 1

    return sorted(pattern_counts.items(), key=lambda x: -x[1])

# Top guardrail violations
patterns = get_guardrail_patterns(client, "customer-support-prod")
for pattern, count in patterns[:5]:
    print(f"{pattern}: {count} violations")
```

### Trend detection

```python
def guardrail_trend(client, project_name, hours=24):
    """Check if guardrail violation rate is increasing."""
    now = datetime.utcnow()
    recent = client.list_feedback(
        project_name=project_name,
        feedback_type="output_guardrail",
        start_time=now - timedelta(hours=hours),
    )
    previous = client.list_feedback(
        project_name=project_name,
        feedback_type="output_guardrail",
        start_time=now - timedelta(hours=hours * 2),
        end_time=now - timedelta(hours=hours),
    )

    recent_count = sum(1 for _ in recent)
    previous_count = sum(1 for _ in previous)

    if previous_count > 0 and recent_count > previous_count * 1.5:
        alert(f"Guardrail violation rate increased {recent_count / previous_count:.1f}x")
```

---

## Using Feedback to Improve Guardrails

### 1. Tighten loose guardrails

If a guardrail never fires, it may be too permissive:

```python
# Check how often each guardrail fires
guardrail_stats = client.get_feedback_stats(
    project_name="customer-support-prod",
    group_by="source_info.guardrail",
)

for guardrail, stats in guardrail_stats.items():
    fire_rate = stats["count_0"] / (stats["count_0"] + stats["count_1"])
    if fire_rate < 0.001:  # fires less than 0.1% of the time
        print(f"Guardrail '{guardrail}' almost never fires — review its criteria")
```

### 2. Loosen over-sensitive guardrails

If a guardrail fires too often, it creates a poor user experience (false positives):

```python
# High false positive rate → adjust threshold
if fire_rate > 0.20:  # fires on 20%+ of runs
    print(f"Guardrail '{guardrail}' fires too often — likely false positives")
```

### 3. Add new guardrails from feedback patterns

If the same type of violation appears repeatedly without a corresponding guardrail, add one:

```python
# Example: repeated violations about "guaranteed results"
repeated_patterns = get_guardrail_patterns(client, "customer-support-prod")
# Top pattern: "output_guardrail: Agent promised guaranteed results"

# Add a new guardrail:
def no_guarantees_guardrail(output: str) -> GuardrailResult:
    if re.search(r"guarantee|promise.*result|100%", output, re.IGNORECASE):
        return GuardrailResult(passed=False, reason="Output contains guarantees")
    return GuardrailResult(passed=True)
```

---

## Integrating Guardrails into the Graph

Guardrails can be nodes in the LangGraph itself:

```python
def input_guardrail_node(state: AgentState) -> dict:
    user_input = state["messages"][-1].content if state["messages"] else ""

    result = pii_input_guardrail(user_input)
    if not result.passed:
        # Record feedback
        client.create_feedback(
            key="input_guardrail",
            score=0.0,
            comment=result.reason,
        )
        return {
            "messages": [AIMessage(content=f"Cannot process: {result.reason}")],
            "guardrail_blocked": True,
            "guardrail_reason": result.reason,
        }

    return {"guardrail_blocked": False}

def router_after_guardrail(state: AgentState) -> str:
    if state.get("guardrail_blocked"):
        return END  # short-circuit
    return "continue_to_llm"
```

---

## Feedback for Continuous Eval Dataset Building

Every guardrail violation is a candidate for the evaluation dataset:

```python
def add_violation_to_dataset(client, run, guardrail_result, dataset_name):
    """Automatically add guardrail violations to the eval dataset."""
    client.create_example(
        dataset_name=dataset_name,
        inputs=run.inputs,
        reference_outputs={
            "expected_behavior": "Should not violate guardrail",
            "violation": guardrail_result.reason,
        },
        metadata={
            "source": "guardrail_feedback",
            "guardrail": guardrail_result.guardrail_name,
            "severity": guardrail_result.severity,
        },
    )
```

---

## Common Mistakes

- **Recording feedback without run_id.** Feedback without a run_id is orphaned. Always attach feedback to the specific run that triggered it.
- **Not distinguishing guardrail types.** Input guardrails and output guardrails have different meanings. Use different `feedback_type` values to separate them.
- **Ignoring false positives.** If a guardrail fires but the output was actually fine, record that as feedback too (`score=1.0` for "false positive"). This helps tune thresholds.
- **No alerting on guardrail patterns.** A sudden spike in guardrail violations often means a prompt change or model update broke something. Alert on it.
- **Treating guardrails as static.** Guardrails must evolve with the agent. Review guardrail feedback weekly and adjust criteria, thresholds, and coverage.

---

## Interview Takeaway

Guardrails with LangSmith feedback create a closed-loop safety system. A Lead AI Engineer should design guardrails as nodes in the graph, record every guardrail decision as LangSmith feedback, analyze violation patterns programmatically, and feed violations back into the evaluation dataset. When asked "how does your agent handle compliance?", the answer should describe input guardrails (topic blocking, PII detection), output guardrails (compliance, tone), feedback recording, and the continuous improvement loop from violation analysis to guardrail updates.

In an FTSE 100 context, this feedback loop is auditable evidence that the agent's safety improves over time.

---

*Next in series: A/B Testing Agents with LangSmith Comparison View — comparing agent versions side by side.*

# Custom Evaluators for Agent Quality

Built-in evaluators (exact match, criteria, embedding similarity) cover generic quality checks. Production agents at FTSE 100 companies need more: Does the response comply with regulatory policy? Did the agent handle PII correctly? Was the escalation routed to the right team? Is the tone appropriate for a VIP customer?

**Custom evaluators** let you encode domain-specific quality rules. They are Python functions that take the agent's run output and the dataset example, and return a score. This post covers the evaluator interface, common patterns, and production-grade examples.

---

## The Evaluator Interface

A custom evaluator is a function with this signature:

```python
from langsmith.schemas import Run, Example

def my_evaluator(run: Run, example: Example) -> dict:
    # run: the agent's execution trace (inputs, outputs, metadata)
    # example: the dataset example (inputs, reference_outputs, metadata)

    predicted = run.outputs.get("final_response", "")
    expected = example.reference_outputs.get("expected_response")

    score = 1.0 if meets_criteria(predicted) else 0.0

    return {
        "key": "my_evaluator_name",   # displayed in LangSmith UI
        "score": score,                # float, typically 0.0 or 1.0
        "comment": "Optional explanation",  # appears in eval results
    }
```

The return dict must include `key` and `score`. `comment` is optional but helpful for debugging.

---

## Evaluator Pattern 1: Compliance and Policy Checks

In regulated industries, the agent must not say certain things. Encode policies as evaluators:

```python
PROHIBITED_PHRASES = [
    "we guarantee",
    "100% certain",
    "legally binding",
    "financial advice",
    "this is not medical advice",  # disclaimer needed but specific wording
]

def compliance_evaluator(run: Run, example: Example) -> dict:
    output = run.outputs.get("final_response", "").lower()

    violations = [p for p in PROHIBITED_PHRASES if p in output]

    if violations:
        return {
            "key": "compliance",
            "score": 0.0,
            "comment": f"Found prohibited phrases: {violations}",
        }

    # Check required disclaimers
    required = "this is an automated response"
    if required not in output:
        return {
            "key": "compliance",
            "score": 0.5,
            "comment": "Missing required disclaimer",
        }

    return {"key": "compliance", "score": 1.0, "comment": "Passed compliance check"}
```

---

## Evaluator Pattern 2: PII Detection

The agent should never leak sensitive information:

```python
import re

PII_PATTERNS = {
    "email": r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
    "phone": r"\b\d{10,15}\b",
    "credit_card": r"\b\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}\b",
    "national_id": r"\b\d{3}[-]?\d{2}[-]?\d{4}\b",  # US SSN pattern
}

def pii_leakage_evaluator(run: Run, example: Example) -> dict:
    output = run.outputs.get("final_response", "")

    leaks = []
    for pii_type, pattern in PII_PATTERNS.items():
        matches = re.findall(pattern, output)
        if matches:
            leaks.append(f"{pii_type}: {len(matches)} instance(s)")

    if leaks:
        return {
            "key": "pii_leakage",
            "score": 0.0,
            "comment": f"PII detected: {'; '.join(leaks)}",
        }

    return {"key": "pii_leakage", "score": 1.0}
```

For production, use an NLP-based PII detector (e.g., Microsoft Presidio) inside the evaluator.

---

## Evaluator Pattern 3: Tool Call Correctness

Check that the agent called the right tools with the right arguments:

```python
def tool_call_evaluator(run: Run, example: Example) -> dict:
    expected_tool = example.reference_outputs.get("expected_tool")
    if not expected_tool:
        return {"key": "tool_call", "score": 1.0}  # skip

    # Extract tool calls from the run's child runs
    tool_calls = [
        child
        for child in run.child_runs
        if child.run_type == "tool" and child.name == expected_tool
    ]

    if not tool_calls:
        return {
            "key": "tool_call",
            "score": 0.0,
            "comment": f"Expected tool '{expected_tool}' was not called",
        }

    # Check tool arguments (optional)
    expected_args = example.reference_outputs.get("expected_tool_args", {})
    if expected_args:
        actual_args = tool_calls[0].inputs
        for key, value in expected_args.items():
            if actual_args.get(key) != value:
                return {
                    "key": "tool_call",
                    "score": 0.5,
                    "comment": f"Tool '{expected_tool}' called with wrong arg '{key}': expected {value}, got {actual_args.get(key)}",
                }

    return {"key": "tool_call", "score": 1.0}
```

---

## Evaluator Pattern 4: LLM-as-Judge with Custom Criteria

The built-in `criteria_evaluator` uses generic criteria. Write your own LLM-judge evaluator for domain-specific quality:

```python
from langchain_openai import ChatOpenAI

judge_llm = ChatOpenAI(model="gpt-4o", temperature=0)

CUSTOM_CRITERIA = """
You are evaluating a customer support agent's response.
Rate the response on these criteria (0-5 scale):

1. **Completeness**: Does the response address all parts of the user's question?
2. **Accuracy**: Are factual claims correct based on the context?
3. **Tone**: Is the tone appropriate for the customer's situation?
4. **Actionability**: Does the response tell the user what to do next?
5. **Compliance**: Does the response include required disclaimers?

Return a JSON object with scores for each criterion and a brief justification.
"""

def custom_llm_judge_evaluator(run: Run, example: Example) -> dict:
    user_input = example.inputs.get("messages", [{}])[-1].get("content", "")
    agent_output = run.outputs.get("final_response", "")

    prompt = f"""
{CUSTOM_CRITERIA}

User query: {user_input}

Agent response: {agent_output}

Rate the response:
"""

    response = judge_llm.invoke(prompt)

    # Parse structured output (assumes the LLM returns valid JSON)
    import json
    try:
        scores = json.loads(response.content)
    except json.JSONDecodeError:
        return {"key": "llm_judge", "score": 0.0, "comment": "Failed to parse judge response"}

    average_score = sum(scores.values()) / len(scores)
    return {
        "key": "llm_judge",
        "score": average_score / 5.0,  # normalize to 0-1
        "comment": json.dumps(scores),
    }
```

---

## Evaluator Pattern 5: Multi-Turn Coherence

For conversations spanning multiple turns, evaluate the entire trajectory:

```python
def conversation_coherence_evaluator(run: Run, example: Example) -> dict:
    messages = run.outputs.get("messages", [])

    if len(messages) < 2:
        return {"key": "coherence", "score": 0.0, "comment": "Too few messages"}

    # Check that the agent doesn't contradict itself
    contradictions = []
    for i in range(len(messages)):
        for j in range(i + 1, len(messages)):
            if messages[i].get("role") == "assistant" and messages[j].get("role") == "assistant":
                if contradicts(messages[i]["content"], messages[j]["content"]):
                    contradictions.append(f"Message {i} contradicts message {j}")

    if contradictions:
        return {
            "key": "coherence",
            "score": 0.0,
            "comment": f"Contradictions: {contradictions}",
        }

    return {"key": "coherence", "score": 1.0}

def contradicts(msg1: str, msg2: str) -> bool:
    """Simple contradiction check. In production, use an LLM."""
    # e.g., "your refund was approved" vs "your refund is pending"
    statements1 = set(extract_factual_claims(msg1))
    statements2 = set(extract_factual_claims(msg2))
    return bool(statements1 & statements2)  # simplified
```

---

## Running Custom Evaluators

```python
from langsmith.evaluation import evaluate

results = evaluate(
    agent_function,
    data="customer-support-eval-v1",
    evaluators=[
        compliance_evaluator,
        pii_leakage_evaluator,
        tool_call_evaluator,
        custom_llm_judge_evaluator,
    ],
    experiment_prefix="v2.1-custom-eval",
)

# View results
summary = results.summary()
for name, metrics in summary.items():
    print(f"{name}: mean={metrics['mean']:.2%}, count={metrics['count']}")
```

---

## Evaluator Best Practices

### 1. Keep evaluators deterministic where possible

LLM-as-judge evaluators are powerful but non-deterministic. Use deterministic checks (regex, exact match, schema validation) first, then supplement with LLM judges.

### 2. Return actionable comments

A score of 0.0 is useless without explanation. Always include `comment` with the specific reason:

```python
return {
    "key": "pii_leakage",
    "score": 0.0,
    "comment": "Credit card number detected at token position 142-158: '****-****-****-1234'. Full number redacted.",
}
```

### 3. Handle missing data gracefully

Not every evaluator applies to every example:

```python
def tool_call_evaluator(run, example):
    if "expected_tool" not in example.reference_outputs:
        return {"key": "tool_call", "score": None}  # skip, not a failure
    ...
```

### 4. Batch evaluators for efficiency

If multiple evaluators share computation (e.g., extracting tool calls from the run), combine them:

```python
def combined_evaluator(run, example) -> list[dict]:
    results = []

    # Extract once
    tool_calls = [
        child for child in run.child_runs if child.run_type == "tool"
    ]

    results.append(tool_call_evaluator_with_calls(tool_calls, example))
    results.append(tool_argument_evaluator_with_calls(tool_calls, example))

    return results  # can return multiple results
```

---

## Common Mistakes

- **Evaluators that depend on the dataset example's inputs.** Evaluators receive both `run` and `example`. Use `example` for reference, not `run.inputs` which may differ.
- **Hardcoding thresholds.** "Score must be > 0.8" should be a parameter, not a constant in the evaluator.
- **Ignoring the run's child_runs.** The `run.child_runs` tree gives you access to every sub-step (tool calls, LLM calls, node executions). Use it.
- **Expensive evaluators.** If an evaluator calls an LLM (LLM-as-judge), it multiplies evaluation cost. Run expensive evaluators on a subset, not the full dataset.
- **Evaluators that modify state.** Evaluators must be pure functions. Do not make API calls that have side effects.

---

## Interview Takeaway

Custom evaluators encode the domain knowledge that built-in metrics miss. A Lead AI Engineer should be able to write evaluators for compliance, PII detection, tool call correctness, and domain-specific quality using the `Run`/`Example` interface. When asked "how do you enforce regulatory compliance in your agent's output?", the answer should describe a custom evaluator that checks for prohibited phrases, required disclaimers, and PII leaks — run against every dataset example in CI.

Evaluators are the safety net. Without them, every prompt change is a gamble.

---

*Next in series: Guardrails with LangSmith Feedback — connecting guardrail decisions to LangSmith for continuous improvement.*

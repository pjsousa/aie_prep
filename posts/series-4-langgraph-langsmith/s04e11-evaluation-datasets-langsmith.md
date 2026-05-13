# Evaluation Datasets in LangSmith: Testing Agent Behavior

You have traced your agent's runs. You know when it fails. The next question: **how do you measure whether a change makes it better or worse?**

LangSmith **evaluation datasets** solve this. You create a labeled dataset of input-output pairs (or input-only examples with evaluators), run your agent against the dataset, and get a score for each example. This is how you test agent behaviour systematically rather than by intuition.

---

## What Is an Evaluation Dataset?

An evaluation dataset is a collection of **examples**. Each example has:

- **Inputs** — the prompt(s) or state that the agent receives.
- **Reference outputs** (optional) — the ideal answer for comparison.
- **Metadata** — tags, categories, notes.

```
Example 1:
  Input: "What's the status of my refund?"
  Reference: The agent should retrieve the refund status and respond with
             the current state (pending/approved/paid).
  Category: billing

Example 2:
  Input: "My internet keeps dropping every 10 minutes"
  Reference: The agent should ask about router model, check outage status,
             suggest basic troubleshooting.
  Category: tech_support
```

---

## Creating a Dataset

### 1. Via the LangSmith UI

Open LangSmith → Datasets → Create Dataset → Add examples manually or upload CSV/JSON.

### 2. Via the Python SDK

```python
from langsmith import Client

client = Client()

dataset = client.create_dataset(
    dataset_name="customer-support-eval-v1",
    description="Evaluation dataset for customer support agent. 50 examples covering billing, tech, and account issues.",
)

# Add examples
examples = [
    {
        "inputs": {"messages": [{"role": "user", "content": "What's my current balance?"}]},
        "reference_outputs": {"expected_action": "check_balance"},
        "metadata": {"category": "billing", "difficulty": "easy"},
    },
    {
        "inputs": {"messages": [{"role": "user", "content": "I need a refund for order ORD-98765"}]},
        "reference_outputs": {"expected_action": "process_refund", "needs_approval": True},
        "metadata": {"category": "billing", "difficulty": "medium"},
    },
    # ... 48 more examples
]

client.create_examples(
    dataset_id=dataset.id,
    examples=examples,
)
```

### 3. From production traces

The most valuable datasets come from real production data:

```python
# Pull failed runs from LangSmith and add them to a dataset
failed_runs = client.list_runs(
    project_name="customer-support-prod",
    filter="eq('status', 'error')",
    limit=100,
)

failing_examples = []
for run in failed_runs:
    failing_examples.append({
        "inputs": run.inputs,
        "reference_outputs": {"expected": "graceful_error_handling"},
        "metadata": {"source_run_id": str(run.id), "error": run.error},
    })

client.create_examples(dataset_id=dataset.id, examples=failing_examples)
```

---

## Running an Evaluation

Once the dataset is ready, run the evaluation:

```python
from langsmith.evaluation import evaluate

# Define your agent as a function to evaluate
def agent_function(inputs: dict) -> dict:
    """Run the agent and return the output."""
    result = graph.invoke(inputs)
    return {
        "messages": result["messages"],
        "final_response": result["messages"][-1].content if result["messages"] else "",
    }

# Run evaluation
results = evaluate(
    agent_function,
    data=dataset_name,           # name of the dataset
    evaluators=[exact_match,    # list of evaluator functions
                response_contains_key_info],
    experiment_prefix="prompt-v3-eval",
    metadata={"agent_version": "2.1.0", "prompt": "v3"},
)
```

LangSmith runs the agent against every example in the dataset, collects the outputs, runs each evaluator, and returns a summary.

---

## Built-In Evaluators

LangSmith provides several built-in evaluators:

```python
from langsmith.evaluation import (
    exact_match,
    contains,
    criteria_evaluator,
    pairwise_comparison,
)
```

### exact_match

Checks if the agent's output exactly matches the reference:

```python
def exact_match(run, example):
    predicted = run.outputs.get("final_response", "")
    expected = example.reference_outputs.get("expected_response", "")
    return {"score": 1.0 if predicted.strip() == expected.strip() else 0.0}
```

### criteria_evaluator

LLM-as-judge: asks an LLM to rate the output on criteria:

```python
from langsmith.evaluation import criteria_evaluator

helpfulness_eval = criteria_evaluator(
    criteria="helpfulness",
    llm=ChatOpenAI(model="gpt-4o"),
)

results = evaluate(
    agent_function,
    data=dataset_name,
    evaluators=[helpfulness_eval],
)
```

The LLM judge returns a binary (pass/fail) or scaled score depending on the criteria.

### embeddings_distance

Measures semantic similarity between output and reference:

```python
from langsmith.evaluation import embeddings_distance

semantic_similarity = embeddings_distance(
    embeddings=OpenAIEmbeddings(),
    distance="cosine",
)
```

---

## Evaluation with LangGraph

For LangGraph agents, the evaluation function should handle the graph's async nature:

```python
import asyncio

async def async_agent_function(inputs: dict) -> dict:
    result = await graph.ainvoke(
        inputs,
        config={"configurable": {"thread_id": f"eval-{uuid4()}"}},
    )
    return {"messages": result["messages"], "output": result["messages"][-1].content}

# LangSmith evaluate can run async functions
results = await evaluate(
    async_agent_function,
    data=dataset_name,
    evaluators=[exact_match, criteria_evaluator("correctness")],
)
```

---

## Writing a Dataset-Driven Regression Test

Use datasets in CI to catch regressions before deployment:

```python
# test_agent_regression.py
def test_agent_on_eval_dataset():
    results = evaluate(
        agent_function,
        data="customer-support-eval-v1",
        evaluators=[exact_match, response_contains_key_info],
    )

    summary = results.summary()
    assert summary["exact_match"]["mean"] > 0.80, \
        f"Exact match score {summary['exact_match']['mean']:.2%} below 80% threshold"
    assert summary["response_contains_key_info"]["mean"] > 0.90, \
        f"Key info score {summary['response_contains_key_info']['mean']:.2%} below 90% threshold"
```

Run this in CI after every prompt change, model update, or tool modification.

---

## Dataset Versioning and Iteration

Datasets evolve. You will find edge cases your dataset doesn't cover:

```python
# Add new examples from production incidents
def add_failure_to_dataset(run_id: str, dataset_name: str):
    run = client.read_run(run_id)
    client.create_example(
        dataset_name=dataset_name,
        inputs=run.inputs,
        reference_outputs={"expected": "correct_behavior"},
        metadata={"source": "incident-postmortem", "run_id": run_id},
    )
```

Create dataset versions:

```python
dataset_v1 = client.create_dataset("customer-support-eval-v1")
dataset_v2 = client.create_dataset("customer-support-eval-v2")
# v2 has all v1 examples plus new edge cases
```

---

## Evaluating Multi-Turn Conversations

For agents that handle back-and-forth, the dataset should model multi-turn interactions:

```python
multi_turn_example = {
    "inputs": {
        "messages": [
            {"role": "user", "content": "I need help with my order"},
            {"role": "assistant", "content": "Sure, what's your order ID?"},
            {"role": "user", "content": "ORD-12345"},
        ]
    },
    "reference_outputs": {
        "expected_tool_calls": ["lookup_order"],
        "final_response_contains": ["status", "delivery"],
    },
}
```

The evaluator checks the agent's response to the full conversation history, not just the last message.

---

## Common Mistakes

- **Small datasets.** 5 examples are not enough to measure generalisation. Start with 30-50 examples covering the main categories and difficulty levels.
- **Leakage between train and eval.** If your dataset contains examples the agent has already seen in training (or few-shot prompts), scores will be misleading.
- **Binary evaluators for nuanced tasks.** "Correct" vs "incorrect" is rarely accurate for LLM outputs. Use LLM-as-judge criteria evaluators or semantic similarity for open-ended tasks.
- **Not updating datasets.** A static dataset becomes stale as the product evolves. Add new examples from production failures weekly.
- **Only testing happy paths.** Most value comes from edge cases: ambiguous inputs, missing information, tool failures, out-of-scope requests.

---

## Interview Takeaway

Evaluation datasets are how you systematically measure agent quality. A Lead AI Engineer should be able to create a dataset from production traces, run evaluations with built-in and custom evaluators, and set regression thresholds in CI. When asked "how do you know your agent is getting better?", the answer should include "we maintain an evaluation dataset of 50+ scenarios and run it against every prompt and model change."

Datasets turn subjective "feels better" into objective scores. Without them, you cannot ship with confidence.

---

*Next in series: Custom Evaluators for Agent Quality — domain-specific quality checks beyond built-in metrics.*

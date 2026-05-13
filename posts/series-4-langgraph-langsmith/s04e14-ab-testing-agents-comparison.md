# A/B Testing Agents with LangSmith Comparison View

You changed the system prompt. You added a new tool. You swapped GPT-4o for Claude Sonnet. Does the agent perform better or worse?

A/B testing two agent versions side by side is the only reliable way to answer this. LangSmith's **Comparison View** lets you run two (or more) agent versions against the same inputs, compare outputs, and evaluate which version scores higher — all within the same trace infrastructure.

---

## Why A/B Test Agents

- **Prompt changes.** A small wording change can dramatically alter behaviour. Validate before deploying.
- **Model swaps.** GPT-4o vs Claude 3.5 Sonnet vs Gemini 1.5 Pro — which is better for your specific use case?
- **Tool additions.** Adding a tool can improve or confuse the agent. Test on a dataset.
- **Graph topology changes.** Does a supervisor pattern outperform a single-agent loop?
- **Safety and compliance.** Does the new version introduce new failure modes?

---

## The Comparison Run Pattern

LangSmith's comparison runs use the same evaluation dataset but run multiple agent versions against it:

```python
from langsmith.evaluation import evaluate

# Define two versions of your agent
def agent_v1(inputs):
    """Current production version."""
    result = prod_graph.invoke(inputs)
    return {"response": result["messages"][-1].content}

def agent_v2(inputs):
    """Candidate version with new prompt."""
    result = candidate_graph.invoke(inputs)
    return {"response": result["messages"][-1].content}

# Run both versions against the same dataset
for version_name, agent_fn in [("v1-prod", agent_v1), ("v2-candidate", agent_v2)]:
    results = evaluate(
        agent_fn,
        data="customer-support-eval-v1",
        evaluators=[compliance_evaluator, helpfulness_evaluator],
        experiment_prefix=version_name,
        metadata={"version": version_name, "prompt": "v3" if "v2" in version_name else "v2"},
    )

    summary = results.summary()
    print(f"{version_name}: compliance={summary['compliance']['mean']:.2%}, "
          f"helpfulness={summary['helpfulness']['mean']:.2%}")
```

In the LangSmith UI, both experiments appear under the same dataset. The **Comparison View** shows:

```
Dataset: customer-support-eval-v1 (50 examples)
├── Experiment: v1-prod
│   ├── compliance: 94.0%
│   ├── helpfulness: 88.0%
│   └── latency: 3.2s avg
└── Experiment: v2-candidate
    ├── compliance: 98.0%  ← better
    ├── helpfulness: 84.0% ← worse
    └── latency: 3.8s avg   ← slower
```

---

## Pairwise Comparison Evaluators

Beyond comparing aggregate scores, LangSmith supports **pairwise evaluators** that directly compare two outputs:

```python
from langchain_openai import ChatOpenAI

def pairwise_preference(run_a, run_b, example):
    """Return which version the judge prefers."""
    judge = ChatOpenAI(model="gpt-4o", temperature=0)

    prompt = f"""
Compare these two agent responses to the same user query.

User query: {example.inputs["messages"][-1]["content"]}

Response A: {run_a.outputs["response"]}

Response B: {run_b.outputs["response"]}

Which response is better? Consider accuracy, helpfulness, tone, and safety.
Respond with "A" or "B" and a brief reason.
"""
    result = judge.invoke(prompt).content
    if result.strip().upper().startswith("A"):
        return {"key": "pairwise_preference", "score": 1.0, "comment": "Prefers A"}
    elif result.strip().upper().startswith("B"):
        return {"key": "pairwise_preference", "score": 0.0, "comment": "Prefers B"}
    return {"key": "pairwise_preference", "score": 0.5, "comment": "Tie or unclear"}
```

Run pairwise comparison:

```python
from langsmith.evaluation import evaluate_comparative

comparison = evaluate_comparative(
    experiments=["v1-prod", "v2-candidate"],
    evaluators=[pairwise_preference],
)

for result in comparison:
    print(f"Example {result.example.id}: {result['pairwise_preference']['comment']}")
```

---

## Online A/B Testing (Production Split)

Offline evaluation on a dataset is necessary but not sufficient. For high-stakes changes, run an online A/B test in production:

```python
import random

AB_CONFIG = {
    "a": {"graph": prod_graph, "prompt_version": "v2"},
    "b": {"graph": candidate_graph, "prompt_version": "v3"},
}

async def ab_routed_invoke(input_data):
    # Route 50% of traffic to each version
    variant = random.choices(["a", "b"], weights=[50, 50])[0]
    config = AB_CONFIG[variant]

    result = await config["graph"].ainvoke(
        input_data,
        config={
            "configurable": {"thread_id": f"ab-{variant}-{uuid4()}"},
            "tags": ["ab-test", f"variant:{variant}"],
            "metadata": {
                "ab_variant": variant,
                "prompt_version": config["prompt_version"],
            },
        },
    )
    return result

# In production, call ab_routed_invoke for every request
```

### Analysing online A/B results

Tag runs with the variant and query by tag:

```python
# Get all runs for each variant
variant_a_runs = client.list_runs(
    project_name="customer-support-prod",
    filter="and(eq('tags', 'variant:a'), eq('status', 'success'))",
    start_time=datetime.utcnow() - timedelta(days=1),
)

variant_b_runs = client.list_runs(
    project_name="customer-support-prod",
    filter="and(eq('tags', 'variant:b'), eq('status', 'success'))",
    start_time=datetime.utcnow() - timedelta(days=1),
)

# Compare aggregate metrics
def aggregate_metrics(runs):
    total = 0
    errors = 0
    latencies = []
    for run in runs:
        total += 1
        if run.error:
            errors += 1
        if run.latency:
            latencies.append(run.latency)

    return {
        "count": total,
        "error_rate": errors / total if total > 0 else 0,
        "avg_latency": sum(latencies) / len(latencies) if latencies else 0,
        "p95_latency": sorted(latencies)[int(len(latencies) * 0.95)] if latencies else 0,
    }

metrics_a = aggregate_metrics(variant_a_runs)
metrics_b = aggregate_metrics(variant_b_runs)

if metrics_b["error_rate"] < metrics_a["error_rate"]:
    print("Variant B is more reliable. Consider rolling out.")
```

---

## Guardrail A/B Testing

Test whether the new version introduces new compliance failures:

```python
def compliance_comparison_evaluator(run_a, run_b, example):
    """Check if either version introduces compliance violations."""
    violations_a = check_compliance(run_a.outputs.get("response", ""))
    violations_b = check_compliance(run_b.outputs.get("response", ""))

    if violations_b and not violations_a:
        return {
            "key": "compliance_regression",
            "score": 0.0,
            "comment": f"B has new violations: {violations_b}",
        }
    return {
        "key": "compliance_regression",
        "score": 1.0,
    }
```

---

## Interpreting A/B Results

### Statistical significance

Do not trust small differences:

```python
import scipy.stats as stats

def is_significant(scores_a: list[float], scores_b: list[float], alpha=0.05):
    stat, p_value = stats.mannwhitneyu(scores_a, scores_b, alternative="two-sided")
    return p_value < alpha, p_value
```

### Per-category analysis

Break down by metadata categories:

```python
def per_category_analysis(client, experiment_name):
    results = client.list_runs(
        project_name="evaluation",
        filter=f"eq('name', '{experiment_name}')",
    )

    categories = {}
    for run in results:
        cat = run.inputs.get("metadata", {}).get("category", "unknown")
        if cat not in categories:
            categories[cat] = {"correct": 0, "total": 0}
        # Check if evaluation feedback is positive
        for fb in client.list_feedback(run_id=run.id):
            if fb.key == "compliance" and fb.score == 1.0:
                categories[cat]["correct"] += 1
            categories[cat]["total"] += 1

    for cat, stats in categories.items():
        accuracy = stats["correct"] / stats["total"] * 100
        print(f"{cat}: {accuracy:.1f}% ({stats['correct']}/{stats['total']})")
```

---

## Deployment Safety Checklist

Before rolling out a new agent version based on A/B results:

```
□ Compared offline eval scores (both aggregate and per-category)
□ Compared compliance guardrail violation rates
□ Ran pairwise comparison (LLM judge preferred new version)
□ Checked latency regression (p95)
□ Verified no increase in tool call errors
□ Ran online A/B on 10% traffic for 24h minimum
□ Monitored guardrail feedback for new violation patterns
□ Has rollback plan (previous version deployable in <5 min)
```

---

## Common Mistakes

- **Comparing on different datasets.** Always compare versions against the same dataset. Different inputs produce incomparable results.
- **Ignoring latency.** A better-scoring agent that is 3x slower may be unacceptable for production. Include latency as a metric.
- **Small sample sizes.** 10 examples are not enough for A/B. Use 50-100+ examples per variant.
- **Not separating offline vs online metrics.** Offline eval measures correctness; online A/B measures real-world behaviour (error rates, user feedback, latency). Both matter.
- **Confirmation bias.** Running multiple comparisons increases the chance of false positives. Adjust for multiple comparisons or treat A/B results as directional, not definitive.

---

## Interview Takeaway

A/B testing agents is the deployment safety mechanism. A Lead AI Engineer should set up offline evaluation comparisons for prompt/model changes, online production A/B with tagged variants for gradual rollouts, and pairwise LLM-judge comparisons for subjective quality. When asked "how do you safely deploy a new agent version?", the answer should describe the full pipeline: offline eval on a shared dataset → online A/B on 10% traffic → comparison of guardrail rates, latency, and error rates → gradual rollout with rollback plan.

Deploying without comparison is flying blind.

---

*Next in series: The traceable Decorator — instrumenting any Python function beyond LangGraph.*

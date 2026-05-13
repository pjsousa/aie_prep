# Tracing in OpenAI Agents SDK

The OpenAI Agents SDK includes a built-in tracing system that captures every step of an agent run: LLM calls, tool invocations, handoffs, guardrail checks, and the final result. You wrap a block of code in a `trace()` context manager, and the SDK automatically records a trace to the OpenAI dashboard (or a custom processor).

## The Trace Primitive

```python
from agents import Agent, Runner, trace

async def main():
    agent = Agent(
        name="ResearchAgent",
        instructions="Search and summarize.",
        tools=[search_tool],
    )

    with trace("research_workflow"):
        result = await Runner.run(agent, "Latest AI research papers")
        print(result.final_output)
```

Every LLM call, every tool invocation, and every handoff inside the `with trace()` block is recorded as a **span** in a single trace. The dashboard renders this as a tree:

```
research_workflow                        ← trace
├── agent.run (ResearchAgent)           ← span
│   ├── llm.call (gpt-4o, messages=12)  ← span
│   ├── tool.call (search_tool)         ← span
│   ├── llm.call (gpt-4o, messages=14)  ← span
│   └── final.output                    ← span
└── result
```

## What Gets Traced Automatically

The SDK instruments its own internals. Without any configuration, you get:

| Event | Span Type | Data Captured |
|---|---|---|
| Agent run | `agent.run` | Agent name, model, input, output |
| LLM call | `llm.call` | Model, messages, tokens used, latency |
| Tool call | `tool.call` | Tool name, input params, result, duration |
| Guardrail check | `guardrail.check` | Guardrail name, tripwire status |
| Handoff | `handoff` | Source agent, target agent, context |
| Function tool execution | `function.tool.call` | Function name, args, return value |

## Custom Spans

You can add your own spans to track non-SDK operations — database queries, API calls, cache lookups:

```python
from agents import trace, custom_span

async def search_knowledge_base(query: str) -> str:
    with custom_span("knowledge_base_search", {"query": query}) as span:
        results = await db.query(...)
        span.set_output({"result_count": len(results)})
        return results
```

These appear in the same trace tree, giving you a unified view of agent + infrastructure activity.

## Trace Configuration

Traces are configured through the SDK client or environment variables:

```python
from agents import set_trace_processors, TraceProcessor

class CustomTraceProcessor(TraceProcessor):
    async def on_trace_start(self, trace):
        await log_to_elasticsearch(trace)

    async def on_trace_end(self, trace):
        await log_to_elasticsearch(trace)

set_trace_processors([CustomTraceProcessor()])
```

You can send traces to:
- **OpenAI dashboard** — Default. View traces at platform.openai.com.
- **Custom processor** — Write your own (Elasticsearch, Datadog, S3).
- **Both** — Chain processors to send to OpenAI + your observability stack.

## Tracing vs LangSmith

| Dimension | OpenAI SDK Tracing | LangSmith |
|---|---|---|
| Setup | `with trace()` — zero config | `LANGSMITH_API_KEY` env var + project |
| Default destination | OpenAI dashboard | LangSmith UI |
| Custom destination | Custom `TraceProcessor` | `traceable()` decorator |
| Span types | SDK-instrumented (agent, tool, LLM) | Any function via `@traceable` |
| Evaluation | Not available | LangSmith datasets + evaluators |
| Feedback | Not available | LangSmith feedback (thumbs, scores) |
| Prompt versioning | Not available | LangSmith Hub |
| Cost | Included with API usage | Separate LangSmith tier |
| Data retention | OpenAI's retention policy | Configurable project retention |
| Comparison views | Single-trace view | Side-by-side run comparison |

## When SDK Tracing Is Enough

SDK tracing excels at **diagnosing agent behavior** during development and early production:

- "Why did the agent call the wrong tool?" — The trace shows the LLM messages that led to the call.
- "Which tool is slow?" — Span durations highlight latency.
- "How many tokens per handoff?" — Token counts per LLM call are captured.
- "Did the guardrail fire?" — Guardrail spans show tripwire status.

For a single-agent, stateless system, SDK tracing covers the vast majority of debugging needs.

## When LangSmith Is Required

LangSmith pulls ahead when you need:

1. **Regression testing** — Run 100 test cases, compare outputs across agent versions.
2. **Quantitative evaluation** — Score outputs with custom evaluators, track score trends over time.
3. **Prompt management** — Version, tag, and deploy prompts through LangSmith Hub.
4. **Feedback loops** — Collect user feedback (thumbs up/down) and correlate with traces.
5. **A/B comparison** — Run two agent versions on the same inputs, compare side by side.

```python
# LangSmith — what SDK tracing cannot do
from langsmith import evaluate

def correctness_evaluator(outputs, reference_outputs):
    score = llm_judge(outputs["answer"], reference_outputs["answer"])
    return {"score": score, "key": "correctness"}

evaluate(
    lambda inputs: agent.invoke(inputs),
    data="test_dataset",
    evaluators=[correctness_evaluator],
)
```

## Production Recommendation

For FTSE 100 production systems:

- **Use SDK tracing for real-time debugging** — Every agent run goes to the dashboard. Engineers inspect traces during incidents.
- **Use LangSmith (or similar) for evaluation** — Track quality metrics over time. Detect regressions before they reach customers.
- **Use custom processors for compliance** — Send traces to your SIEM (Splunk, Elastic) for audit retention.

The two systems are complementary, not competing. SDK tracing tells you *what happened*. LangSmith tells you *whether it was good*.

## Interview Takeaway

"The OpenAI Agents SDK has built-in tracing via the `trace()` context manager. It captures every LLM call, tool invocation, and handoff automatically — no configuration needed. For debugging individual agent runs, it's sufficient. For evaluation, regression testing, and feedback collection, you still need LangSmith."

This two-tier answer — know the capability, know its limits — shows you understand observability as an architecture concern, not a feature checkbox.

The kick-off prompt for this post: *"Built-in tracing. Compare with LangSmith. Know when the SDK's tracing is enough."*

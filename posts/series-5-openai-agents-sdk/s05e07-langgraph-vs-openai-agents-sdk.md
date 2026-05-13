# LangGraph vs OpenAI Agents SDK: A Decision Framework

This is the comparison post the entire series builds toward. Every post so far — agent loops, handoffs, guardrails, tools, tracing — has implicitly contrasted the two frameworks. Now we make it explicit: given a project, which framework do you choose, and why?

## The Core Difference

```
OpenAI Agents SDK = Declarative agent with implicit loop
LangGraph         = Explicit state machine with custom graph
```

The SDK gives you a pre-built runner (`Runner.run`) that handles the loop internally. LangGraph gives you `StateGraph` and asks you to define every node, every edge, and every state key.

This is not "SDK is simpler, LangGraph is harder." It is a tradeoff with concrete consequences.

## Comparison Axes

### 1. State Management

| Concern | OpenAI SDK | LangGraph |
|---|---|---|
| State shape | Flat message list (implicit) | Custom `TypedDict` (explicit) |
| State mutations | Append-only (messages) | Arbitrary (any key) |
| Intermediate state | Not inspectable mid-loop | Visible at every node |
| Persistence | Not built-in | Checkpointer (SQLite, Postgres) |
| Human-in-the-loop | Not supported | Interrupt/resume |

**Decision**: If your agent has structured state beyond messages (e.g., `{"found_docs": [...], "verified_facts": [...], "draft": "..."}`), LangGraph's explicit state is necessary. If the state is just conversation history, the SDK works.

### 2. Control Flow

```python
# SDK — implicit loop, no visible branches
result = await Runner.run(agent, input)
```

```python
# LangGraph — every branch is visible
graph.add_conditional_edges(
    "decide_route",
    router,
    {
        "research": "search_web",
        "summarize": "generate_summary",
        "escalate": "human_review",
    }
)
```

| Concern | OpenAI SDK | LangGraph |
|---|---|---|
| Branching | Model decides via tool calls | Code decides via conditional edges |
| Routing logic | Implicit (LLM chooses) | Explicit (Python function) |
| Number of branches | Unlimited (model-driven) | Fixed at graph compile time |
| Testability | Integration test only | Unit-test each edge function |

**Decision**: Use LangGraph when routing logic must be deterministic, auditable, or complex (nested conditions, business rules). Use the SDK when routing is simple and the LLM's natural language understanding adds value.

### 3. Tool Management

| Concern | OpenAI SDK | LangGraph |
|---|---|---|
| Tool definition | `@function_tool` decorator | Any Python function |
| Tool discovery | Collected from `tools=[]` | Must be passed to `ToolNode` |
| Tool errors | Returned as tool messages | Custom error handling in node |
| Hosted tools | Native support | Not supported |
| MCP tools | Via MCP integration | Via MCP integration (both support it) |

Both frameworks handle tool calling well. The SDK's hosted tools are the differentiator — if you need Code Interpreter or Web Browsing, the SDK has built-in support. LangGraph requires implementing these yourself or wrapping the OpenAI API.

### 4. Observability

| Concern | OpenAI SDK | LangGraph + LangSmith |
|---|---|---|
| Default tracing | Built-in (`trace()` context) | LangSmith (external) |
| Trace granularity | Agent, tool, LLM, guardrail, handoff | Same + any `@traceable` function |
| Evaluation | None | Datasets, evaluators, comparison views |
| Feedback | None | Thumbs, scores, annotation queues |
| Cost | Included with usage | Separate LangSmith tier |

**Decision**: SDK tracing is sufficient for debugging individual runs. If you need regression testing, evaluation, or feedback collection, add LangSmith to LangGraph (or use it alongside the SDK via custom processors).

### 5. Production Operations

| Concern | OpenAI SDK | LangGraph |
|---|---|---|
| Deployment | Any Python runtime | Any Python runtime |
| Scaling | Stateless → scale horizontally | Stateless or stateful (checkpointer) |
| Rate limiting | Manual | Manual (middleware) |
| Caching | Manual | Manual |
| Monitoring | SDK traces + custom metrics | LangSmith + custom metrics |
| Multi-tenancy | Per-request agent config | Per-thread state isolation |

Both frameworks deploy as standard Python services. LangGraph's checkpointer adds a persistence layer that is essential for long-running workflows but adds operational complexity (database migrations, connection pooling, state cleanup).

## The Decision Matrix

```
                      ┌─────────────────────────────────────┐
                      │     Does the agent need...          │
                      ├────────────┬────────────┬───────────┤
                      │ Structured │ Conditional│ Human-in- │
                      │   State    │  Routing   │ the-Loop  │
┌─────────────────────┼────────────┼────────────┼───────────┤
│ YES to any          │  LangGraph │  LangGraph │ LangGraph │
├─────────────────────┼────────────┼────────────┼───────────┤
│ All NO:             │            │            │           │
│ Simple Q&A          │    SDK     │    SDK     │    SDK    │
│ Tool-using agent    │    SDK     │    SDK     │    SDK    │
│ Linear workflow     │    SDK     │    SDK     │    SDK    │
│ Prototype / MVP     │    SDK     │    SDK     │    SDK    │
├─────────────────────┼────────────┼────────────┼───────────┤
│ Mixed:              │            │            │           │
│ Needs hosted tools  │    SDK     │  LangGraph │ LangGraph │
│ Needs evaluation    │  Both*     │  Both*     │  Both*    │
└─────────────────────┴────────────┴────────────┴───────────┘
*Both = SDK for agent runtime, LangSmith for evaluation
```

## The One-Sentence Rule

> Use the OpenAI SDK when you want an agent to "just work" with minimal code. Use LangGraph when you need to control, inspect, or persist what happens inside the loop.

## When You Need Both

For an FTSE 100 hyper-automation platform, the answer is often "both":

- **Fast lanes**: Simple automations (data extraction, classification, summarization) → OpenAI SDK. Ship fast, iterate fast.
- **Complex lanes**: Multi-step approval workflows, conditional routing, audit trails → LangGraph. Control every step.
- **Evaluation**: LangSmith across both. Same datasets, same evaluators, same quality bar.
- **Unified tracing**: SDK traces for SDK agents, LangSmith traces for LangGraph agents. Both feed the same observability dashboard.

This polyglot framework strategy is the correct answer for a Lead AI Engineer designing at the platform level.

## Interview Takeaway

This is one of the most likely interview questions you will face. Prepare a structured answer:

1. **State** — "LangGraph for explicit state, SDK for implicit message list."
2. **Control** — "LangGraph for deterministic routing, SDK for LLM-driven routing."
3. **Persistence** — "LangGraph for multi-turn with checkpoints, SDK for stateless request-response."
4. **Tools** — "SDK for hosted tools, both for function tools."
5. **Decision rule** — "SDK for simple, LangGraph for complex, both for enterprise."

Then close with: "At FTSE 100 scale, the platform runs both. The decision is not which framework to standardize on — it's which framework to use for each use case."

The kick-off prompt for this post: *"Critical interview topic. State management, debugging, deployment, production operations."*

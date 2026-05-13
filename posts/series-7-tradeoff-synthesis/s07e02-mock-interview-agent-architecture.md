# Mock Interview: Answering the Top 5 Agent Architecture Questions

**Series 7 · Agent Framework Tradeoff Synthesis | Read time: ~12 min**

You have built the knowledge. Now you need to deliver it under pressure.

This is a mock interview. Five questions — drawn from the coach's interactive prompts — covering agent architecture, framework selection, MCP design, and tradeoff reasoning. For each, you get the question, a model answer, the interviewer's follow-up, and the evaluation criteria a Lead AI Engineer interviewer is looking for.

Read the question. Pause. Answer it out loud. Then read the model answer. Score yourself.

---

## Question 1: The Skeptical Architect — ReAct & Topology Design

> *"Explain the ReAct pattern to me as if I'm a skeptical solutions architect. Then tell me: when would you use a single-agent loop vs. an orchestrator-workers topology vs. a fully peer-to-peer multi-agent mesh? Give me concrete tradeoffs around latency, reliability, debuggability, and failure modes."*

### Model Answer

"The ReAct pattern — Reasoning and Acting — is a loop with four steps:

1. **Reason:** The LLM receives the user input plus any observations from prior steps, and plans what to do next.
2. **Act:** The LLM emits a tool call in a structured format (e.g., a JSON function call).
3. **Observe:** The system executes the tool and returns the result as a new message.
4. **Repeat:** The LLM sees the observation and decides whether to take another action or produce the final answer.

The loop terminates when the LLM emits a final response instead of a tool call.

Now on topology selection:

**Single-agent loop** is right when the task is narrow — one domain, 3-5 tools, no need for specialized sub-agents. Latency is low (one LLM call per step), reliability is high because there's no inter-agent communication to fail, and debugging is straightforward because you trace a single execution path. Failure mode: the single agent's context window fills up on long tasks.

**Orchestrator-workers topology** — one supervisor agent that decomposes tasks and delegates to specialist worker agents — is right when the task spans multiple domains (e.g., billing AND technical support). Tradeoffs: latency increases because the orchestrator must complete before workers start, and in some designs workers report back to the orchestrator for synthesis. Debuggability is harder — you need to trace across agent boundaries. Reliability depends on the orchestrator: if it fails, the whole system fails. But you gain modularity: each worker can have its own tools, memory, and guardrails.

**Peer-to-peer mesh** is right when agents need to negotiate or collaborate without a central controller — think supply chain coordination where each agent owns one node. Latency is highest because agents communicate synchronously. Debuggability is worst — emergent behavior is hard to trace. Reliability risk is 'cascade failure': one slow agent blocks the entire mesh. I would almost never use this in production unless there is an explicit requirement for decentralized decision-making.

**Rule of thumb:** Start with a single agent. Add orchestrator-workers when the single agent's prompt becomes unwieldy. Use mesh only when you have no other choice."

### Follow-Up

> *"You mentioned the orchestrator as a single point of failure. How do you mitigate that?"*

"Add a timeout on the orchestrator invocation. If it doesn't respond within the window, route to a fallback orchestration prompt or escalate to a human. Also persist the orchestrator's state — if it crashes mid-workflow, you want to resume from the last checkpoint, not restart."

### Evaluation Criteria

| Signal | Look For |
|--------|----------|
| ReAct accuracy | Mentions all 4 steps in order — Reason, Act, Observe, Repeat |
| Topology tradeoffs | Names at least 2 tradeoffs per topology (not just pros) |
| Failure mode awareness | Identifies context window, cascading failure, SPOF |
| Concrete language | Uses specific examples, not generic statements |

---

## Question 2: The Product-Driven Manager — LangGraph State Machine

> *"We need an agent that takes a customer support ticket, researches the knowledge base, generates a draft response, gets a human to approve it, then sends it via email. If the human rejects it, the agent should revise based on feedback and resubmit. Walk me through your LangGraph state machine design — nodes, edges, state schema, routing conditions. Also tell me: what would you trace and evaluate in LangSmith to make sure this is working reliably in production?"*

### Model Answer

"Here is the state machine design:

**State schema:**

```python
class TicketState(TypedDict):
    ticket_id: str
    customer_id: str
    issue_category: str
    kb_articles: List[dict]
    draft_response: str
    human_feedback: str
    approval_status: str  # "pending" | "approved" | "rejected"
    revision_count: int
```

**Nodes:**

1. `classify` — Reads the ticket, determines category (billing, tech, account).
2. `research_kb` — Queries the knowledge base, populates `kb_articles`.
3. `draft_response` — Generates an initial draft from ticket + KB articles.
4. `send_for_approval` — Sends the draft to a human via email/Slack and sets `approval_status` to "pending". Uses LangGraph's interrupt to pause execution.
5. `handle_approval` — Receives the human's response. If "approved", proceeds to `send_email`. If "rejected" and `revision_count < 3`, proceeds to `revise_draft`. If rejected and `revision_count >= 3`, escalates.
6. `revise_draft` — Updates the draft based on `human_feedback`, increments `revision_count`, loops back to `send_for_approval`.
7. `send_email` — Sends the final draft and exits.

**Conditional edge:**

```python
graph.add_conditional_edges(
    "handle_approval",
    router,
    {
        "approved": "send_email",
        "revise": "revise_draft",
        "escalate": END
    }
)

def router(state: TicketState) -> str:
    if state["approval_status"] == "approved":
        return "approved"
    if state["revision_count"] >= 3:
        return "escalate"
    return "revise"
```

The interrupt pattern using LangGraph's checkpointer allows the agent to pause for hours or days while waiting for human input.

**For LangSmith:**
- **Trace every run** — full state snapshots at each node. This lets me replay any ticket and see exactly what the agent knew at each step.
- **Evaluation dataset** of 100 historical tickets. Run nightly evaluations comparing draft quality against known-good responses.
- **Custom evaluators:** `response_quality` (does the draft address the ticket?), `hallucination_check` (does the draft cite KB articles that exist?), `revision_efficiency` (how many revision rounds per ticket?).
- **Comparison view** when updating the draft prompt — run both versions against the eval dataset, compare scores before promoting."

### Follow-Up

> *"How do you handle the case where the human never responds?"*

"Add a timeout to the interrupt. If the human doesn't respond within, say, 4 hours, the agent sends an escalation notification to a supervisor and closes the loop with a fallback response: 'We are still reviewing your request.' In LangGraph, you can implement this with a timeout edge from the interrupt node."

### Evaluation Criteria

| Signal | Look For |
|--------|----------|
| Complete state schema | Names fields for ticket, draft, feedback, approval, revision count |
| Cycle handling | Shows the revision loop as a deliberate design choice, not an afterthought |
| Interrupt awareness | Understands LangGraph's interrupt/resume pattern |
| Eval strategy | Names trace datasets, custom evaluators, and A/B comparison |

---

## Question 3: The Skeptical Architect — LangGraph vs OpenAI SDK

> *"You've built a LangGraph agent for the support ticket flow. Now convince me why I might use OpenAI Agents SDK instead for the next project. Where does LangGraph win? Where does the SDK win? Be specific about state management, debugging, deployment, and production operations."*

### Model Answer

"I'd use the OpenAI Agents SDK when three conditions hold:

1. **Simple control flow** — the agent calls tools in sequence or hands off between agents, with no cycles or conditional branching.
2. **No pause/resume** — every request gets a complete response in one shot; there is no human approval step mid-flow.
3. **Small team, fast iteration** — the SDK's lower boilerplate means we can ship the first version today and add complexity later.

Here is the side-by-side comparison:

| Dimension | LangGraph | OpenAI SDK |
|-----------|-----------|------------|
| **State management** | Explicit TypedDict — every mutation is visible and testable | Implicit conversation history — simple but opaque |
| **Complex flows** | Cycles, parallel forks, subgraphs | Sequential agent calls + handoffs |
| **Debugging** | Full state replay per node, step-through | Agent loop trace, less granular |
| **Deployment** | Needs checkpointer backend, graph compilation step | `Runner.run()` — deploy as a function |
| **Human-in-the-loop** | Native interrupt/resume with checkpointers | Not supported |
| **Production ops** | Higher — manage threads, checkpointers, compiled graphs | Lower — fewer moving parts |

**Concrete decision:** If the new project is a 'summarize this document' or 'answer this question from our FAQ' — no human approval, no branching — I pick the SDK. If the project requires 'investigate, get approval, revise, send, and log everything for audit' — LangGraph."

### Follow-Up

> *"The SDK is simpler. Why wouldn't I always use it and add complexity when needed?"*

"Because adding complexity later can mean rewriting the entire agent as a LangGraph. If you know the requirements include human-in-the-loop or conditional branching, start with LangGraph. The SDK's simplicity becomes a ceiling — you'll hit it mid-project and face a rewrite. LangGraph's complexity is front-loaded; the SDK's complexity is back-loaded."

### Evaluation Criteria

| Signal | Look For |
|--------|----------|
| Clear decision criteria | Names specific conditions (not just "it depends") |
| Honest tradeoffs | Acknowledge LangGraph's higher ops burden |
| Migration awareness | Understands the cost of starting with the wrong framework |
| Specific examples | Uses concrete project types, not abstractions |

---

## Question 4: The Protocol Purist — MCP Integration Architecture

> *"Your organization has 10 internal APIs. You want any agent framework to be able to call any API. Design the integration layer using MCP. How does this compare to building custom tool wrappers per framework? What are the failure modes of MCP as a universal tool layer?"*

### Model Answer

"I'd build one MCP server that acts as an API gateway for all 10 internal services. Here is the design:

**Architecture:**

```
[Agent Framework] ──MCP client──> [MCP Server]
                                       │
                          ┌────────────┼────────────┐
                          ▼            ▼            ▼
                     [CRM API]   [Billing API]   [Inventory API]
```

The MCP server exposes each API as one or more tools. For example, the CRM becomes `get_customer`, `update_customer`, `search_accounts`. Each tool maps to an internal REST endpoint.

**Authentication:** The MCP server uses OAuth2 client credentials to authenticate with each internal API. The agent never sees the API credentials — the MCP server handles auth centrally.

**Rate limiting:** A token bucket per API. If the CRM API allows 100 req/min, the MCP server enforces that across all agents.

**Error mapping:** Internal API errors are mapped to MCP error codes:
- 4xx → MCP `invalid_request` with the original status and message
- 5xx → MCP `internal_error` with a retry hint
- Timeout → MCP `timeout` with the configured threshold

**Vs custom wrappers:** Building custom tool wrappers per framework means re-implementing auth, error handling, and rate limiting in every framework. With 3 frameworks and 10 APIs, that's 30 integrations to maintain. MCP reduces it to 1 server + 1 thin client per framework.

**Failure modes of MCP:**

1. **MCP server as SPOF** — if the MCP server is down, all agents lose tool access. Mitigation: deploy with redundancy, use circuit breakers.
2. **Tool discovery latency** — with 30+ tools, the agent might struggle to select the right one. Mitigation: namespace tools by domain (`crm_get_customer`, `billing_create_invoice`).
3. **MCP protocol overhead** — every tool call goes through JSON serialization, MCP framing, and transport. For high-frequency, low-latency calls, direct function calls outperform MCP.
4. **Version skew** — if the MCP server updates a tool signature, all agents break simultaneously. Mitigation: versioned tools (`get_customer_v1`, `get_customer_v2`) during migration."

### Follow-Up

> *"When would MCP not be the right choice?"*

"When the latency overhead of the protocol matters — MCP adds ~5-10ms per call. For a single tool in a single framework, a direct function call is simpler and faster. Also when the tool is tightly coupled to the agent's logic — if a tool is only ever used by one agent in one framework, don't pay the abstraction cost."

### Evaluation Criteria

| Signal | Look For |
|--------|----------|
| Clear architecture diagram | Describes the host→client→server→API flow |
| Centralized concern | Auth, rate limiting, error mapping live in the MCP server |
| Failure mode depth | Names 3+ failure modes with mitigations |
| Honest limitation | Acknowledges when MCP is not the right choice |

---

## Question 5: The Product-Driven Manager — CrewAI vs LangGraph

> *"We have a sales workflow: Research a lead, write a personalized outreach email, schedule a meeting. I need 3 agents working together. Design this in CrewAI — what roles, what tasks, what process flow? And then tell me: why wouldn't I just use LangGraph for this? What's CrewAI's actual advantage?"*

### Model Answer

**CrewAI design:**

```python
researcher = Agent(
    role="Lead Researcher",
    goal="Research the lead thoroughly",
    backstory="Expert B2B researcher with access to LinkedIn and Crunchbase",
    tools=[linkedin_search, company_lookup, news_search]
)

writer = Agent(
    role="Outreach Writer",
    goal="Write a personalized email",
    backstory="Expert sales copywriter",
    tools=[email_template_tool, tone_analyzer]
)

scheduler = Agent(
    role="Scheduler",
    goal="Schedule a meeting with the lead",
    backstory="Expert calendar coordinator",
    tools=[calendar_api, availability_checker]
)

research_task = Task(
    description="Research {lead_name} at {company}. "
                "Find recent news, role, responsibilities.",
    expected_output="Structured lead profile with 3-5 key insights",
    agent=researcher
)

write_task = Task(
    description="Write a personalized outreach email using the research",
    expected_output="Email draft with subject line and body",
    agent=writer
)

schedule_task = Task(
    description="Check calendar and suggest 3 meeting times",
    expected_output="Calendar invite with 3 time options",
    agent=scheduler
)

crew = Crew(
    agents=[researcher, writer, scheduler],
    tasks=[research_task, write_task, schedule_task],
    process=Process.sequential
)
```

**Why not LangGraph?** LangGraph *can* do this, but it requires defining a state schema, writing a state graph with explicit nodes and edges, and handling data passing between nodes. For a simple linear pipeline like this — research → write → schedule — that's over-engineering.

**CrewAI's actual advantage** is twofold:

1. **Role-based abstraction** — agents are defined by persona, not by graph position. This maps to how domain experts think: "I need a researcher, a writer, and a scheduler." The code reads like the business process.

2. **Development speed** — I built this in 15 minutes. A LangGraph equivalent would take 45 minutes (state schema, node functions, graph wiring, data flow). CrewAI trades fine-grained control for velocity.

However, the tradeoff appears when the workflow needs branching. If the researcher finds the lead is not a fit, the writer task should be skipped. CrewAI's sequential process cannot do this. LangGraph's conditional edges handle it naturally.

**Decision rule:** If the multi-agent workflow is a pipeline with clear role boundaries and no branching, CrewAI. If agents need to share state, route conditionally, or loop, LangGraph."

### Follow-Up

> *"How would you handle the 'skip writer if lead not a fit' case in CrewAI?"*

"I'd split the crew into two phases: research crew and outreach crew. Run Phase 1. If the result is 'fit', run Phase 2. This works but loses CrewAI's single-crew orchestration. Alternatively, the researcher could return a structured output with a 'should_proceed' flag, and an orchestrator script outside CrewAI decides on the next step."

### Evaluation Criteria

| Signal | Look For |
|--------|----------|
| Role-based design | Each agent has a clear, distinct role with matching tools |
| Honest comparison | Acknowledges what LangGraph does better (branching, state) |
| Speed claim is specific | "15 min vs 45 min" — concrete, not abstract |
| Workaround awareness | Knows CrewAI's limits and has mitigation strategies |

---

## Scoring Your Mock

| Score | Meaning |
|-------|---------|
| 5/5 | Ready for the interview. You reason fluidly across frameworks. |
| 3-4/5 | Almost there. Review the axes where you lost points. |
| 1-2/5 | Revisit the decision matrix post (s07e01) and the individual framework series. |

The goal is not memorization — it's pattern recognition. Each question tests your ability to map a business requirement to a technical architecture decision. A Lead AI Engineer is not the person who knows one framework deeply. They are the person who looks at a problem and says: *this is an orchestrator-worker problem*, or *this needs a state machine*, or *this is simple enough for a single agent loop*.

---

## Closing Takeaway

Mock interviews expose the gaps between knowing and explaining. Run through these five questions out loud, ideally with a timer. If you stumble on a question, go back to the relevant series post and re-read the comparative framing.

In the final post of this series, we bring everything together: a full decision narrative for an FTSE 100 hyper-automation initiative, choosing frameworks from zero to production.

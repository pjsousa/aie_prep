# Production-Grade — Health Claims Processing System — Exercise 3 (Progression 2)

## Objective

Synthesise everything from both progressions into a framework decision matrix, unified enterprise architecture blueprint, and mock interview preparation. By the end, you will be able to articulate — under pressure — which agent framework to use for which claim processing scenario, how all four frameworks (LangGraph, OpenAI SDK, CrewAI, MCP) coexist in one platform, and how to defend that architecture in a Lead AI Engineer interview at an FTSE 100 enterprise.

## Background & Motivation

Exercise 1 gave you LangGraph with MCP, state machines, checkpointing, and LangSmith observability. Exercise 2 gave you the OpenAI Agents SDK (handoffs, guardrails, tool calling) and CrewAI (role-based crews, sequential/hierarchical process flows). You now have hands-on exposure to three agent frameworks plus the MCP protocol.

But a Lead AI Engineer is not hired to write agent code — they are hired to make framework decisions that save the company millions in operational cost and rework. The ability to compare frameworks across objective axes, map business requirements to architectural choices, and defend those choices against a skeptical architect is the difference between a senior IC and a staff+ leader.

This exercise bridges from "I can build agents" to "I can design the agent platform." It draws directly on the synthesis posts in `posts/series-7-tradeoff-synthesis/`, the comparative analyses in `posts/series-5-openai-agents-sdk/s05e07-langgraph-vs-openai-agents-sdk.md` and `posts/series-6-crewai/s06e06-crewai-vs-langgraph-tradeoffs-and-decision-criteria.md`, and the MCP architecture posts in `posts/series-2-mcp/s02e07-mcp-universal-service-layer.md` and `posts/series-2-mcp/s02e08-mcp-vs-function-calling-vs-plugins.md`.

## System Specification

Not a code build — this is a research, analysis, and articulation exercise. Your output is:

1. A completed decision matrix (filled in, not blank)
2. Scenario-based framework recommendations for 4 claim types
3. A text-based architectural diagram showing all 4 frameworks coexisting
4. Talking points for the 8 grilling questions below
5. A self-mock interview log (can be notes, not a recording)

## Step-by-Step Exercise Guide

### 1. Build the 5-Axis Decision Matrix

Read `posts/series-7-tradeoff-synthesis/s07e01-framework-decision-matrix.md` and `posts/series-6-crewai/s06e06-crewai-vs-langgraph-tradeoffs-and-decision-criteria.md`.

For each framework (LangGraph, OpenAI Agents SDK, CrewAI), document where it falls on these 5 axes in the context of health claims processing:

- **State management complexity** — How does the framework handle multi-turn state? Explicit typed schema? Implicit conversation history? Crew-level output passing? What does this mean for a claim that needs to persist across 3 human approvals over 48 hours?
- **Complexity ceiling** — When does this framework start fighting you? At what point in a claims workflow (e.g., adding a revision loop, adding parallel investigations, adding sub-claims) do you hit a wall?
- **Observability depth** — Can you trace a single claim across every node? Can you evaluate decision quality systematically? Do you need LangSmith or can you get by with built-in tracing / callbacks?
- **Production readiness** — Deployment surface, state persistence, pause/resume, error recovery, scaling model. How many moving parts do you need to operate in production?
- **MCP support / external tool integration** — How naturally does the framework consume MCP tools? Can you swap an MCP tool without code changes? How does the tool-calling lifecycle compare?

**Guiding questions for each axis:**

- **State management:** For a claim that requires fraud check, then human review, then a potential revision loop capped at 3 attempts, then final approval — which framework's state model makes this easiest to implement and debug? Which framework's state model would force you into workarounds?
- **Complexity ceiling:** Imagine the business adds a requirement: "If the claim involves a new policy type (less than 6 months old), route to underwriting for a manual pricing check before adjudication." Which framework absorbs this change as a config change? Which requires a rewrite?
- **Observability:** The compliance team asks: "Prove that no claim >$50k was auto-approved without a human seeing it." Which framework lets you answer this with a dashboard? Which requires grepping logs?
- **Production readiness:** The platform must handle 1,000 claims/hour. Which framework's operational burden scales linearly? Which has hidden scaling costs (e.g., graph compilation time, checkpointer throughput)?
- **MCP support:** Your team builds 15 internal API tools. 3 frameworks need to consume them. How many lines of integration code per framework? Which framework gives you the most control over retry, auth, and error mapping?

### 2. Map Each Claim Type to the Optimal Framework

Read `posts/series-7-tradeoff-synthesis/s07e03-zero-to-production-framework-choice.md`, specifically the decision flowchart in Part 4.

For each of these 4 scenarios, write a 1-paragraph recommendation with explicit reasoning:

**Scenario A — Simple claim auto-approval:**
- Input: A claim for <$500, standard dental procedure, no flags
- Requirements: 2 tool calls (verify member status, check procedure code), no human approval, no branching, stateless
- Which framework? Why not the other two?

**Scenario B — Complex multi-step adjudication with human reviews:**
- Input: A claim for $45k, surgical procedure, patient has 3 comorbidities, policy has a 6-month waiting clause
- Requirements: Conditional branching (check waiting period — if violated, route to exception review), parallel investigation (medical records + policy research), dual human approval gates (clinical reviewer + claims manager), revision loop (rejected -> revise -> resubmit, max 2 rounds), full audit trail
- Which framework? Why not the other two?

**Scenario C — Rapid multi-agent prototyping (new claim type):**
- Input: The business launches a new "telehealth" product. No established process. You need to experiment with 3 agents (triage, eligibility checker, payment calculator) in different topologies
- Requirements: Fast iteration, role-based agent definitions, ability to swap process flow (sequential vs. hierarchical) without code changes, quick demo to stakeholders
- Which framework? Why not the other two?

**Scenario D — Universal tool layer connecting 10 internal APIs:**
- Input: Claims processing needs to pull from CRM, billing, provider directory, policy admin, fraud database, document store, lab results, pharmacy, prior auth, and member portal APIs
- Requirements: Single integration point consumed by all frameworks, centralized auth and rate limiting, framework-agnostic tool definitions
- Which approach (not framework — this is about the integration protocol)? Reference `posts/series-2-mcp/s02e07-mcp-universal-service-layer.md` and `posts/series-2-mcp/s02e08-mcp-vs-function-calling-vs-plugins.md` in your reasoning.

### 3. Draw the Unified Enterprise Architecture

Read `posts/series-7-tradeoff-synthesis/s07e03-zero-to-production-framework-choice.md` Part 3 (Enterprise Architecture) and Part 4 (Decision Flowchart).

Create a text-based architectural diagram showing how all 4 technologies coexist in a single health claims processing platform:

- **API Gateway** as the entry point for claims
- **OpenAI SDK** service hosting 3-4 simple stateless agents (auto-approval, status check, form fill)
- **LangGraph** service hosting 2-3 complex stateful workflows (adjudication with human review, fraud investigation, appeals processing)
- **CrewAI** service hosting 1-2 pipeline crews (provider onboarding, claim triage pipeline)
- **MCP Server** as the universal tool layer connecting to 10 internal APIs
- **Observability layer:** LangSmith for LangGraph traces + evaluation, built-in tracing for SDK agents, custom callbacks for CrewAI crews
- **Persistence layer:** PostgreSQL for LangGraph checkpointing, application DB for claim records, audit log store

Include in the diagram: how a single claim flows through the system, how tool calls are routed through MCP, and where human reviewers interact.

**Guiding questions:**
- If a claim starts in the OpenAI SDK agent but gets flagged for complexity, how does it get routed to the LangGraph service? Is that an API gateway routing decision or does the SDK agent make a handoff call?
- Where does the human reviewer UI sit in this architecture? Does it talk to LangGraph's interrupt/resume API directly, or through a separate orchestration layer?
- How do you handle cross-cutting concerns (auth, rate limiting, audit logging) without duplicating them in each framework service?

### 4. Write Talking Points for the 8 Grilling Questions

Read `posts/series-7-tradeoff-synthesis/s07e02-mock-interview-agent-architecture.md` and `artifacts/coach-assessment.md` section 3.2.

For each question below, write 3-5 sentences that demonstrate:
- Clear decision criteria (not "it depends" without specifics)
- Awareness of tradeoffs (both sides of the argument)
- Production experience (you've thought about ops, not just code)
- Framework-agnostic thinking (you choose the tool for the job, not the job for the tool)

#### Question 1: "You've built this in LangGraph. Why not just use CrewAI?"

Reference `posts/series-6-crewai/s06e06-crewai-vs-langgraph-tradeoffs-and-decision-criteria.md`.

**Framework for answering:**
- Acknowledge where CrewAI is stronger (role-based speed, business-readable code)
- Identify the specific requirement that makes LangGraph the right choice (conditional branching, shared state, revision loops)
- Use a concrete claims example: "If the workflow was research -> draft -> send with no branching, CrewAI would be faster. But our adjudication has a revision loop conditional on human feedback — that's a state machine, not a pipeline."
- Mention the tradeoff explicitly: "CrewAI trades control for speed. For this workflow, control wins."

#### Question 2: "When would you choose the OpenAI SDK over LangGraph?"

Reference `posts/series-5-openai-agents-sdk/s05e07-langgraph-vs-openai-agents-sdk.md`.

**Framework for answering:**
- Define the decision boundary: "I use the SDK when three conditions hold: simple control flow, no human-in-the-loop, and small team fast iteration."
- Give a specific claims example: "Auto-approving a <$500 dental claim with 2 tool calls — the SDK does this in 15 lines of code. LangGraph would require a state schema, graph compilation, and a checkpointer for zero benefit."
- Acknowledge the migration risk: "The SDK's simplicity is also its ceiling. If the requirements evolve to include human review or conditional branching, you rewrite as a LangGraph. That's a deliberate tradeoff I flag in the architecture review."

#### Question 3: "How does MCP change your architecture decisions?"

Reference `posts/series-2-mcp/s02e07-mcp-universal-service-layer.md` and `posts/series-2-mcp/s02e08-mcp-vs-function-calling-vs-plugins.md`.

**Framework for answering:**
- Start with the "before" picture: "Without MCP, every framework hard-codes its own tool wrappers. 3 frameworks x 10 APIs = 30 integrations to maintain."
- Describe the MCP architecture: "One MCP server exposes all 10 internal APIs as tools. Each framework connects via a 20-line adapter. Auth, rate limiting, error mapping — all centralized in the MCP server."
- Name the concrete win: "When the CRM API changes its contract, I change one MCP server, not 3 framework integrations. That's the difference between a 1-hour deploy and a 3-day coordination exercise."
- Acknowledge the failure modes (from `posts/series-2-mcp/s02e09-failure-modes-mcp.md`): SPOF risk, latency overhead, tool discovery at scale.

#### Question 4: "Your system has 4 frameworks — isn't that over-engineering?"

**Framework for answering:**
- Reframe the premise: "One framework for everything is under-engineering. It forces every workflow into the same abstraction, which means you either outgrow it (rewrite) or compromise on requirements (poor outcomes)."
- Use the claims portfolio: "We have workflows ranging from a 2-tool auto-approval to a 12-node adjudication with dual human approval gates. No single framework excels at both ends of that spectrum."
- Quantify the cost of uniformity: "If we forced everything through LangGraph, the simple auto-approvals would carry 10x the operational overhead they need. If we forced everything through the SDK, the complex workflows would require extensive workarounds or a mid-project rewrite."
- Show the unifying layer: "The 4 frameworks share one MCP server, one observability strategy, and one deployment platform. The diversity is in the agent orchestration layer — not the infrastructure."

#### Question 5: "How do you handle a new claim type that doesn't fit your existing agent topology?"

**Framework for answering:**
- Describe the decision process: "I run it through the decision flowchart from `posts/series-7-tradeoff-synthesis/s07e03-zero-to-production-framework-choice.md` Part 4: does it need human approval? Conditional branching? Distinct role boundaries?"
- Give the fallback: "If it doesn't clearly fit any existing pattern, LangGraph is the catch-all. Its complexity ceiling is high enough that I can model any workflow, and I can refactor to a simpler framework later if the pattern stabilises."
- Mention the operational cost: "I don't add a new framework service lightly — each one has operational overhead. But the marginal cost of adding a new agent to an existing framework service is near zero."

#### Question 6: "Walk me through your decision process for choosing an agent framework."

**Framework for answering:**
- Use a structured mental model. Start with 3 questions: (1) Does this need human-in-the-loop? (2) Is there conditional branching or loops? (3) Are there distinct role boundaries?
- Walk through the decision tree: "Human approval + branching -> LangGraph. Single agent + simple tools -> OpenAI SDK. Role-based pipeline + no branching -> CrewAI."
- Show you consider migration cost: "I also look at the likely evolution of the workflow. If it starts simple but will likely add complexity, I bias toward LangGraph to avoid a rewrite."
- Mention the operational context: "Team skill matters too. If my team knows the SDK well and the workflow fits, I won't force LangGraph just for ideological purity. But I document the ceiling."

#### Question 7: "What's the operational cost of maintaining 4 different frameworks?"

**Framework for answering:**
- Be honest: "It's higher than maintaining 1. Each framework has its own deployment model, observability setup, and team learning curve."
- Break it down: "The cost is front-loaded: building the MCP server, setting up the deployment templates, writing the runbooks. Once that's done, the marginal cost of adding an agent to an existing framework is near zero."
- Show the tradeoff calculation: "The operational cost of 4 frameworks is X. The cost of forcing 20 workflows into 1 framework is Y (rewrites, workarounds, missed requirements). I've calculated that Y > X for our workload portfolio."
- Mention the risk: "The risk is team fragmentation — each framework becomes a silo. I mitigate this by rotating engineers across frameworks and maintaining shared runbooks in a single operations repo."

#### Question 8: "How would you convince a skeptical architect to adopt this approach?"

**Framework for answering:**
- Acknowledge the skepticism: "A multi-framework architecture sounds complex because it is complex. The question is whether it's more complex than the alternative."
- Use a concrete analogy: "We don't ask 'why does your microservice architecture use both REST and Kafka?' We choose the communication pattern per service. Same idea here: each workflow gets the agent pattern that fits."
- Lead with the unifying layer: "The key insight is that all 4 frameworks share an MCP server, one observability platform, and one deployment pipeline. The diversity is surface-level — the infrastructure is unified."
- Close with a concrete ask: "Let me prove it with one workflow. Pick the most complex claim in our pipeline. I'll model it in LangGraph. Then pick the simplest — I'll build it in the SDK. Then compare the code, the ops burden, and the time-to-delivery. The numbers will speak for themselves."

### 5. Run a Self-Mock Interview

Read `posts/series-7-tradeoff-synthesis/s07e02-mock-interview-agent-architecture.md` and the coach's assessment in `artifacts/coach-assessment.md` (section 3.3, "Mock Interview").

Pick 2 of the 5 mock interview scenarios from the blog post or 2 of the 8 grilling questions above, and answer them:

1. Set a 15-minute timer per question
2. Answer out loud (or type your answer without editing)
3. Review your answer against the provided answer framework
4. Score yourself on clarity, specificity, and tradeoff awareness

Document your scored answers and identify which axis you need to improve.

## Decision Matrix Template

Below is a guided matrix for you to fill in. Complete it with Health Claims Processing-specific evaluations:

| Framework | State Management | Complexity Ceiling | Observability | Production Readiness | MCP Support |
|-----------|-----------------|-------------------|---------------|---------------------|-------------|
| **LangGraph** | (fill: explicit StateGraph with TypedDict. Full control over multi-turn state. Best for claims with approval gates and revision loops.) | (fill: arbitrary graphs — cycles, parallel forks, subgraphs. Absorbs new requirements like "route new policy types to underwriting" as a conditional edge change.) | (fill: +LangSmith: full eval stack, custom evaluators, A/B comparison, per-node traces. Can prove compliance with a dashboard.) | (fill: highest ops burden — needs checkpointer backend, graph compilation, thread management. But enables pause/resume, replay, human-in-the-loop.) | (fill: full control over tool lifecycle. MCP tools wire into ToolNode with custom error handling and retry.) |
| **OpenAI SDK** | (fill: implicit agent loop state. Simple for single-turn claims. Cannot persist state across 3 human approvals over 48 hours — no interrupt mechanism.) | (fill: DAG with handoffs. Medium ceiling. Adding a revision loop or parallel investigation would require external state management or a framework switch.) | (fill: built-in tracing. Sufficient for debugging simple agents. No evaluation framework — cannot systematically measure decision quality.) | (fill: lowest ops burden. Deploy as a FastAPI function. No checkpointer, no graph compilation. But no pause/resume — every request is a complete loop.) | (fill: clean via function_tool decorator. Each MCP tool maps to one decorated function. Less control over retry/auth than LangGraph.) |
| **CrewAI** | (fill: implicit at crew level — task outputs passed between agents. Cannot model shared mutable state. A claim needing conditional routing between tasks requires external orchestration.) | (fill: sequential or hierarchical pipelines only. No cycles, no conditional edges, no parallel forks. Adding a "skip adjudication if claim <$100" edge requires splitting into two crews.) | (fill: event callbacks. Custom but no built-in trace viewer or evaluation pipeline. You build your own observability on top of callbacks.) | (fill: fastest to prototype. Minimal deployment ceremony. But limited control over execution, no pause/resume, and implicit process flow makes production debugging harder.) | (fill: drop-in via tool list. Works as long as tool implements the interface. Less control over tool lifecycle than LangGraph or SDK.) |

## Grilling Questions & How to Answer Them

### 1. "You've built this in LangGraph. Why not just use CrewAI?"

**Answer framework:**
1. Acknowledge CrewAI's strengths first
2. Identify the specific feature that requires LangGraph
3. Use a concrete claims example
4. Name the tradeoff explicitly

**Model answer:**
"CrewAI would be my first choice if the workflow were a linear pipeline with clear role boundaries — like 'triage agent -> eligibility checker -> payment calculator' with no loops or branching. The role-based abstraction makes the code business-readable and development is fast. But our complex adjudication workflow has a revision loop: the human reviewer rejects the decision, the agent revises based on feedback, and resubmits — potentially multiple rounds. That's a state machine with conditional cycles, not a linear pipeline. CrewAI's sequential process can't model that loop without external orchestration. LangGraph's explicit state graph handles it naturally with a conditional edge from 'handle_approval' back to 'revise_draft'. The tradeoff is clear: CrewAI trades control for speed. For this workflow, control wins."

### 2. "When would you choose the OpenAI SDK over LangGraph?"

**Answer framework:**
1. Define the decision boundary with 2-3 conditions
2. Give a specific claims example
3. Acknowledge the migration risk
4. Show you've thought about the ceiling

**Model answer:**
"I use the OpenAI SDK when three conditions all hold: simple sequential control flow with no cycles, no human-in-the-loop requirement, and a small team that needs to ship fast. A concrete example is our auto-approval agent for claims under $500. It needs to verify member status and check the procedure code — two tool calls, no branching, no human approval. The SDK does this in 15 lines of code with built-in tracing. LangGraph would require defining a TypedDict state schema, building a StateGraph with nodes and edges, configuring a checkpointer — all for a workflow that runs in under 2 seconds and never pauses. That's over-engineering. But I flag the ceiling explicitly in the architecture review: if this workflow evolves to need human review or conditional branching, we'll rewrite it as a LangGraph. The SDK's simplicity is front-loaded; complexity is back-loaded."

### 3. "How does MCP change your architecture decisions?"

**Answer framework:**
1. Paint the "before" picture
2. Describe the MCP architecture briefly
3. Name the concrete operational win
4. Show awareness of failure modes

**Model answer:**
"Without MCP, every framework hard-codes its own tool wrappers. With 3 frameworks and 10 internal APIs, that's 30 integrations to maintain — each with duplicated auth logic, error handling, and rate limiting. MCP changes that by giving us a single integration point. One MCP server exposes all 10 APIs as tools, and each framework connects via a 20-line adapter. When the CRM API changes its contract, I change one MCP server — not 3 framework integrations. That's the difference between a 1-hour deploy and a 3-day coordination exercise across 3 teams. The tradeoff is that MCP adds ~5-10ms latency per tool call, the MCP server becomes a single point of failure (mitigated by redundant deployment), and tool discovery gets harder as the tool count grows past 30. But for a platform with 10+ APIs and 3+ frameworks, the abstraction pays for itself in the first contract change."

### 4. "Your system has 4 frameworks — isn't that over-engineering?"

**Answer framework:**
1. Reframe: one framework for everything is under-engineering
2. Show the portfolio range
3. Quantify the cost of uniformity
4. Point to the unifying layer

**Model answer:**
"I'd argue that one framework for everything is under-engineering for our workload portfolio. We have processes ranging from a 2-tool auto-approval that runs in 2 seconds to a 12-node adjudication workflow with dual human approval gates, revision loops, and a full audit trail. No single framework excels at both ends of that spectrum. If we forced everything through LangGraph, our simple auto-approvals would carry 10x the operational overhead — state schema, graph compilation, checkpointer — for zero benefit. If we forced everything through the SDK, our complex workflows would require extensive workarounds or a mid-project rewrite. The key is that all 4 frameworks share one MCP server for tool integration, one observability strategy, and one deployment platform. The diversity is in the agent orchestration layer — not the infrastructure. The operational cost of 4 frameworks is real, but it's lower than the cost of forcing 20 workflows into the wrong abstraction."

### 5. "How do you handle a new claim type that doesn't fit your existing agent topology?"

**Answer framework:**
1. Describe the structured decision process
2. Name the fallback framework
3. Show operational awareness

**Model answer:**
"I run every new workflow through the decision flowchart from the tradeoff synthesis post: does it need human approval? Conditional branching? Distinct role boundaries with no branching? The answers map directly to a framework. If the workflow doesn't clearly fit any existing pattern, LangGraph is the catch-all — its complexity ceiling is high enough to model any workflow I've encountered, from simple chains to nested sub-graphs with parallel forks. I start there and refactor to a simpler framework later if the pattern stabilises and the operational cost of LangGraph isn't justified. The key operational rule is: I don't add a new framework service lightly. Each one has a deployment template, observability setup, and runbook. But the marginal cost of adding a new agent to an existing framework service — a new LangGraph node, a new SDK agent endpoint, a new CrewAI crew — is near zero once the service infrastructure is in place."

### 6. "Walk me through your decision process for choosing an agent framework."

**Answer framework:**
1. Use a structured 3-question mental model
2. Walk through the decision tree
3. Show migration cost awareness
4. Include team context

**Model answer:**
"I use a three-question mental model. First: does the workflow need human-in-the-loop or state persistence across multiple interactions? If yes, that points toward LangGraph because its interrupt/resume pattern is native. Second: is there conditional branching, cycles, or parallel execution? If yes, again LangGraph — the explicit state graph makes these patterns testable. If no to both, third question: does the workflow involve multiple distinct roles with clear boundaries? If it's a pipeline like triage -> eligibility -> payment with no branching, CrewAI gives me the fastest path to a working system with business-readable code. If it's a single agent with 1-5 tools and no branching, the OpenAI SDK gives me minimum viable abstraction. I also look forward: if this workflow is likely to evolve toward complexity (e.g., starting simple but will likely add human review next quarter), I bias toward LangGraph to avoid a mid-project rewrite. And team context matters — if my team knows the SDK well and the workflow fits, I won't force LangGraph. But I document the ceiling explicitly in the architecture decision record."

### 7. "What's the operational cost of maintaining 4 different frameworks?"

**Answer framework:**
1. Acknowledge the cost honestly
2. Break down front-loaded vs. recurring cost
3. Compare against the cost of uniformity
4. Name the mitigation strategy

**Model answer:**
"The operational cost is higher than maintaining 1 framework — I won't pretend otherwise. Each framework has its own deployment model, observability configuration, team learning curve, and upgrade cadence. But the cost structure matters: it's front-loaded. Building the MCP server, setting up the deployment templates, writing the runbooks, and training the team on all 4 frameworks is a significant upfront investment. Once that's done, the marginal cost of adding an agent to an existing framework service is near zero. The real question is: compared to what? The cost of forcing 20 workflows into 1 framework manifests as rewrites when workflows outgrow the framework's ceiling, workarounds that increase complexity faster than the framework itself, and missed requirements because 'the framework doesn't support that pattern.' I've calculated that for our workload portfolio, the total cost of 4 frameworks over 3 years is lower than the cost of 1 framework with 3 major rewrites. The risk I mitigate is team fragmentation — I rotate engineers across frameworks and maintain shared runbooks in a single operations repository."

### 8. "How would you convince a skeptical architect to adopt this approach?"

**Answer framework:**
1. Validate their skepticism
2. Use an analogy they already accept
3. Lead with the unifying layer
4. Close with a concrete proof

**Model answer:**
"I'd start by validating the skepticism: a multi-framework approach sounds like unnecessary complexity, and in many organisations it would be. But I'd draw an analogy they already accept: we don't ask 'why does your microservice architecture use both REST for synchronous queries and Kafka for event streams?' We choose the communication pattern per use case. Same principle here — each workflow gets the agent pattern that fits its complexity profile. The key insight is that all 4 frameworks share one MCP server for tool integration, one observability platform, and one deployment pipeline. The diversity is in the orchestration layer only — the infrastructure is unified. Here's my concrete proposal: pick the most complex workflow in our pipeline — the one with the most conditional branching and human approvals. I'll model it in LangGraph. Then pick the simplest — a 2-tool lookup. I'll build it in the SDK. We compare code size, time-to-delivery, and operational burden side by side. If the multi-framework approach doesn't clearly win on both workflows, we go with a single framework. But I'm confident the numbers will speak for themselves."

## Success Criteria

1. **Completed decision matrix** — All 5 axes filled in for all 3 frameworks, with Health Claims Processing-specific examples (not generic statements). Each cell contains at least 2 sentences of evaluation.
2. **Scenario recommendations documented** — 4 scenario paragraphs written, each with a clear framework choice, explicit reasoning for why the other two were rejected, and a reference to the relevant blog post.
3. **Architectural diagram drafted** — A text-based diagram showing API Gateway, 3 framework services, MCP server, observability layer, and persistence layer. Includes claim flow path and human reviewer interaction points.
4. **8 grilling questions answered** — Each answer follows the framework provided and demonstrates decision criteria, tradeoff awareness, production experience, and framework-agnostic thinking.
5. **Self-mock interview completed** — At least 2 questions answered out loud or in writing under a 15-minute timer, scored against the provided answer framework. Improvement areas documented.

## What a Lead AI Engineer Would Probe

### Organisational Adoption
- **Team skill requirements:** "You have 4 frameworks. How do you staff a team that can maintain all of them? What's the learning curve for a new engineer?" — The answer is not "everyone knows everything" but "each engineer owns 1-2 frameworks, the architecture decision record guides framework selection, and the MCP server means the tool layer is shared regardless of framework expertise."
- **Migration paths:** "What happens when a framework goes out of fashion or gets deprecated?" — LangGraph could be absorbed into LangChain's broader ecosystem. The OpenAI SDK is tied to OpenAI's roadmap. CrewAI is the most niche. Mitigation: MCP decouples tools from frameworks, so migrating a workflow from CrewAI to LangGraph means rewriting the orchestration layer only — the tools stay the same.
- **Vendor lock-in:** "By using 3 different frameworks, aren't you just multiplying your vendor dependencies?" — Counter-argument: using 1 framework creates single-vendor lock-in. Diversifying across 3 frameworks with a shared tool protocol (MCP) means no single framework change requires a platform-wide rewrite. The MCP server is the only true shared dependency.
- **Total cost of ownership:** "Beyond license costs, what's the real TCO of this architecture?" — Factor in: training/time-to-productivity per framework, incident response complexity (which framework failed?), upgrade/testing burden per framework, and the cognitive load of context-switching. These are real costs. The counter is the TCO of the alternative: workflow-specific workarounds in a misfit framework, lost productivity from fighting framework ceilings, and rewrite costs when requirements outgrow the framework.

### Deeper Tradeoffs
- **When to say no to a framework:** "You're proficient in LangGraph. When would you tell your team not to use it?" — When the workflow is a simple stateless lookup. When the team has no LangGraph experience and the deadline is next week. When the operational budget can't support a PostgreSQL checkpointer.
- **Framework retirement criteria:** "How do you decide to remove a framework from the platform?" — Adoption threshold: fewer than 2 active workflows using it for 2 consecutive quarters. Maintenance cost exceeds value. A framework upgrade breaks compatibility and migration cost is lower than upgrade cost.
- **Observability uniformity:** "Three frameworks, three observability approaches. How do you get a single view across all of them?" — Use a correlation ID passed through every framework's tracing. LangSmith traces get the claim ID as metadata. SDK traces get it as a run name prefix. CrewAI callbacks log it on every event. The log aggregator (Splunk/ELK) joins on the correlation ID. The single source of truth is the claim record in the application DB, which stores the trace IDs for each framework service that touched it.
- **Disaster recovery:** "Your LangGraph service goes down mid-claim. What happens to the claim?" — The checkpointer persists state in PostgreSQL. When the service restarts, it resumes from the last checkpoint. The claim's `thread_id` maps to the checkpoint. For the SDK and CrewAI services, which are stateless, the claim is retried from the API gateway level with idempotency keys.

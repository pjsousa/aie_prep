# Optimization — Health Claims Processing System — Exercise 2 (Progression 2)

## Objective

Refactor the single-agent handoff pipeline from Exercise 1 (OpenAI Agents SDK) into a CrewAI multi-agent crew with role-based agents, structured tasks, and event-driven monitoring. By the end of this exercise you will have a working CrewAI crew — Claims Intake, Fraud Analyst, Adjudicator, Compliance Auditor — that processes health claims through a defined process flow, with explicit tool attachments and callback-based observability.

You will learn how CrewAI's anthropomorphic agent model compares with LangGraph's state-graph approach (Progression 1, Exercise 3) and the SDK's handoff pattern (Exercise 1). The exercise is deliberately specification-only — no solution code — so you focus on architectural decisions rather than implementation mechanics.

## Background & Motivation

Exercise 1 gave you a single-agent system using OpenAI Agents SDK with handoffs: the intake agent hands off to the fraud agent, which hands off to the adjudicator, which hands off to the compliance auditor. This works, but it has architectural limitations that become visible at FTSE 100 scale:

- **Implicit orchestration** — Handoffs encode workflow logic inside agent code. The pipeline is not inspectable or declarative. A new team member cannot open one file and see the full workflow topology.
- **No role isolation** — Each agent is a variation on the same `Agent` class with a system prompt. There is no structural enforcement of role boundaries. Two agents can drift into each other's responsibilities.
- **No task abstraction** — The output format between handoffs is whatever the previous agent produces. There is no `expected_output` contract, so downstream agents receive unpredictable formats.
- **No built-in process model** — The SDK's runner executes handoffs linearly. There is no native concept of sequential vs. hierarchical execution, no manager agent, no parallel fan-out.

CrewAI addresses each of these with its three-primitive model: Agent (role, goal, backstory), Task (description, expected_output, context), and Process (sequential or hierarchical). The framework infers the execution graph from task dependencies, making the workflow explicit and inspectable.

Progression 1, Exercise 3 (LangGraph) solved similar problems with a fundamentally different model — StateGraph with typed state schemas, conditional edges, checkpointing, and human-in-the-loop interrupts. This exercise asks you to implement the same claims domain in CrewAI and evaluate the tradeoffs.

## System Specification

### Functional Requirements

1. A **Claims Intake Agent** receives a raw claim (claim ID, patient ID, provider, service code, amount, description) and produces a validated, structured intake record.
2. A **Fraud Analyst Agent** reviews the intake record, queries a fraud scoring tool, and produces a fraud risk assessment (score 0.0–1.0, indicator list, recommended action).
3. An **Adjudicator Agent** takes the intake record + fraud assessment, applies policy rules via a policy lookup tool, and produces an adjudication decision (approve, reject, flag_for_review) with a rationale.
4. A **Compliance Auditor Agent** reviews the full claim package (intake + fraud + adjudication), checks regulatory compliance via a compliance rules tool, and produces a compliance sign-off or a rejection with cited violations.
5. Each agent must have a distinct role, goal, and backstory that is non-overlapping with the others.
6. Each task must have a `description` and `expected_output` — no task should lack either field.
7. Tool execution must be attached to the correct agent — no agent should carry tools it does not need.
8. The crew must support at least batch processing mode (process multiple claims via `kickoff` in a loop or async gather).
9. Callbacks must log per-step and per-task events to stdout in structured JSON format.

### Non-Functional Requirements

| Attribute | Target |
|-----------|--------|
| Agent count | 4 (Intake, Fraud, Adjudicator, Compliance) |
| Task count | 4 (one per agent, sequential dependency chain) |
| Process model | Sequential (justification required in Step 3) |
| Observability | Step-level + task-level callbacks emitting structured JSON |
| Per-agent timeout | `max_execution_time=30` seconds |
| Per-task retry limit | `max_retry_limit=2` |
| Model | `gpt-4o` or `ollama` equivalent (same as Exercise 1) |
| Input contract | Same claim data model from Exercise 1 |
| Output contract | `CrewOutput` with per-task results accessible programmatically |

### Constraints

- Single Python process — no external message queue, no container orchestration.
- All data in-memory for this exercise (same ClaimStore pattern from Exercise 1).
- The crew definition (agents, tasks, process) must be in a single `crew.py` file that can be run with `python crew.py`.
- Tool implementations are stubs or thin wrappers around LLM calls — no real database connections required.
- The solution must not use LangGraph, OpenAI Agents SDK, or any other orchestration framework — this exercise is CrewAI-only.
- All blog posts listed in the guide must be read before the corresponding step is implemented.

## Step-by-Step Exercise Guide

### Step 1: Define 4 Agents with Roles, Goals, Backstories

**What to do:** Read `posts/series-6-crewai/s06e01-crewai-101-agents-with-roles-goals-backstories.md`. Define four `Agent` instances — one for each claims processing role.

**Concepts to study:**
- The relationship between `role`, `goal`, and `backstory` — how CrewAI composes them into a system prompt.
- `allow_delegation` flag and when it applies (only in hierarchical process).
- `verbose=True` during development, `verbose=False` in "production".
- `llm` override per agent — consider different temperatures for compliance (low temp) vs. intake (moderate temp).
- `memory=True` if agents need cross-task recall.

**Scaffolding hints (conceptual, not code):**

```
Claims Intake Agent:
  role: "Claims Intake Specialist"
  goal: "Validate and structure incoming health claims"
  backstory: Include specifics: 10 years experience, works in high-volume environment,
             meticulous about data completeness, flags missing fields immediately.
  tools: [claims_db_tool]
  llm: moderate temperature (0.3)

Fraud Analyst Agent:
  role: "Senior Fraud Analyst"
  goal: "Detect fraudulent patterns in health claims before payment"
  backstory: Former insurance investigator, expert in provider billing patterns,
             suspicious of statistical outliers, documents every indicator.
  tools: [fraud_scoring_tool]
  llm: low temperature (0.1)

Adjudicator Agent:
  role: "Claims Adjudicator"
  goal: "Approve, reject, or flag claims based on policy rules and fraud risk"
  backstory: Seasoned claims adjuster with deep knowledge of CPT codes, medical
             necessity criteria, and payer-specific coverage rules.
  tools: [policy_lookup_tool]
  llm: low temperature (0.1)

Compliance Auditor Agent:
  role: "Compliance Auditor"
  goal: "Ensure every adjudicated claim meets regulatory standards"
  backstory: Former healthcare regulator, expert in HIPAA, GDPR, and local
             insurance law. Never signs off without verifying every clause.
  tools: [compliance_rules_tool]
  llm: lowest temperature (0.05)
```

**Key decisions to make:**
- How specific should each backstory be? The blog post warns against vague backstories. Bake in personality, constraints, and domain expertise. Each backstory should be 3–5 sentences.
- Should `allow_delegation` be True or False? Review s06e01's pitfall #3: delegation only works in hierarchical process. Since we will likely choose sequential (Step 3), set it to `False`.
- Should all agents use the same LLM? Consider a cheaper/faster model for intake (simple validation) and a more capable model for adjudication (complex reasoning).

**Comparison with Progression 1's LangGraph approach:**
In LangGraph (Progression 1, Exercise 3), an "agent" is a node in a StateGraph. There is no role, goal, or backstory primitive — you write the system prompt yourself as a string. CrewAI's `Agent` class gives you a structured persona builder. The tradeoff: CrewAI makes the persona explicit and inspectable; LangGraph gives you full control over prompt construction (useful when you need dynamic system prompts based on graph state).

**Comparison with Exercise 1's SDK handoff approach:**
Exercise 1 defined agents as OpenAI Agents SDK instances with system prompts and handoff permissions. CrewAI's `Agent` class additionally enforces `role`/`goal`/`backstory` as first-class fields rather than embedding them in a free-text prompt. The SDK lets agents hand off to each other dynamically; CrewAI agents do not hand off — they pass data through tasks.

---

### Step 2: Define Tasks with Expected Outputs

**What to do:** Read `posts/series-6-crewai/s06e02-tasks-in-crewai-descriptions-and-expected-outputs.md`. Define four `Task` instances, one per agent, with explicit `description` and `expected_output` fields.

**Concepts to study:**
- The `description` field: a multi-step instruction to the agent, templated with `{variable_name}` placeholders.
- The `expected_output` field: defines quality targets used by the agent for self-evaluation and by downstream tasks.
- The `context` field: creates task dependencies. If Adjudicator needs Fraud's output, list Fraud's task in Adjudicator's `context`.
- The implicit DAG: CrewAI resolves execution order from `context` lists at kickoff time.
- The `TaskOutput` object: `output`, `raw_output`, `agent`, `used_tools`.

**Scaffolding hints:**

```
intake_task:
  description: Validate and structure claim {claim_id}. Check all required fields...
  expected_output: A structured ClaimIntakeRecord with fields: claim_id, patient_id,
                   provider, service_code, amount, description, validation_status.
  agent: intake_agent

fraud_task:
  description: Analyze the intake record for fraud indicators...
  expected_output: A FraudAssessment with: fraud_score (float 0-1), indicators (list),
                   confidence (enum: low/medium/high), recommended_action (str).
  agent: fraud_agent
  context: [intake_task]

adjudicate_task:
  description: Using the intake record and fraud assessment, determine coverage...
  expected_output: An AdjudicationDecision with: decision (approve/reject/flag),
                   rationale (str), policy_clauses_cited (list), amount_payable (float).
  agent: adjudicator_agent
  context: [intake_task, fraud_task]

compliance_task:
  description: Review the full claim package for regulatory compliance...
  expected_output: A ComplianceReport with: status (pass/fail), violations (list),
                   cited_regulations (list), auditor_notes (str).
  agent: compliance_agent
  context: [intake_task, fraud_task, adjudicate_task]
```

**Key decisions to make:**
- Should the `description` include the full context inline or rely on template variable injection from previous task outputs? CrewAI's `context` mechanism is cleaner — let the framework inject prior task outputs.
- Should the `expected_output` be a free-text description or an explicit schema description? The blog post shows free-text is standard, but for production, describe the structure precisely (e.g., "A JSON object with fields: fraud_score (float), indicators (list of strings)...").

**Comparison with Progression 1's LangGraph approach:**
LangGraph uses a typed `StateSchema` (Pydantic or TypedDict) where each field is a node's output contract. The schema is enforced at the graph level — if a node returns data that does not match the schema, Python raises a `TypeError`. CrewAI's `expected_output` is a string description, not a type. It guides the LLM but does not enforce the contract programmatically. This is a fundamental difference: LangGraph has compile-time/run-time type enforcement; CrewAI relies on prompt quality.

**Comparison with Exercise 1's SDK handoff approach:**
Exercise 1 had no `Task` primitive — the output of agent A was whatever its `run` returned, passed manually to agent B's `run`. CrewAI's `Task` formalises this contract. The `context` list makes dependencies explicit and inspectable, whereas the SDK's handoff chain is implicit in the call order.

---

### Step 3: Choose Sequential vs. Hierarchical Process

**What to do:** Read `posts/series-6-crewai/s06e03-process-flows-sequential-vs-hierarchical-crews.md`. Decide on a `Process` type for the crew and justify your choice.

**Concepts to study:**
- Sequential: tasks execute in declaration order, each agent works independently, data flows via task outputs.
- Hierarchical: a manager agent plans, assigns, reviews, and synthesises. Requires `manager_llm`.
- Cost, predictability, error recovery, and complexity ceilings for each.
- The comparison table in s06e03.

**Guiding questions:**
- Does this workflow need dynamic task assignment? A health claims pipeline is deterministic — every claim follows the same steps. This favours sequential.
- Does it need agent-to-agent communication during tasks? The fraud analyst does not need to ask the intake agent a question mid-task — they work on the same data at different stages. Favours sequential.
- Is cost a concern? Hierarchical adds 30–50% in tokens (manager overhead). Sequential is cheaper. Given the target of batch processing, sequential is more cost-efficient.
- Does output quality benefit from managerial review? In a purely automated pipeline, quality comes from well-defined tasks and expected outputs, not a manager. The Compliance Auditor already acts as a final reviewer — a hierarchical manager would be redundant.

**Expected decision:**
**Chosen process: Sequential.** Justification: the claims pipeline is a deterministic linear flow (intake → fraud → adjudicate → compliance). No agent needs to communicate with another mid-task. No dynamic task assignment is required. Sequential is cheaper, more predictable, and sufficient for this workflow. If the system later required dynamic routing (e.g., route high-value claims to a different adjudicator), hierarchical would become justified.

**Comparison with Progression 1's LangGraph approach:**
LangGraph does not have a "process" concept. Instead, you explicitly wire conditional edges between nodes. The LangGraph equivalent of sequential is a chain: `START -> node_a -> node_b -> node_c -> END`. CrewAI's sequential process is simpler to express (one line: `process=Process.sequential`) but less flexible — you cannot add conditional branches (e.g., "if fraud_score > 0.8, skip compliance"). LangGraph gives you conditional edges for that. Progression 1, Exercise 3 used exactly this pattern: a conditional edge routing high-value claims to `human_review_node`.

**Comparison with Exercise 1's SDK handoff approach:**
Exercise 1's handoff chain is conceptually sequential — agent A hands to B, B to C. But the handoff happens inside the runner loop, not as an explicit process declaration. CrewAI's `Process.sequential` makes the execution model explicit at the crew definition level, which is more maintainable and testable.

---

### Step 4: Attach Tools to Agents

**What to do:** Read `posts/series-6-crewai/s06e05-tool-integration-in-crewai.md`. Implement custom tools for claims database lookup, fraud scoring, policy lookup, and compliance rules checking. Attach each tool only to the agent that needs it.

**Concepts to study:**
- The `@tool` decorator pattern — name, description, and type-hinted function signature.
- Per-agent tool lists — each agent only sees its own tools.
- The difference between CrewAI's per-agent tool model and LangGraph's central `ToolNode`.
- Tool execution flow: LLM decides when to call a tool based on its description.
- Built-in tools from `crewai-tools` package (e.g., `PGSearchTool` for a real claims DB).
- Custom tool patterns: Pydantic-based `args_schema` for complex arguments, instrumented tools for observability.

**Scaffolding hints:**

```
claims_db_tool: Given a claim_id, returns the raw claim record from storage.
  Attach to: Claims Intake Agent

fraud_scoring_tool: Given a structured intake record, returns fraud_score + indicators.
  Attach to: Fraud Analyst Agent

policy_lookup_tool: Given a service_code and amount, returns applicable policy rules.
  Attach to: Adjudicator Agent

compliance_rules_tool: Given the full claim package, returns applicable regulations.
  Attach to: Compliance Auditor Agent
```

**Key decisions to make:**
- Should each tool be a standalone function or a class method? The blog post shows the `@tool` decorator on standalone functions — simpler. If tools share state (e.g., a cached claims DB connection), use a class.
- How detailed should each tool's description be? The blog post warns that vague descriptions cause poor tool selection by the LLM. Be specific about when and why to use it: "Use this when you need to look up the payer's coverage policy for a given CPT code and claim amount."
- Should you use the built-in `crewai-tools` package or write custom tools? For this exercise, write custom stubs — the goal is to understand the attachment pattern, not to set up a real database.

**Comparison with Progression 1's LangGraph approach:**
LangGraph uses a central `ToolNode` in the graph. All tools are registered in one place and wired via edges. CrewAI scopes tools per-agent — the LLM attached to that agent decides when to invoke them. As s06e05 explains, this means tool availability is per-agent, not per-task. LangGraph gives you conditional tool execution via explicit edges; CrewAI trusts the LLM's tool-selection ability. For a claims system, per-agent tool scoping is natural (the fraud analyst should never need to call the policy lookup tool), but you lose the ability to enforce tool-use policies programmatically.

**Comparison with Exercise 1's SDK handoff approach:**
Exercise 1 attached tools via the SDK's `tools=[]` parameter, similar to CrewAI's per-agent tool list. However, the SDK's tool model uses a single registry exposed to whatever agent is currently active in the runner loop. CrewAI's per-agent isolation prevents the compliance auditor from accidentally calling the fraud scoring tool — a subtle but important safety property.

---

### Step 5: Configure Crew Kickoff and Result Handling

**What to do:** Read `posts/series-6-crewai/s06e04-crew-kickoff-running-and-monitoring-your-crew.md`. Assemble the `Crew` with agents, tasks, and process. Implement a single-claim kickoff and a batch loop over multiple claims. Handle the `CrewOutput` result object.

**Concepts to study:**
- The `Crew` constructor: `agents`, `tasks`, `process`, `verbose`.
- `crew.kickoff(inputs={...})` — input dictionary resolves `{variable_name}` in task descriptions.
- The `CrewOutput` object: `tasks_output` (list of `TaskOutput`), `token_usage`, `raw`, `json_dict`.
- `crew.kickoff_async()` for concurrent batch processing.
- `max_execution_time` on the crew for a global timeout.
- Batch processing patterns: loop vs. `asyncio.gather`.

**Scaffolding hints:**
The structure should follow:

```
crew = Crew(
    agents=[intake_agent, fraud_agent, adjudicator_agent, compliance_agent],
    tasks=[intake_task, fraud_task, adjudicate_task, compliance_task],
    process=Process.sequential,
    verbose=True,
)
# Single claim
result = crew.kickoff(inputs={"claim_id": "CL-001", ...})
# Iterate over results
for task_output in result.tasks_output:
    print(task_output.agent, task_output.output[:100])
```

For batch mode, wrap in a loop with `crew.kickoff(inputs=claim_data)` per claim, or use async:

```
async def process_batch(claims: list[dict]):
    async with asyncio.TaskGroup() as tg:
        tasks = [tg.create_task(crew.kickoff_async(inputs=c)) for c in claims]
    return [t.result() for t in tasks]
```

**Key decisions to make:**
- Should the batch loop create a new `Crew` instance per claim or reuse one? Reuse one `Crew` instance — it is stateless between kickoffs. Creating a new instance per claim adds overhead.
- Should async batch create a new crew per task or share one? CrewAI supports concurrent kickoffs on the same crew instance, but it is safer to use `kickoff_async` with a shared instance.

**Comparison with Progression 1's LangGraph approach:**
LangGraph's equivalent of kickoff is `graph.invoke(state_dict)` — you pass the full initial state. CrewAI's `kickoff` passes only the template variables; the framework constructs the execution context internally. LangGraph requires you to define the complete state schema upfront; CrewAI infers state from task outputs. LangGraph's `invoke` returns the full final state; CrewAI's `kickoff` returns per-task outputs and token usage. The CrewAI model is simpler but gives you less visibility into intermediate state — you only see what each task explicitly outputs.

**Comparison with Exercise 1's SDK handoff approach:**
Exercise 1 used `Runner.run()` with an agent and input, which returned the final agent output directly. CrewAI's `Crew` wraps multiple agents and tasks into a single callable, returning structured per-task results. The SDK's model is simpler for single-agent flows; CrewAI's model scales to multi-agent without manual result plumbing.

---

### Step 6: Add Callbacks for Event-Based Monitoring

**What to do:** Read `posts/series-6-crewai/s06e08-crewai-callbacks-and-event-emitters.md`. Implement `step_callback` and `task_callback` functions that emit structured JSON to stdout. Optionally implement a custom `CrewEventEmitter` for finer-grained events.

**Concepts to study:**
- Three callback levels: `step_callback` (per LLM call / tool invocation), `task_callback` (per task completion), `crew_callback` (per crew run).
- `StepOutput` fields: `agent`, `step_number`, `action`, `output`, `token_usage`, `tool_name`, `tool_arguments`, `tool_output`.
- `TaskOutput` fields: `agent`, `description`, `output`, `token_usage`, `success`.
- Event emitters: `on_agent_start`, `on_agent_end`, `on_tool_call`, `on_error`.
- Non-blocking callbacks — offload I/O to a queue or use async callbacks.

**Scaffolding hints:**

```
def step_callback(step_output):
    log_entry = {
        "event": "agent_step",
        "agent": step_output.agent,
        "step": step_output.step_number,
        "action": step_output.action,
        "tokens": step_output.token_usage.total_tokens if step_output.token_usage else 0,
        "tool": step_output.tool_name,
    }
    print(json.dumps(log_entry), flush=True)

def task_callback(task_output):
    log_entry = {
        "event": "task_complete",
        "agent": task_output.agent,
        "description": task_output.description[:60],
        "output_length": len(task_output.output),
        "tokens": task_output.token_usage.total_tokens if task_output.token_usage else 0,
        "success": task_output.success,
    }
    print(json.dumps(log_entry), flush=True)
```

Attach to the crew:

```
crew = Crew(
    agents=...,
    tasks=...,
    step_callback=step_callback,
    task_callback=task_callback,
)
```

**Key decisions to make:**
- Do you need step-level granularity or is task-level sufficient? Step-level is more expensive (fires on every LLM call) but gives you per-tool-call observability. For debugging, use step-level; for production dashboards, aggregate at task-level.
- Do you need a custom event emitter? The event emitter gives finer control — you can react to `on_agent_start` vs `on_agent_end` separately. For this exercise, callbacks are sufficient. The event emitter is useful when you need to integrate with a monitoring platform like DataDog or OpenTelemetry.
- How do you handle PII in callback logs? Sanitise tool arguments and outputs before logging — redact patient IDs, names, and contact information.

**Comparison with Progression 1's LangGraph approach:**
LangGraph's observability comes from LangSmith tracing, not callbacks. LangSmith gives you a visual trace of every node execution, token usage, and state transition — across the full graph lifecycle. CrewAI's callbacks are more manual: you write the logging code yourself. However, CrewAI callbacks fire at the step level (per LLM call), which LangGraph does not expose natively — LangGraph traces at the node level. For deep LLM observability within a single task, CrewAI's `step_callback` is more granular.

**Comparison with Exercise 1's SDK handoff approach:**
The OpenAI Agents SDK does not have a built-in callback model. Observability requires manual wrapping of agent execution with logging decorators. CrewAI's first-class callback system is a significant improvement — you get structured lifecycle events without modifying agent logic.

---

### Step 7: Compare with LangGraph Supervisor Pattern

**What to do:** Read `posts/series-4-langgraph-langsmith/s04e07-multi-agent-supervision.md` and `posts/series-6-crewai/s06e06-crewai-vs-langgraph-tradeoffs-and-decision-criteria.md`. Write a short architectural comparison (2–3 paragraphs) between your CrewAI crew and the LangGraph supervisor pattern from Progression 1, Exercise 3.

**Guiding questions:**
- CrewAI's sequential process routes tasks linearly. LangGraph's supervisor pattern (Option 1 or 2 from s04e07) uses a manager node that decides which specialist agent to invoke. How would you implement dynamic routing in each?
- In LangGraph, the supervisor can loop back to an agent for re-adjudication. CrewAI has no native loop construct. How would you handle a case where the compliance auditor rejects a claim that the adjudicator must re-process?
- CrewAI's `Process.hierarchical` introduces a manager agent that plans and delegates. LangGraph's supervisor pattern is similar — a node that routes to sub-graphs. What are the practical differences? (Hint: LangGraph's supervisor has access to the full shared state; CrewAI's manager only sees task outputs.)
- Which approach gives better failure isolation? In LangGraph, each agent is a node with its own error handler in a graph with checkpointed state. In CrewAI, agent-level retry is the only mechanism. How does this affect production reliability?
- s06e06 covers the explicit tradeoff matrix. The key claim: "CrewAI for simple pipelines, LangGraph for complex state-driven workflows." Does a 4-agent sequential pipeline qualify as "simple"? Where is the threshold?

**Expected output:** A short document or section in a design doc that could be presented to a Tech Lead justifying CrewAI over LangGraph for this use case, or flagging where LangGraph would be better.

**Key decisions to make:**
- Would hierarchical CrewAI with a manager agent be architecturally closer to LangGraph's supervisor? Yes, but the manager agent in CrewAI has less control than a LangGraph supervisor node — the manager decides task assignment but does not have access to raw graph state or custom routing logic.
- LangGraph supports human-in-the-loop interrupts natively (`NodeInterrupt` + `Command`). CrewAI has `human_input=True` on tasks, which pauses execution for human review. Compare the two: LangGraph's interrupt can be resumed with modified state; CrewAI's human_input pauses the agent mid-task and waits for console input.

---

### Step 8: Compare with Exercise 1's Handoff-Based Approach

**What to do:** Write a comparison (2–3 paragraphs) contrasting CrewAI's agent/task/process model with the OpenAI Agents SDK handoff model from Exercise 1.

**Guiding questions:**
- In Exercise 1, the intake agent ran first and handed off to the fraud agent. How does this compare to CrewAI's task dependency graph? Which is easier to debug when the wrong handoff happens?
- In the SDK, the `Runner` manages the handoff chain. In CrewAI, the `Crew` manages task execution. Which abstraction gives you more control over execution flow?
- The SDK's handoff pattern lets agents decide dynamically which agent should handle next. CrewAI's sequential process fixes the order at definition time. When would dynamic handoff be preferable, and when is static ordering better?
- CrewAI provides per-agent tool isolation. The SDK provides a single tool registry that any agent can access during its turn. Which is more secure? Which is more flexible?
- Which approach would be easier to explain to a non-technical stakeholder (product manager, compliance officer)?

**Expected output:** A tradeoff table or narrative section that could be used in an architecture decision record (ADR).

---

## Bottleneck & Reflection Questions

1. **Observability depth:** CrewAI's callbacks provide step-level and task-level events, but there is no built-in tracing system. How do you correlate a specific claim across all 4 task executions? Without LangSmith or OpenTelemetry integration, how would you debug a claim that passes all tasks silently but produces an incorrect final decision?

2. **Fine-grained state control:** LangGraph's `StateSchema` lets you define exactly what state each node reads and writes. CrewAI only exposes task outputs — you cannot inspect intermediate agent reasoning or state. How would you implement a requirement like "if the fraud analyst flags high confidence, the adjudicator must use a stricter policy set"? In LangGraph, this is a conditional edge checking a state field. In CrewAI, how would you achieve the same?

3. **Error recovery granularity:** CrewAI provides agent-level `max_retry_limit` and crew-level `max_execution_time`. LangGraph provides per-node error edges, fallback nodes, and checkpoint recovery. What happens in CrewAI when the fraud analyst's tool call fails twice? The claim continues to the adjudicator with partial data. Is this acceptable for a production claims system?

4. **Human-in-the-loop:** CrewAI supports `human_input=True` on individual tasks, which pauses the agent and waits for console input. LangGraph supports `NodeInterrupt` with a `Command` pattern that allows programmatic resume with state modification. How would you implement a reviewer dashboard using CrewAI? Is the console-based `human_input` sufficient for a compliance workflow?

5. **Conditional branching:** CrewAI has no native conditional branch. `Process.hierarchical` only lets a manager decide task order — it does not support "if X then skip task Y." LangGraph supports this trivially with conditional edges. How would you implement "claims under $100 skip the fraud analyst" in CrewAI?

6. **MCP integration:** Could you attach an MCP tool (from Progression 1, Exercise 2) to a CrewAI agent? Review s06e05 — CrewAI's `@tool` decorator wraps any Python function, including one that calls an MCP client. Would MCP over stdio work inside a CrewAI tool? What would change in the architecture?

7. **Dynamic agent routing:** The claims pipeline in this exercise is static — every claim visits every agent. In a real system, different claim types (pharmacy, hospital, consult) might need different agent teams. CrewAI's process model does not support dynamic agent selection. How would you achieve "route pharmacy claims to a different adjudicator" without writing conditional logic outside the framework?

8. **Token cost per claim:** CrewAI's `CrewOutput.token_usage` gives total tokens per crew run, but not per agent step unless you extract it from callbacks. How would you build a cost dashboard that shows average cost per claim, per agent, and per decision outcome? What's missing from the current callback output?

9. **CrewAI vs AutoGen:** Read `posts/series-6-crewai/s06e07-crewai-vs-autogen-why-we-cut-autogen.md`. The blog argues that CrewAI is better for task-driven workflows (like claims processing) while AutoGen is better for conversation-driven workflows. Do you agree? Under what conditions would you reconsider AutoGen for this domain?

## Success Criteria

- [ ] Four agents defined in `crew.py` with distinct roles, goals, and backstories — no two agents have overlapping responsibilities.
- [ ] Four tasks defined with explicit `description` and `expected_output` fields — no task lacks either field.
- [ ] Tasks wired with correct `context` dependencies: intake → fraud → adjudicate → compliance.
- [ ] `Process.sequential` chosen with a written justification referencing s06e03's comparison table.
- [ ] Each agent receives only the tools it needs (intake: claims_db, fraud: fraud_scoring, adjudicator: policy_lookup, compliance: compliance_rules).
- [ ] Single-claim kickoff produces a `CrewOutput` with 4 `TaskOutput` entries, one per agent.
- [ ] Batch processing handles at least 5 claims in a loop or async gather, printing per-claim results.
- [ ] `step_callback` emits structured JSON per agent step with agent name, step number, action, and token count.
- [ ] `task_callback` emits structured JSON per task with agent name, description, output length, token count, and success flag.
- [ ] Written comparison (2–3 paragraphs) between CrewAI crew and LangGraph supervisor pattern, referencing specific LangGraph features (conditional edges, state schema, checkpointing, interrupts).
- [ ] Written comparison (2–3 paragraphs) between CrewAI and the OpenAI Agents SDK handoff model, covering role isolation, task abstraction, tool scoping, and execution model explicitness.
- [ ] All blog posts referenced in the guide have been read — architectural decisions in the solution cite specific posts and sections as rationale.
- [ ] The solution runs end-to-end with `python crew.py` and processes a sample claim through all 4 agents.

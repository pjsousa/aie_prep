# Foundation — Health Claims Processing System — Exercise 1 (Progression 2)

## Objective

Build a single-agent health claims processing pipeline using the OpenAI Agents SDK with a local Ollama LLM. The agent will receive raw claim intake, route through sub-agents for fraud checking and adjudication via handoffs, apply guardrails for PII and compliance, and produce a traced end-to-end run for a sample claim. No solution code — only architecture reasoning, step-by-step implementation guidance, and bottleneck analysis.

## Background & Motivation

Health claims processing is a linear, document-heavy workflow: a claim arrives, it is checked for completeness and fraud, adjudicated against policy, and a decision is produced. At FTSE 100 scale, this pipeline must be auditable, secure (GDPR/PII), and incrementally improvable. The OpenAI Agents SDK's implicit loop, handoff mechanism, and built-in guardrails map naturally to this pipe-and-filter architecture — but the SDK's statelessness and LLM-driven routing introduce failure modes that must be designed for from the start.

This exercise mirrors the real engineering tradeoff your team faces: the SDK gets you to a working prototype fast, but the bottlenecks (linear handoffs, no persistence, single point of failure) are the same ones that will bite in production. The exercise forces you to confront those bottlenecks in a controlled setting before they become incidents.

**Reference blog posts:**
- `posts/series-5-openai-agents-sdk/s05e01-openai-agents-sdk-agent-loop.md` — Implicit loop architecture, `Runner.run()` internals, state as flat message list.
- `posts/series-5-openai-agents-sdk/s05e02-handoffs-openai-agents-sdk.md` — Agent-to-agent delegation, context passing, LLM-controlled routing risks.
- `posts/series-5-openai-agents-sdk/s05e03-guardrails-openai-agents-sdk.md` — Input/output guardrail primitives, tripwire pattern, compliance use cases.
- `posts/series-5-openai-agents-sdk/s05e04-tool-calling-openai-agents-sdk.md` — `@function_tool` decorator, hosted tools, function tool vs hosted tool.
- `posts/series-5-openai-agents-sdk/s05e05-tracing-openai-agents-sdk.md` — `trace()` context manager, span types, custom processors.
- `posts/series-5-openai-agents-sdk/s05e06-function-tool-vs-hosted-tool.md` — Build-vs-buy decision matrix, data sovereignty rules.
- `posts/series-5-openai-agents-sdk/s05e07-langgraph-vs-openai-agents-sdk.md` — Decision framework: when each framework wins.

## System Specification

### Functional requirements
- **Claim intake**: Accept raw claim text (member ID, provider, procedure code, amount, date of service).
- **Policy lookup**: Retrieve member policy details and coverage limits from a simulated claims database via a function tool.
- **Status check**: Determine current claim status (pending, in-review, denied, paid) via a second function tool.
- **Fraud check**: Sub-agent evaluates claim for fraud signals (duplicate billing, out-of-network provider, unusual amount).
- **Adjudication**: Sub-agent applies policy rules to determine pay/deny/pend, and outputs a decision with rationale.
- **Guardrails**: Input guardrail rejects PII before processing; output guardrail validates compliance fields (amount within limits, required fields present).
- **Tracing**: Every agent run is captured in a trace with spans for LLM calls, tool invocations, handoffs, and guardrail checks.

### Non-functional requirements
- **Local execution**: All LLM calls go through a local Ollama instance — no external API dependencies.
- **Auditability**: Final decision output must include agent name, guardrail results, and a trace reference.
- **Deterministic routing**: Handoff logic should be as predictable as possible given LLM-driven routing.
- **Failure isolation**: A hung sub-agent should not block the entire pipeline indefinitely.

### Constraints
- Single Python file (prototype scope).
- Ollama model: `llama3.2` or `mistral` (must work offline).
- No external databases — use in-memory dictionaries to simulate the claims database.
- No LangGraph — SDK only.
- No streaming — synchronous `Runner.run()` is acceptable.

## Step-by-Step Exercise Guide

### Step 1: Project setup — SDK + Ollama

**Reference:** `posts/series-5-openai-agents-sdk/s05e01-openai-agents-sdk-agent-loop.md` (Agent primitive section).

Install `openai-agents` via pip. Configure the SDK to use Ollama as the LLM backend by setting the base URL and model name. The SDK expects an OpenAI-compatible endpoint; Ollama exposes one at `http://localhost:11434/v1`.

**Implementation hints:**
- Set `OPENAI_BASE_URL=http://localhost:11434/v1` and `OPENAI_API_KEY=ollama` (Ollama ignores the key but the SDK requires one).
- Verify Ollama is running with `ollama list` before starting.
- Pin the SDK version so Ollama compatibility is reproducible.

**Key decision:** Why use Ollama instead of OpenAI directly? (Cost, data residency, offline development.)

---

### Step 2: Build the agent loop

**Reference:** `posts/series-5-openai-agents-sdk/s05e01-openai-agents-sdk-agent-loop.md` (The Loop section, pp. 21-67).

Instantiate a root `Agent` with system instructions that describe the claims processing pipeline. Call `Runner.run(agent, input)` with a sample claim string. The SDK handles the turn-by-turn loop internally.

**Implementation hints:**
- Start minimal: one agent with instructions only, no tools, no handoffs. Verify the loop completes before adding complexity.
- Use `Runner.run_sync()` (synchronous wrapper) to avoid async complexity in the prototype.
- Print `result.final_output` to confirm the loop terminated.

**Key decision:** The SDK's implicit loop trades away visibility for speed. Are there scenarios in claims processing where you would need LangGraph's explicit `StateGraph` instead? (See s05e01, "When to Reach for LangGraph".)

---

### Step 3: Define function tools for claims database

**Reference:** `posts/series-5-openai-agents-sdk/s05e04-tool-calling-openai-agents-sdk.md` (Function Tools section).
**Reference:** `posts/series-5-openai-agents-sdk/s05e06-function-tool-vs-hosted-tool.md` (Rules 1, 4, 5 — data sovereignty, existing API, low-latency).

Create two `@function_tool`-decorated functions:
- `lookup_policy(member_id: str) -> dict` — returns coverage limits, deductible, out-of-pocket max.
- `check_claim_status(claim_id: str) -> str` — returns current status from in-memory store.

**Implementation hints:**
- Simulate the database as a module-level `dict` with pre-seeded member and claim records.
- Each tool should include a docstring — the SDK uses it to generate the tool schema for the LLM.
- Keep functions synchronous for the prototype (no `async`).
- Test each tool in isolation by calling it directly before wiring to the agent.

**Key decision:** Why function tools and not hosted tools? (s05e06 Rule 1: data sovereignty. Claims data contains PII and financial records — it cannot leave your VPC.)

---

### Step 4: Create sub-agents via handoffs

**Reference:** `posts/series-5-openai-agents-sdk/s05e02-handoffs-openai-agents-sdk.md` (Handoff Protocol, Patterns 1-3).

Implement three sub-agents as handoff targets from the root triage agent:

1. **Claims Intake Agent** — Extracts structured fields from raw claim text. Calls `lookup_policy` to verify member coverage. Handoffs to Fraud Check.
2. **Fraud Check Agent** — Evaluates claim against fraud signals (duplicate, out-of-network, amount anomaly). Calls `check_claim_status` to detect duplicates. Handoffs to Adjudication.
3. **Adjudication Agent** — Applies policy rules from the lookup result to determine pay/deny/pend. Produces final decision with rationale.

Each sub-agent receives the full conversation history (handoffs preserve context). The root triage agent routes based on the step the claim is in.

**Implementation hints:**
- Use `handoffs=[intake_agent, fraud_agent, adjudication_agent]` on the root agent.
- Each sub-agent's instructions must explicitly state when to handoff to the next agent (e.g., "After extracting claim data, handoff to FraudCheckAgent").
- The last sub-agent (Adjudication) should NOT list any handoffs — its final output is the pipeline result.
- Test the full chain with a single sample claim before adding guardrails.

**Key decision:** LLM-controlled routing (SDK handoffs) vs deterministic routing (LangGraph supervisor). In a regulated domain (FTSE 100), is LLM routing auditable enough? (See s05e02, "The Hidden Risk: LLM-Controlled Routing", and s05e07 "Control Flow" comparison.)

---

### Step 5: Add input and output guardrails

**Reference:** `posts/series-5-openai-agents-sdk/s05e03-guardrails-openai-agents-sdk.md` (Patterns 1-2, Full Flow diagram).

**Input guardrail — PII detection:**
Write an `@input_guardrail` function that scans the input string for email addresses, phone numbers, and National Insurance numbers. If detected, `tripwire_triggered=True` and execution stops before the LLM call.

**Output guardrail — Compliance validation:**
Write an `@output_guardrail` function that checks the agent's final output contains:
- A claim decision (pay/deny/pend)
- A monetary amount within policy limits
- A rationale field

If any field is missing or out of bounds, trip the wire.

**Implementation hints:**
- Use regex for PII patterns (keep it simple — full PII detection is a separate problem).
- Attach guardrails to the root triage agent so they fire for every input/output.
- Test the input guardrail by sending a claim containing an email address — verify the tripwire raises.
- Test the output guardrail by modifying the adjudication instructions to omit the rationale — verify the tripwire catches it.

**Key decision:** Guardrails run sequentially (s05e03, Pattern 1). Does order matter? Should PII check run before topic-drift check? For claims, what is the minimum viable guardrail stack?

---

### Step 6: Enable basic tracing

**Reference:** `posts/series-5-openai-agents-sdk/s05e05-tracing-openai-agents-sdk.md` (Trace Primitive, What Gets Traced Automatically).

Wrap the `Runner.run()` call in a `with trace("claims_pipeline"):` context manager. Verify that spans for the agent run, LLM calls, tool invocations, handoffs, and guardrail checks appear in the output.

**Implementation hints:**
- Use `trace()` from `agents`. If no OpenAI dashboard is available (offline), implement a custom `TraceProcessor` that prints spans to stdout (s05e05, "Trace Configuration").
- Add a `custom_span` inside each function tool to track database access timing (s05e05, "Custom Spans").
- Print the trace summary at the end of each run.

**Key decision:** SDK tracing vs LangSmith (s05e05, comparison table). For this prototype, SDK tracing is enough. But for production evaluation — regression testing, feedback collection — what would you add? (See s05e07 "Observability" comparison.)

---

### Step 7: Test the full flow with sample claims

Run the complete pipeline with at least three test cases:

1. **Clean claim** — Valid member, in-network provider, amount within limits → Expected: `pay`.
2. **Fraud claim** — Duplicate procedure code, same member, same date → Expected: `deny` (fraud detected).
3. **Out-of-limits claim** — Amount exceeds policy maximum → Expected: `deny` or `pend` (adjudication catches it).

For each test case, capture:
- The final decision output.
- The trace (spans for each sub-agent, tool call, guardrail check).
- Any guardrail tripwires that fired.

**Implementation hints:**
- Pre-seed the in-memory database with data that makes these scenarios deterministic.
- If the LLM misroutes (e.g., fraud check handles adjudication), inspect the trace to understand why.
- Iterate on agent instructions to improve routing reliability.

## Bottleneck & Reflection Questions

1. **Linear handoffs (single-threaded):** The pipeline runs each sub-agent sequentially — no parallel processing. If Fraud Check takes 30 seconds, Adjudication does not start until it finishes. How would you parallelize independent checks (e.g., fraud check + policy lookup could run concurrently)? What SDK limitation prevents this?

2. **No state persistence:** If the process crashes during the Fraud Check handoff, all context is lost. The pipeline must restart from Claims Intake. What would it take to add checkpointing? Is the SDK's message-list state sufficient for recovery, or would you need a structured state schema?

3. **Single point of failure:** If a sub-agent hangs (e.g., Ollama stalls), the entire `Runner.run()` call blocks. There is no timeout or retry at the handoff level. How would you implement a per-sub-agent timeout? Could you wrap each handoff in a `asyncio.wait_for()`? What happens to the trace?

4. **LLM routing reliability:** In Step 4, routing depends on the LLM interpreting instructions correctly. If the model misroutes a claim, there is no deterministic fallback. What guardrail or validation would you add to catch misrouting? (Hint: s05e02, Pattern 3 — Handoff with Validation Guardrail.)

5. **Trace granularity vs cost:** SDK tracing captures every LLM call and tool invocation. For a high-volume claims pipeline (thousands per day), would you keep all traces or sample? What is the retention strategy?

6. **Framework choice:** This exercise uses the OpenAI Agents SDK. Given the bottlenecks you identified, at what point would you migrate parts of this pipeline to LangGraph? (See s05e07 Decision Matrix.) Would you keep the intake step in the SDK and move adjudication to LangGraph? Why or why not?

## Success Criteria

1. A single Python script runs end-to-end with `python exercise_01.py` and no external dependencies beyond `openai-agents` and a running Ollama instance.
2. The script processes a clean claim and prints a decision containing `pay` with a rationale.
3. The script processes a duplicate claim and the Fraud Check agent correctly identifies it.
4. The input guardrail rejects a claim containing an email address before any LLM call is made.
5. The output guardrail detects a malformed adjudication response (missing rationale) and raises a tripwire.
6. The trace output (stdout or file) shows spans for agent runs, tool calls, handoffs, and guardrail checks for each test case.
7. A brief reflection (200-400 words) answers the bottleneck question your interviewer is most likely to ask: "You have a working prototype. Where does it break in production, and what would you fix first?"

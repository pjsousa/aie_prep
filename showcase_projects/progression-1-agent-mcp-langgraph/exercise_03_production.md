# Production-Grade — Health Claims Processing System — Exercise 3

## Objective

Build a production-ready Health Claims Processing System using LangGraph's StateGraph, LangSmith observability, human-in-the-loop interrupts, checkpointing, guardrails, and A/B evaluation pipelines. By the end, you will have designed a system a Lead AI Engineer could defend in an interview — covering cost observability, compliance auditing, multi-agent supervision, and runtime reliability.

## Background & Motivation

Exercise 2 gave you an MCP-optimised architecture with async concurrency, rate limiting, and timeouts. But production systems at FTSE 100 scale demand more:

- **Observability gaps:** Exercise 2 had no tracing. You couldn't replay a single claim's decision path or attribute cost per step.
- **Compliance gaps:** No audit log of state transitions, no human-in-the-loop for high-value claims, no PII guardrails.
- **Reliability gaps:** No state persistence — a crash mid-claim lost all progress. No checkpointing for recovery.
- **Evaluation gaps:** No way to compare agent versions or measure decision quality systematically.

Exercise 3 closes every gap using LangGraph (StateGraph, checkpointing, interrupts, multi-agent) and LangSmith (tracing, evaluation datasets, custom evaluators, A/B comparison, guardrails).

## System Specification

### Functional Requirements

- End-to-end claims workflow: **ingest → validate → fraud check → adjudicate → approve/reject → human review (conditional)**
- Structured Pydantic models for every node's input and output — no raw dicts
- Conditional branching: claims >$10k OR flagged by fraud check enter a human-in-the-loop review node before final decision
- Human reviewer can override, amend, or request re-adjudication via interrupt/resume
- Streaming status updates pushed to the caller as each node completes
- PII detection and redaction on claim intake and on all outbound responses (guardrails)
- Full audit trail: every state transition logged with timestamp, agent decision, human intervention, and LLM call metadata

### Non-Functional Requirements

- Support **10 concurrent claim handlers** on a single machine
- Sub-second state persistence writes (SQLite for dev, Postgres for staging)
- Full **cost observability per claim**: token count, LLM calls per node, total cost surfaced in LangSmith
- **99.9% reliability target** — crash recovery via checkpointing, idempotent node retries
- All dependencies run locally via **Docker Compose** (Ollama, Postgres)
- No cloud services — designed for air-gapped / on-prem deployment

### Constraints

- LLM: Local via **Ollama** (e.g., `llama3` or `mistral`)
- Persistence: **SQLite** (dev), **Postgres** (production-like) — both in Docker
- Tracing: **LangSmith** (self-hosted via Docker or SaaS — either is fine)
- No managed AI services — must work fully offline once dependencies are pulled
- All agent decision logic in Python with **LangGraph** — no external orchestrators

## Step-by-Step Exercise Guide

### Step 1: Define Pydantic Claim Schemas

Read `posts/series-4-langgraph-langsmith/s04e08-pydantic-structured-output.md`.

Create Pydantic `BaseModel` classes for:
- `ClaimSubmission`, `ClaimValidated`, `FraudCheckResult`, `AdjudicationDecision`, `FinalResolution`
- `ClaimState` — the overall state object that LangGraph passes between nodes. This must include all intermediate results, error counters, cost accumulators, and an audit trail list.

**Key decisions:**
- Will `ClaimState` carry the full claim history or just deltas?
- Should cost tracking be a separate model composed into state?
- How do you serialise Pydantic models for checkpointing? (LangGraph handles this if your state is a `TypedDict` or Pydantic `BaseModel`.)

### Step 2: Build the StateGraph with Nodes and Conditional Edges

Read:
- `posts/series-4-langgraph-langsmith/s04e01-langgraph-stategraph-mental-model.md`
- `posts/series-4-langgraph-langsmith/s04e02-nodes-conditional-edges.md`
- `posts/series-4-langgraph-langsmith/s04e04-tool-node-pattern.md`

Implement nodes: `ingest_node`, `validate_node`, `fraud_check_node`, `adjudicate_node`, `approve_node`, `reject_node`, `human_review_node`.

Wire conditional edges:
- After `fraud_check_node`: if `fraud_score > threshold` OR `claim_value > 10000`, route to `human_review_node`; else route to `adjudicate_node`.
- After `human_review_node`: if reviewer approves, route to `approve_node`; if rejects, `reject_node`; if requests re-adjudication, loop back to `adjudicate_node`.

**Key decisions:**
- Do you implement the human review node as an interrupt point or a separate sub-graph?
- How do you handle looping edges without infinite cycles? (Add a `re_adjudication_count` field with a max retry limit.)
- Should each node be a `RunnableLambda` or a full sub-graph? (Start simple; refactor to sub-graphs when you add multi-agent.)

### Step 3: Add Checkpointing with SQLite / Postgres

Read `posts/series-4-langgraph-langsmith/s04e05-checkpointing-memory.md`.

Configure `MemorySaver` with SQLite for development and `AsyncPostgresSaver` for production-like setups.

**Key decisions:**
- Do you checkpoint after every node or only at interrupt points? (Every node is safer for crash recovery but adds latency.)
- What happens if checkpoint write fails? (Wrap checkpointing in a retry with fallback to in-memory buffer.)
- How do you handle checkpoint pruning / retention? (Set a TTL or max checkpoint count per thread.)

### Step 4: Implement Human-in-the-Loop Interrupts

Read:
- `posts/series-4-langgraph-langsmith/s04e06-human-in-the-loop-interrupts.md`
- `posts/series-1-agent-architecture/s01e09-human-in-the-loop.md`

Add `interrupt()` before `human_review_node`. The graph pauses and waits for a human to supply a `Command` (approve, reject, or re-adjudicate with instructions).

**Key decisions:**
- Do you expose the interrupt via a REST API or a CLI? Build a thin FastAPI endpoint that lets a human fetch the current state and submit a decision.
- How do you ensure only authorised humans can resume? (Use thread IDs tied to claim IDs, and validate reviewer identity via an API token.)
- What happens if the human never responds? (Set a timeout — escalate to a supervisor or auto-escalate after 24h.)

### Step 5: Connect LangSmith Tracing

Read:
- `posts/series-4-langgraph-langsmith/s04e10-tracing-agent-runs-langsmith.md`
- `posts/series-4-langgraph-langsmith/s04e11-evaluation-datasets-langsmith.md`

Configure `LANGSMITH_TRACING=true` and `LANGSMITH_PROJECT="health-claims-production"`.

Add custom run names per node (e.g., `"fraud_check-{claim_id}"`), metadata (claim value, claimant ID, thread ID), and tags (`"high-value"`, `"human-review"`, `"auto-approved"`).

**Key decisions:**
- What metadata do you attach at the graph level vs. per-node level?
- How do you correlate traces across retries of the same claim? (Use a stable `thread_id` and `run_id`.)

### Step 6: Cost Tracking Per Claim

Read `posts/series-4-langgraph-langsmith/s04e15-traceable-decorator.md`.

Use `@traceable` to wrap LLM calls and capture token usage (prompt tokens, completion tokens, total tokens). Accumulate cost in `ClaimState.cost_breakdown` and log it as LangSmith feedback per run.

**Key decisions:**
- Do you estimate cost per token from Ollama's response headers or use a fixed rate table? (Ollama doesn't return token counts natively — use `tiktoken` to count locally or switch to an OpenAI-compatible endpoint.)
- How do you surface cumulative cost per claim in LangSmith? (Attach a feedback score with the total cost after graph completion.)

### Step 7: Audit-Compliant Logging

Every node, on entry and exit, appends an `AuditEntry` to `ClaimState.audit_trail`. Each entry includes:
- `timestamp`, `node_name`, `action` (entered/exited/decision/human_intervention), `actor` (agent/human/system), `details` (truncated decision text or reason), `llm_call_id` (traceable run ID).

Also write a structured log to stdout in JSON format (for log aggregators like Loki or ELK).

**Key decisions:**
- Do you store the full LLM response in the audit log or just a summary? (Full response is safer for compliance but increases state size — store a hash + pointer to a separate log store.)
- How do you handle PII in audit logs? (Run the audit entry through the PII guardrail before appending.)

### Step 8: Docker Compose for Local Dependencies

Create a `docker-compose.yml` with:
- **Ollama** — pull `llama3` or `mistral` on first start
- **Postgres** — for checkpointing and audit log persistence
- **LangSmith** — self-hosted (optional, falls back to SaaS)

**Key decisions:**
- Do you bake the model pull into the Dockerfile or run it as a one-time setup script? (One-time script is simpler; baking it creates large images.)
- What Postgres schema do you need for checkpointing? (LangGraph's `AsyncPostgresSaver` creates tables automatically — but you may want a migration script for the audit log table.)

### Step 9: Custom Evaluators in LangSmith

Read:
- `posts/series-4-langgraph-langsmith/s04e12-custom-evaluators.md`
- `posts/series-4-langgraph-langsmith/s04e13-guardrails-feedback-langsmith.md`

Implement evaluators for claim decision quality:
- **Correctness evaluator**: compares agent decision against a gold-standard dataset
- **Policy compliance evaluator**: checks that the decision rationale cites the correct policy clause
- **Cost efficiency evaluator**: flags claims where cost-per-decision exceeds a threshold
- **PII leakage evaluator**: checks that no PII appears in audit-logged decisions

**Key decisions:**
- Do you run evaluators synchronously (blocking the graph) or asynchronously (fire-and-forget feedback)? (Async is safer for production — use LangSmith's `evaluate` API on logged runs.)
- How do you build the gold-standard dataset? (Start with 20–50 manually annotated claims.)

### Step 10: Guardrails for PII Detection

Read:
- `posts/series-4-langgraph-langsmith/s04e13-guardrails-feedback-langsmith.md`
- `posts/series-1-agent-architecture/s01e08-input-output-guardrails.md`

Implement an input guardrail on `ingest_node` and an output guardrail on `approve_node`/`reject_node` that:
- Detects PII (email, phone, SSN/NHS number, address) using regex + a local NLP model (e.g., `presidio-anonymizer` or `spaCy`)
- On detection: logs a warning, redacts the field, and increments `ClaimState.pii_flags`
- On output guardrail: blocks the response if PII is found and returns a generic message + escalates to human review

**Key decisions:**
- Do you hard-fail on PII or soft-redact? (Soft-redact with audit trail is more production-friendly.)
- Do you run guardrails as separate nodes or as decorators on existing nodes? (Separate nodes make the graph more inspectable.)

### Step 11: A/B Testing Two Agent Versions

Read:
- `posts/series-4-langgraph-langsmith/s04e14-ab-testing-agents-comparison.md`
- `posts/series-4-langgraph-langsmith/s04e11-evaluation-datasets-langsmith.md`

Create two versions of the adjudication node (`adjudicate_v1` and `adjudicate_v2`) with different prompts. Use LangSmith datasets and the `evaluate` API to run both versions against the same test claims and compare metrics (accuracy, cost, latency, human-override rate).

**Key decisions:**
- How do you route claims to v1 vs. v2 in production? (Use a deterministic hash of the claim ID for consistent routing.)
- What metrics define "winner"? (Combine accuracy, cost, and human-override rate — define a composite score.)
- How long do you run the A/B test before declaring a winner? (Statistically significant sample: ~400 claims per variant for a 5% effect size.)

### Step 12: Streaming Claim Status Updates

Read `posts/series-4-langgraph-langsmith/s04e09-streaming-tokens.md`.

Use LangGraph's streaming support to push status updates as each node completes. Expose via a FastAPI WebSocket or SSE endpoint.

**Key decisions:**
- Do you stream node-level events only, or also token-level LLM output? (Node-level for clients; token-level for an optional "debug" mode.)
- How do you handle streaming for interrupted graphs? (Stream the interrupt event to the client so the UI can show "Awaiting human review".)

## Grilling Questions

### "How do you handle state recovery if the system crashes mid-claim?"

Checkpointing is your answer. LangGraph's `MemorySaver` writes state after each node. On restart, you load the checkpoint for the interrupted thread (claim ID). The graph resumes from the last completed node — not the failing one. The key tradeoff is between checkpoint frequency and write latency. In Postgres, batch checkpoint writes with a short flush interval. For idempotency, each node must be re-entrant: if a node fails after checkpoint but before producing output, the retry must not produce duplicate side-effects (e.g., duplicate audit log entries). Use a unique `run_id` per node execution and make side-effect writes idempotent.

### "How do you trace a specific claim across all processing steps?"

Every claim gets a stable `thread_id` (its claim ID). All LangGraph runs and LangSmith traces use this as the run name prefix. You can query LangSmith with `project="health-claims-production"` and filter by `thread_id`. Each trace shows the full graph execution, per-node latency, LLM token usage, and any human interventions (logged as feedback). The audit trail in the database gives you a secondary index sorted by timestamp. In an interview, mention that you also attach a correlation ID to application-level logs (JSON stdout) so that the claim can be traced across Postgres, LangSmith, and the log aggregator using one identifier.

### "How do you measure and optimize cost per claim?"

Cost is tracked in `ClaimState.cost_breakdown` as a Pydantic model with `node_name`, `llm_model`, `prompt_tokens`, `completion_tokens`, `estimated_cost`. This is surfaced in LangSmith as a feedback score per run. You can aggregate across all runs in a dataset to get average cost per claim. Optimisation strategies: switch to a smaller model for validation nodes (e.g., `llama3:8b` for simple validations, `llama3:70b` only for adjudication), cache LLM responses for identical claim patterns (using LangGraph's persistent state), and set per-node token budgets with a circuit breaker.

### "What happens if the LLM produces an invalid or non-compliant decision?"

Three layers of defence: (1) **Pydantic structured output** — each node's output is validated against its schema; if parsing fails, the node retries with a stricter prompt. (2) **Policy compliance evaluator** — a LangSmith custom evaluator that checks decision rationale against known policy clauses and flags non-compliance. (3) **Human-in-the-loop** — any high-value or flagged claim gets a human review regardless of the LLM's confidence. In the worst case, the human can override. The audit trail captures every step, so compliance can prove what happened.

### "How do you handle compliance audits — can you prove what the agent decided and why?"

The audit trail in `ClaimState.audit_trail` records every state transition with timestamps, actor identity (agent version or human ID), and a reference to the LangSmith trace ID. The human reviewer's decision is captured as a `Command` with full input context. Additionally, LangSmith's trace for the claim shows the exact prompt, LLM response, and any guardrail interventions. For a compliance audit, you export: (a) the JSON audit trail from Postgres, (b) the LangSmith trace URL for each claim, and (c) the Docker Compose manifest showing the exact dependency versions. All PII is redacted in the audit log.

### "How does your system handle high-value claims differently from low-value ones?"

The conditional edge after `fraud_check_node` routes claims >$10k to `human_review_node`. The human reviewer sees the full adjudication rationale and can approve, reject, or send back for re-adjudication with specific instructions. High-value claims also get additional metadata tags in LangSmith (`"high-value"`) and tighter token budgets (use a more capable model for adjudication). Low-value claims (<$100) can skip the fraud check entirely via an early-return edge, reducing cost per claim to near zero.

### "What's the blast radius if one agent misbehaves?"

Each agent is an isolated node in the StateGraph with its own error handler, timeout, and retry policy. LangGraph's `NodeInterrupt` scopes the failure to that node. The state is checkpointed before every node, so a crash in `adjudicate_node` only loses that node's work — you retry with the previous checkpoint. Multi-agent supervision (see `posts/series-4-langgraph-langsmith/s04e07-multi-agent-supervision.md`) adds a supervisor node that monitors sub-agent outputs and can halt the graph if an agent produces out-of-bounds results. The blast radius is exactly one node execution.

### "How do you compare a new agent version against production?"

Use LangSmith datasets: create a test set of 200–400 manually annotated claims. Run both `adjudicate_v1` and `adjudicate_v2` against the same dataset. LangSmith's `evaluate` API compares them on custom evaluators (correctness, policy compliance, cost efficiency, human-override rate). Export results as a comparison table. For production A/B testing, route 50% of live claims to v1 and 50% to v2 using a deterministic hash, and compare real-world metrics (human-override rate, average latency, average cost) via LangSmith's project comparison view. Declare v2 the winner only if the composite score improvement is statistically significant (p < 0.05).

## Success Criteria

1. A complete LangGraph StateGraph runs end-to-end for a sample claim: ingest → validate → fraud check → adjudicate → approve/reject (with conditional human review).
2. A high-value claim (>$10k) triggers an interrupt and waits for a human decision via a FastAPI endpoint.
3. Crashing the process mid-claim and restarting resumes from the last checkpoint.
4. Every claim run is visible in LangSmith with named traces, metadata, and cost feedback.
5. The audit trail in Postgres contains a complete, timestamped record of all state transitions.
6. The Docker Compose stack starts all dependencies with a single command.
7. Two adjudication versions can be A/B tested against a LangSmith dataset with custom evaluator results.
8. PII detected on input is redacted and logged per guardrail rules.
9. Streaming endpoint pushes node-level status updates to a connected client.

## What a Lead AI Engineer Would Probe

### Deployment Considerations

- **Scaling:** How does the system handle 100+ concurrent claims? Each claim is a separate thread in LangGraph — the bottleneck is LLM inference (Ollama). Use a model server with request queuing and GPU sharing. Consider horizontal scaling of Ollama behind a load balancer, with claim-thread-to-Ollama-instance affinity.
- **Cold starts:** LangGraph graph compilation is cheap, but Ollama model loading takes seconds. Pre-warm models in Docker Compose with a `restart: always` health check that runs a dummy inference.
- **Database connection pooling:** Postgres checkpoint saver needs a connection pool. Use `asyncpg` connection pooling with max 20 connections. Monitor for connection leaks under load.

### Runtime Tuning

- **Timeouts per node:** `fraud_check_node` may need a longer timeout than `validate_node`. Set per-node timeouts via `NodeInterrupt` or a wrapper `@traceable` function with `asyncio.wait_for`.
- **Retry strategies:** Use exponential backoff with jitter for transient LLM errors. Max 3 retries per node. After 3 failures, route to human review with a "system error" flag.
- **Checkpoint pressure:** Every node checkpoint writes to Postgres. Under high throughput, buffer checkpoints in memory and flush every N nodes or every 500ms, whichever comes first. Acceptable tradeoff: at most 1 node of lost work on crash.
- **Streaming backpressure:** WebSocket clients that cannot keep up should be disconnected. Use a bounded queue per connection with a timeout.

### Modeling Choices & Tradeoffs

Read the synthesis posts in `posts/series-7-tradeoff-synthesis/` for broader context:

- **Single graph vs. sub-graphs for each claim stage:** A single StateGraph is simpler to trace and debug. Sub-graphs give you isolation (each stage has its own state namespace). The tradeoff: sub-graphs add complexity to parent-child state passing. Start with a single graph; refactor to sub-graphs when you need to run stages in parallel.
- **Synchronous vs. async nodes:** LangGraph supports both. Use async nodes for I/O-bound work (LLM calls, DB writes). Use sync nodes for CPU-bound PII regex scanning (but wrap in `asyncio.to_thread` to avoid blocking the event loop).
- **One LLM call per node vs. multi-step tool use per node:** The `adjudicate_node` could be a single LLM call (cheap, fast) or a tool-using agent that retrieves policy docs and calculates benefit limits (more accurate, slower, costlier). Let the claim value drive the choice: low-value claims get a single call; high-value claims get the full tool-using agent.
- **PII guardrail: built-in vs. external service:** An external PII service (e.g., Microsoft Presidio as a microservice) decouples the concern and can be scaled independently. A built-in solution (spaCy + regex) eliminates a network hop. For air-gapped deployment, built-in wins. For a cloud deployment, external service is cleaner.
- **LangSmith SaaS vs. self-hosted:** SaaS reduces operational burden and gives you the full evaluation UI. Self-hosted gives you data sovereignty — critical for healthcare compliance. The codebase should support both via environment variables with no code changes.

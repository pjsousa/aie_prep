# Foundation — Health Claims Processing System — Exercise 1

## Objective

Build a minimal, synchronous, single-process health claims processing agent using a basic agent loop with a local LLM (Ollama). By the end of this exercise, you will have a working system that can ingest a claim, classify its type, run basic fraud heuristics, and output a decision — all in memory, with no frameworks, no concurrency, and no persistence.

This is the ground floor. Everything in Exercises 2 and 3 will be motivated by what breaks here.

## Background & Motivation

Health claims processing is a classic document-intelligence workflow that spans ingestion, classification, fraud detection, policy validation, and payment orchestration. In a real FTSE 100 insurer, this pipeline handles millions of claims per day across private, employer, and government schemes.

At Exercise 1, we deliberately ignore almost all of that complexity. The goal is to build the smallest possible agent that still does something useful — so you understand the agent loop as a first principle before any framework abstractions layer on top. Every blog post in the `posts/series-1-agent-architecture/` directory describes patterns that this exercise intentionally omits (structured output, memory, guardrails, multi-agent delegation). You will add them in later exercises.

**What this level ignores on purpose:**
- No async / concurrency (single-threaded synchronous loop)
- No structured output validation (raw LLM string parsing)
- No persistent storage (everything is in-memory dicts and lists)
- No audit trail or observability
- No guardrails (input sanitisation or output validation)
- No framework (no LangGraph, no CrewAI, no OpenAI Agents SDK)
- No error recovery or retry logic

The bottleneck is deliberate: this design saturates at 2–3 concurrent claims. Processing time balloons under load because every claim blocks the thread. There is no way to scale horizontally, no way to recover from partial failures, and no way to inspect what the agent decided after the process exits. These pain points will define Exercise 2.

## System Specification

### Functional Requirements

- **Claim ingestion:** Accept a claim as a Python dict with fields: `claim_id`, `patient_id`, `provider_id`, `claim_type` (free text like "pre-auth", "reimbursement", "denial"), `amount_cents`, `date_of_service`, `diagnosis_code`.
- **Claim classification:** Use the LLM (Ollama) to classify each claim into exactly one of three categories: `pre_auth`, `reimbursement`, `denial`. The LLM should also extract a confidence score and a brief rationale.
- **Basic fraud check:** Apply hard-coded heuristic rules against every claim:
  - Duplicate check: has this `claim_id` been seen before?
  - Amount threshold: flag any claim where `amount_cents > 10_000_00` (i.e. £10,000).
  - Provider velocity: flag if the same `provider_id` appears more than 3 times in the in-memory store within a 60-second sliding window (simulate with a counter — real time is not required).
- **Decision output:** For each claim, produce a final decision dict: `claim_id`, `classification`, `fraud_flags` (list of strings), `decision` (one of `"approved"`, `"flagged_for_review"`, `"denied"`), `rationale` (string from the LLM).

### Non-Functional Requirements

- **Throughput:** Process 1 claim per LLM call (no batching). Target: ~5 seconds per claim on a consumer-grade machine with Ollama running a 7B-parameter model.
- **Latency:** Each claim must be processed synchronously — the caller waits for the full pipeline.
- **Reliability:** Zero (no retries, no error handling — this is intentional).

### Constraints

- Single Python process, no web framework (no FastAPI, no Flask).
- No external dependencies beyond the `ollama` Python library (`pip install ollama`) and the Python standard library.
- In-memory state only — all claim data, decisions, and provider counters live in Python dicts. When the process exits, everything is lost.
- Ollama must be running locally (`ollama serve`) with a model pulled (e.g. `ollama pull llama3.2` or `ollama pull mistral`).
- No database, no message queue, no cache.

## Step-by-Step Exercise Guide

### Step 1 — Set up project structure and Ollama local LLM

Create a project directory with a flat structure:

```
health-claims-agent/
├── main.py
├── agent.py
├── classifier.py
├── fraud.py
├── store.py
├── prompts.py
├── requirements.txt
└── README.md
```

**What to implement:**
- `requirements.txt` with `ollama` as the sole dependency.
- Verify Ollama is running by making a Python script that sends a simple prompt (e.g. "Hello, respond with the word 'ready'") to `ollama.chat()` and prints the response.

**Key decisions:**
- Which Ollama model to use. Prefer a small, fast model like `llama3.2:3b` or `mistral:7b` for development. Document the choice and the `ollama pull` command in your README.
- How to structure your `ollama.chat()` wrapper. You will call it dozens of times — a thin helper function keeps the code DRY.

**Concepts to study:**
- `posts/series-1-agent-architecture/s01e01-agent-loop.md` — the core loop pattern this entire exercise builds on. Pay special attention to the four phases: Reason, Decide, Act, Repeat.
- `posts/series-1-agent-architecture/s01e02-tool-calling-vs-function-calling.md` — we are not using tool calling in this exercise (raw prompt-based decisions only), but understanding the distinction is essential for later exercises.

---

### Step 2 — Implement a basic agent loop

In `agent.py`, implement a function `run_agent(system_prompt: str, user_message: str) -> dict` that encapsulates the simplest possible agent loop:

1. Build a messages list from the system prompt and user message.
2. Call `ollama.chat()` with the messages.
3. Parse the response text.
4. Return the parsed result.

**What to implement:**
- A stateless loop function — one call, one response. No tool calling, no multi-turn reasoning, no memory.
- The loop should accept a `system_prompt` parameter so different steps in the pipeline can inject different instructions.

**Key decisions:**
- How do you detect whether the LLM produced a valid response vs. hallucinated garbage? At this level, you don't — accept whatever string comes back and handle parsing failures in the caller.
- Temperature setting: start with `temperature=0.0` for deterministic classification. Note in a comment that this trades creativity for consistency.

**Concepts to study:**
- `posts/series-1-agent-architecture/s01e01-agent-loop.md` — read the full post. Identify which parts of the loop you implement here vs. which parts you skip (tool execution, multi-turn, termination conditions).
- `posts/series-1-agent-architecture/s01e03-react-pattern.md` — the ReAct pattern is overkill for this exercise, but read the first section to understand what you are intentionally omitting (Thought/Action/Observation cycles).

---

### Step 3 — Build a simple claim classifier

In `classifier.py`, implement a function `classify_claim(claim: dict) -> dict` that:

1. Builds a system prompt (prompt templates live in `prompts.py` — see Step 6) instructing the LLM to classify the claim as `pre_auth`, `reimbursement`, or `denial`.
2. Calls `run_agent()` with the claim details serialised into the user message.
3. Parses the LLM's response — naive string parsing (look for keywords like `"classification": "pre_auth"`).
4. Returns a dict with `classification`, `confidence` (float, extracted from LLM output), and `rationale` (string).

**What to implement:**
- A prompt template that includes examples (few-shot) for each claim type.
- A parser that handles the LLM's raw text output. Do not enforce schema — just use regex or `json.loads()` wrapped in a try/except.
- Edge cases: what if the LLM returns a classification that doesn't match any of the three types? Default to `"denial"` with a confidence of `0.0`.

**Key decisions:**
- Few-shot vs. zero-shot prompting. Which gives better accuracy for claim classification? Try both and document the difference.
- Raw parsing vs. structured output. You are explicitly choosing raw parsing here — `posts/series-1-agent-architecture/s01e07-structured-output.md` explains why this is fragile and how to fix it in Exercise 2.

**Concepts to study:**
- `posts/series-1-agent-architecture/s01e07-structured-output.md` — read the "The Problem" section to understand exactly why your naive parsing will fail in production. This motivates the structured output work in Exercise 2.
- `posts/series-1-agent-architecture/s01e10-customer-support-agent-showcase.md` — search for "classification" in this post to see how a production system routes between claim types.

---

### Step 4 — Implement basic fraud heuristics

In `fraud.py`, implement the three heuristic checks:

1. **Duplicate claim check:** Given a `claim_id`, check if it already exists in the in-memory claim store. Return `"DUPLICATE_CLAIM"` if found.
2. **Amount threshold check:** If `amount_cents > 10_000_00`, return `"AMOUNT_EXCEEDS_THRESHOLD"`.
3. **Provider velocity check:** Maintain a dict mapping `provider_id` to a list of timestamps (integers). If a provider has more than 3 claims in the last 60 units, return `"PROVIDER_VELOCITY_HIGH"`.

**What to implement:**
- Pure functions that operate on the in-memory state passed in from `store.py`.
- A function `run_fraud_checks(claim: dict, state: dict) -> list[str]` that runs all three checks and returns a list of fraud flag strings (empty list if none triggered).

**Key decisions:**
- How do you define "duplicate" — exact `claim_id` match, or also fuzzy matches on `patient_id + amount + date`? Start exact, note the limitation.
- Provider velocity window: use a simple monotonic counter (increment per claim) rather than real `time.time()` for reproducibility during testing.
- Fraud flags should be additive — a claim can have multiple flags. The decision logic in Step 5 uses the presence of flags to determine the outcome.

**Concepts to study:**
- `posts/series-1-agent-architecture/s01e08-input-output-guardrails.md` — fraud checks are a primitive form of output guardrail. Read the "Output Guardrails" section to understand what a real implementation would add (LLM-based fraud scoring, policy-as-code, model-graded evaluations).

---

### Step 5 — Wire up in-memory claim store and decision output

In `store.py`, implement a simple in-memory store:

```python
class ClaimStore:
    def __init__(self):
        self.claims: dict[str, dict] = {}          # claim_id -> claim
        self.decisions: dict[str, dict] = {}       # claim_id -> decision
        self.provider_counter: dict[str, int] = {} # provider_id -> count
```

In `main.py`, implement the orchestrator pipeline:

1. Define a list of sample claims (hard-coded, 5–10 examples with a mix of types, amounts, and providers).
2. Loop over each claim synchronously:
   - Store the raw claim.
   - Call `classify_claim(claim)`.
   - Call `run_fraud_checks(claim, store_state)`.
   - Combine classification + fraud flags into a final decision.
   - Store the decision.
   - Print the result to stdout.
3. At the end, print a summary: total claims, approved count, flagged count, denied count.

**Decision logic (implement in `main.py` or a small `decision.py`):**
- If any fraud flags are present → decision = `"flagged_for_review"`.
- Else if classification is `"denial"` → decision = `"denied"`.
- Else → decision = `"approved"`.

**What to implement:**
- The full synchronous pipeline from ingestion to output.
- A test harness (a list of claims defined in a Python list — no file I/O) that exercises all three classification paths and all three fraud heuristics.

**Key decisions:**
- Where does each responsibility live? `main.py` orchestrates, `agent.py` calls the LLM, `classifier.py` builds prompts and parses results, `fraud.py` checks heuristics, `store.py` holds state. Keep concerns separated — this makes Exercise 2's refactoring much easier.
- Decision logic is currently a simple if/else. Document that this is a stub — a real system would use a rules engine or an LLM grader.

**Concepts to study:**
- `posts/series-1-agent-architecture/s01e05-orchestrator-worker-pattern.md` — your `main.py` is a primitive orchestrator. Read the first section ("The Pattern") to understand the topology you are approximating and where it will scale.

---

### Step 6 — Add basic prompt templates for each claim type

In `prompts.py`, define prompt templates as Python f-string constants:

- `CLASSIFIER_SYSTEM_PROMPT`: Instructs the LLM to classify claims into one of three types. Include a JSON format example and 2–3 few-shot examples per type.
- `CLASSIFIER_USER_PROMPT_TEMPLATE`: A template that takes a `claim` dict and serialises it into a user message.

**What to implement:**
- At least 3 few-shot examples per claim type (9 total). Each example should include a realistic claim and the expected classification output.
- Instructions that ask the LLM to output JSON with keys `classification`, `confidence`, and `rationale`. Do not enforce this — the instruction is a hint, not a constraint.

**Key decisions:**
- How many few-shot examples are enough? Start with 3 per class. If the LLM misclassifies, add more examples for the problematic class.
- How do you handle the LLM not following the JSON format? Your parser in `classifier.py` must handle both JSON and free-text responses. This is painful — `posts/series-1-agent-architecture/s01e07-structured-output.md` will show you the proper solution in Exercise 2.

**Concepts to study:**
- `posts/series-1-agent-architecture/s01e07-structured-output.md` — read the full post now, even though you are not implementing it. It directly addresses the prompt-template problem you are about to hit.
- `posts/series-1-agent-architecture/s01e10-customer-support-agent-showcase.md` — search for "system prompt" to see how a production system manages prompt templates with versioning and testing.

---

## Bottleneck & Reflection Questions

After you have the system running, run through these scenarios and answer the questions. Your answers will directly motivate Exercise 2.

### Scenario A: Two claims arrive at the same time

Your current `main.py` processes claims in a `for` loop. What happens to the second claim while the first is waiting for the LLM response? How would you model this if claims arrived via an HTTP endpoint instead of a hard-coded list?

### Scenario B: The LLM returns garbage

Run the pipeline 20 times. How many classification outputs are not valid JSON? How many have `classification` set to a value outside the three allowed types? What does your system do in those cases — does it crash, silently default, or propagate the bad data?

### Scenario C: Process 10 claims then kill the process

What state is lost? If the power goes out after claim 5 of 10, how do you know which claims were processed and what decisions were made? What would you need to add for crash recovery?

### Scenario D: The fraud check needs a new rule

Your compliance team asks you to add a rule: "flag any claim where the diagnosis code is in a list of 50 high-risk codes." How many files do you need to modify? How do you deploy this change without restarting the process? What if the list comes from an external API?

### Scenario E: One claim takes 30 seconds

A complex pre-auth claim triggers four LLM calls because the model keeps returning malformed JSON. While the agent retries (or hangs), nine other claims are waiting. Can you measure this with a timer? What is your p99 latency for the batch?

### Scenario F: Interview framing

An interviewer asks: *"How would you scale this to 10,000 claims per hour?"* What are the first three bottlenecks you point to? What architectural changes do you propose? What is the minimum change that gets you from 3 concurrent claims to 30?

### Cross-reference with blog posts

- Your single-threaded bottleneck is the exact problem that `posts/series-3-async-python/s03e01-concurrent-llm-calls-asyncio-gather.md` solves. Read the "The Problem" section after you feel the pain of Scenario A.
- Your fragile JSON parsing is the exact problem that `posts/series-1-agent-architecture/s01e07-structured-output.md` solves. After Scenario B, read the full post.
- Your lost state on process exit is the exact problem that `posts/series-1-agent-architecture/s01e06-agent-memory-patterns.md` addresses. After Scenario C, read the "Buffer Memory" section.

## Success Criteria

You are done with Exercise 1 when all of the following are true:

1. **Pipeline runs end-to-end.** Running `python main.py` processes 10 hard-coded claims and prints a result for each one, plus a summary line.

2. **All three claim types are exercised.** Your test data includes at least 2 pre-auth, 2 reimbursement, and 2 denial claims. Each is classified correctly without manual prompt tweaking per claim.

3. **All three fraud heuristics trigger at least once.** Your test data includes a duplicate claim, a claim over £10,000, and a provider with more than 3 claims.

4. **The decision logic is correct.** Every claim with a fraud flag gets `"flagged_for_review"`. Every denial without flags gets `"denied"`. Everything else gets `"approved"`.

5. **You can articulate every bottleneck.** Without looking at this document, you can list at least 5 things that break under load and explain why each one matters in a production health claims system.

6. **You have read the required posts.** You can summarise the agent loop (s01e01), the tool-calling distinction (s01e02), the structured output problem (s01e07), and the orchestrator-worker pattern (s01e05) from memory.

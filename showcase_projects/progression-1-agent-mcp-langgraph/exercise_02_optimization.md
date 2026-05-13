# Optimization — Health Claims Processing System — Exercise 2

## Objective

Refactor the synchronous single-agent spike from Exercise 1 into an MCP-based architecture with async concurrency. By the end of this exercise you will have a working MCP server exposing claim processing tools (classify, fraud check, adjudicate), connected to a LangGraph host that orchestrates parallel claim workflows with rate-limited, timed-out LLM calls.

You will learn how to decompose a monolithic agent loop into MCP primitives (tools vs resources), choose an appropriate transport, wire MCP into LangGraph, and apply industrial async patterns (TaskGroup, Semaphore, timeout) against Ollama.

## Background & Motivation

Exercise 1 produced a working synchronous agent that processed one claim at a time. Its bottlenecks are clear:

- **Serial processing** — each claim waits for the previous one to finish, making throughput O(n) wall-clock.
- **Tight coupling** — classifier, fraud-check, and adjudicator logic lives inline or in ad-hoc functions with no clear service boundary.
- **No rate limiting** — LLM calls fire as fast as the loop can go, risking Ollama saturation or dropped requests.
- **No timeouts** — a hung Ollama call blocks the entire pipeline indefinitely.
- **No failure isolation** — one bad claim crashes the whole batch.

Exercise 2 solves these by introducing **MCP as a service layer** around each claim operation, **async concurrency** to overlap claims, **rate limiting** via Semaphore, and **timeouts** via asyncio shields. The design intentionally avoids architectural overhauls — you keep a single-process, single-server topology. Observability, persistent state, audit trails, and cost tracking are deferred to Exercise 3.

## System Specification

### Functional Requirements

1. The system classifies a medical claim into a category (e.g., pharmacy, hospital, consult).
2. The system checks a claim for fraud indicators using an LLM.
3. The system adjudicates a claim (approve, reject, flag for review) based on classification + fraud score.
4. All three operations are exposed as **MCP tools** via a single FastMCP server.
5. A LangGraph host agent orchestrates the pipeline: classify → fraud check → adjudicate, with the ability to fan out across multiple claims concurrently.
6. The system uses Ollama (local) as the LLM backend — no cloud API keys required.
7. Rate limiting caps concurrent Ollama requests.
8. Each pipeline step enforces a timeout; a timeout triggers a configurable fallback (e.g., default category, "flag_for_review" adjudication).

### Non-Functional Requirements

| Attribute | Target |
|-----------|--------|
| Concurrent claims in flight | 10 |
| P95 latency per claim (three LLM hops) | < 30 s on consumer hardware |
| Max concurrent Ollama calls | 4 (Semaphore) |
| Per-step timeout | 15 s |
| Failure mode | Isolated per-claim — one failure does not block others |
| Transport | Single stdio connection (justification in Step 3) |

### Constraints

- Single-process Python application — no container orchestration, no message queue, no separate microservices.
- All data remains in-memory (Exercise 1's ClaimStore) — no database for this exercise.
- Ollama must be run locally or via Docker — no external API dependencies.
- The solution must not introduce any web framework (Flask, FastAPI) beyond FastMCP's own transport layer.
- Keep the same claim data model from Exercise 1.

## Step-by-Step Exercise Guide

### Step 1: Study the MCP Primer and FastMCP Setup

**What to implement:** Read the blog posts that introduce MCP and FastMCP. No code yet.

**Concepts to study:**
- `posts/series-2-mcp/s02e02-building-first-mcp-server-fastmcp.md` — How to scaffold a FastMCP server, define tools, run with `mcp run`.
- `posts/series-2-mcp/s02e03-mcp-primitives-tools-resources-prompts.md` — The conceptual difference between tools (actions that mutate or compute) and resources (data that is read).

**Key decisions to make:**
- Decide where each function from Exercise 1 sits. As a hint: classification, fraud check, and adjudication are *computations with side effects* (they call an LLM and produce a result) — they belong as **tools**, not resources. The claim store itself could be exposed as a **resource** (read-only access to claim data), but that is optional for this exercise.

---

### Step 2: Refactor Claim Functions into MCP Tools

**What to implement:** Take your three core functions from Exercise 1 — `classify_claim`, `fraud_check_claim`, `adjudicate_claim` — and register them as `@mcp.tool()` decorated functions in a new `mcp_server.py`.

**Concepts to study:**
- `posts/series-2-mcp/s02e02-building-first-mcp-server-fastmcp.md` sections on `@mcp.tool()` and argument schemas.
- `posts/series-2-mcp/s02e07-mcp-universal-service-layer.md` — The pattern of MCP as a thin wrapper around a domain service. Your domain functions should remain pure; the tool functions are the adapter layer.

**Scaffolding hints:**
```python
# mcp_server.py
from fastmcp import FastMCP
from domain import ClaimClassifier, FraudDetector, Adjudicator
from models import Claim

mcp = FastMCP("claims-processor")

@mcp.tool()
def classify_claim(claim_id: str, description: str) -> str:
    ...

@mcp.tool()
def fraud_check_claim(claim_id: str, description: str) -> dict:
    ...

@mcp.tool()
def adjudicate_claim(claim_id: str, classification: str, fraud_result: dict) -> str:
    ...
```

**Key decisions to make:**
- Should each tool call Ollama directly, or should Ollama calls be abstracted behind a service class? Consider testability — a service class that accepts a pluggable LLM client makes Step 6 (rate limiting) easier.

---

### Step 3: Choose Transport — stdio vs SSE

**What to implement:** Decide on the transport and configure it. No code beyond `mcp.run(transport=...)`.

**Concepts to study:**
- `posts/series-2-mcp/s02e04-stdio-vs-sse-transport.md` — stdio uses stdin/stdout (subprocess), SSE uses HTTP (server-sent events).

**Key decisions to make:**
- You are building a **single-process** system where the host (LangGraph) and the MCP server live in the same process tree. The blog post explains that stdio is ideal for local, single-process topologies — it avoids port conflicts, auth overhead, and network latency. SSE is warranted when the MCP server runs as a separate network service (e.g., in a container that is shared across teams).
- **Chosen transport: stdio.** Justification: single-process architecture, zero network configuration, simpler failure handling in development, alignment with the constraint against architectural overhaul.

---

### Step 4: Add Async Concurrency with TaskGroup

**What to implement:** Create a `ClaimProcessor` orchestrator that uses `asyncio.TaskGroup` to process multiple claims concurrently. Each claim's pipeline (classify → fraud_check → adjudicate) may remain sequential within the claim, but multiple claims run in parallel.

**Concepts to study:**
- `posts/series-3-async-python/s03e01-concurrent-llm-calls-asyncio-gather.md` — Pattern for firing concurrent LLM calls. Note: `gather` is simpler but lacks structured cancellation.
- `posts/series-3-async-python/s03e06-taskgroup-vs-asyncio-gather.md` — Why TaskGroup is preferred for production: it cancels all tasks on the first failure, preventing orphaned claims from holding resources.

**Scaffolding hints:**
```python
# orchestrator.py
async def process_claims(claims: list[Claim]) -> list[ClaimResult]:
    async with asyncio.TaskGroup() as tg:
        tasks = [tg.create_task(process_single_claim(c)) for c in claims]
    return [t.result() for t in tasks]
```

**Key decisions to make:**
- Should each claim's internal steps (classify → fraud → adjudicate) also be parallelized? Generally no — the steps are sequential dependencies. However, within the fraud check, if there are independent sub-checks, they could be gathered.
- Must your MCP client calls be async? Yes — `mcp.call_tool()` is an async function. Your tool implementations must be `async def` or use `run_sync` wrappers.

---

### Step 5: Connect MCP Server to LangGraph

**What to implement:** Create a LangGraph state graph that connects to the MCP server via stdio, defines a state schema with a claims list, and uses nodes that call each MCP tool. The graph replaces Exercise 1's monolithic agent loop.

**Concepts to study:**
- `posts/series-2-mcp/s02e05-connecting-mcp-langgraph.md` — How to use `MCPAgent` or the stdio client adapter in LangGraph to discover and invoke MCP tools.
- `posts/series-2-mcp/s02e06-connecting-mcp-openai-agents-sdk.md` — While this covers OpenAI Agents SDK, the transport-agnostic principle applies: your graph should not hardcode the MCP tool list; it should discover tools from the server.

**Scaffolding hints:**
```python
# graph.py
from langgraph.graph import StateGraph
from mcp import StdioServerParameters

server_params = StdioServerParameters(
    command="uv", args=["run", "mcp_server.py"]
)

class ClaimState(TypedDict):
    claims: list[Claim]
    results: list[ClaimResult]

# Nodes: classify -> fraud_check -> adjudicate
# Each node calls the corresponding MCP tool via an MCP client connection
```

**Key decisions to make:**
- Should the graph open one MCP client connection and reuse it across nodes, or open/close per node? The blog post recommends a single client connection managed via the graph's lifecycle hooks for efficiency.
- Where does the async concurrency (TaskGroup) live — inside a graph node, or does the graph fan out via a single node that contains the TaskGroup? The hint: treat the LangGraph node as the entry point that internally fans out, keeping the graph structure simple.

---

### Step 6: Add Rate Limiting with asyncio.Semaphore

**What to implement:** Wrap every Ollama LLM call with an `asyncio.Semaphore(4)` so that no more than 4 concurrent calls hit Ollama at once, regardless of how many claims are in flight.

**Concepts to study:**
- `posts/series-3-async-python/s03e03-rate-limiting-asyncio-semaphore.md` — Semaphore pattern with `async with semaphore:`, integration into a service class, and handling the case where the semaphore wait queue grows unboundedly (with a hint toward backpressure for Exercise 3).

**Scaffolding hints:**
```python
# llm_client.py
class OllamaClient:
    def __init__(self, max_concurrent: int = 4):
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._client = AsyncOllama(...)

    async def generate(self, prompt: str) -> str:
        async with self._semaphore:
            return await self._client.chat(...)
```

**Key decisions to make:**
- Is the Semaphore global or per-tool? A global Semaphore is simpler and correctly limits total Ollama load regardless of which tool triggers the call.
- How does the Semaphore interact with timeouts (Step 7)? A task that acquires the Semaphore then times out must release the Semaphore. TaskGroup handles this correctly: when a task is cancelled, the `async with self._semaphore` context manager exits and releases the slot.

---

### Step 7: Add Timeouts with asyncio.timeout / asyncio.wait_for

**What to implement:** Wrap each of the three pipeline steps (classify, fraud check, adjudicate) in a 15-second timeout. Use `asyncio.timeout()` (Python 3.11+) or `asyncio.wait_for()`. If a step times out, return a sensible default rather than crashing the claim.

**Concepts to study:**
- `posts/series-3-async-python/s03e04-timeout-cancellation-patterns.md` — Timeout patterns, `asyncio.timeout` vs `wait_for`, shielding critical sections with `asyncio.shield()`, and the difference between soft and hard timeouts.

**Scaffolding hints:**
```python
async def process_single_claim(claim: Claim) -> ClaimResult:
    try:
        async with asyncio.timeout(15):
            classification = await mcp_client.call_tool("classify_claim", ...)
    except asyncio.TimeoutError:
        classification = "unknown"   # fallback default
        log_warning(f"Claim {claim.id}: classify timed out")
    ...
```

**Key decisions to make:**
- Should the timeout wrap the entire claim pipeline or each step individually? Individual per-step timeouts limit blast radius and allow partial results — a claim whose classification timed out can still be adjudicated as "flag_for_review."
- What should the fallback values be? The blog post discusses domain-meaningful fallbacks: an "unknown" classification, a "no_fraud_indicators" fraud result, and a "flag_for_review" adjudication outcome.

---

### Step 8: Handle Failure Modes — Retries, Error Mapping, Auth

**What to implement:** Add retry logic for transient Ollama failures (connection resets, 503s), map MCP tool errors to domain errors, and configure minimal auth (e.g., a static API token passed via stdio environment variables).

**Concepts to study:**
- `posts/series-2-mcp/s02e09-failure-modes-mcp.md` — Auth strategies for MCP (bearer token, env-based), rate limit error codes, retry with exponential backoff, and structured error responses from tools.

**Scaffolding hints:**
```python
# Retry decorator for Ollama calls
@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
async def generate_with_retry(self, prompt: str) -> str:
    async with self._semaphore:
        async with asyncio.timeout(15):
            return await self._client.chat(...)

# Tool errors should return structured dicts, not raise raw exceptions
@mcp.tool()
async def fraud_check_claim(claim_id: str, description: str) -> dict:
    try:
        result = await fraud_detector.check(description)
        return {"status": "ok", "fraud_score": result.score, "indicators": result.indicators}
    except OllamaConnectionError:
        return {"status": "error", "fraud_score": 0.0, "indicators": [], "error": "llm_unavailable"}
    except TimeoutError:
        return {"status": "error", "fraud_score": 0.0, "indicators": [], "error": "timeout"}
```

**Key decisions to make:**
- Should retries reset the 15-second per-step timeout, or should the timeout include retry time? The blog post recommends the timeout wrapping the entire attempt *including* retries, so that a cascade of retries does not cause unbounded latency.
- Auth: For stdio transport, the simplest mechanism is an environment variable passed through `StdioServerParameters.env`. This mirrors how you'd pass a bearer token in SSE. Implement `MCPAuthMiddleware` or check `os.environ["MCP_API_KEY"]` inside tool functions.

---

## Bottleneck & Reflection Questions

1. **Observability:** When a claim times out or fails, how do you trace which step failed and why? There is no structured logging, tracing (OpenTelemetry), or dashboard. How would you debug a claim that silently falls through to a default adjudication?

2. **Audit trail:** All claim state lives in-memory. If the process crashes, every in-flight claim and its partial results are lost. There is no durable audit log of who adjudicated what and when.

3. **State persistence:** Exercise 1's in-memory ClaimStore is still here. What happens to results after the LangGraph run finishes? There is no database for querying claim history, no replay capability.

4. **Cost tracking:** Each claim makes up to 3 LLM calls. With 10 concurrent claims that is 30 concurrent calls (before rate limiting). You have no tracking of token usage, cost per claim, or aggregate spend. How would you answer the question "How much did yesterday's claims cost in LLM inference?"

5. **Single-process scaling:** MCP over stdio ties the host and server to one process. If the MCP server needs to scale independently (e.g., handle requests from multiple teams), you would need SSE transport and a process manager. What changes would that require?

6. **Backpressure:** The Semaphore sets a hard cap of 4 concurrent Ollama calls, but there is no mechanism to reject or queue claims once the system is saturated. A burst of 100 claims would all wait in the Semaphore queue, consuming memory and delaying all processing. How would you implement a circuit breaker or admission control?

7. **Configuration:** Timeouts, rate limits, retry counts, fallback values, and model names are hardcoded or scattered across files. How would externalizing these into a `config.toml` or environment variables change the system's maintainability?

## Success Criteria

- [ ] A single `mcp_server.py` that can be started with `mcp run mcp_server.py` and exposes three tools: `classify_claim`, `fraud_check_claim`, `adjudicate_claim`.
- [ ] A LangGraph state graph that connects to the MCP server via stdio, defines a state with `claims: list[Claim]`, and processes them through the three MCP tools in sequence.
- [ ] Concurrent claim processing via `asyncio.TaskGroup` — at least 10 claims can be processed in parallel, verified by a test script that submits 10 claims and measures wall-clock time < 3× the slowest single-claim time.
- [ ] Rate limiting: no more than 4 concurrent Ollama requests, verified by monitoring Ollama's active request count during a batch run.
- [ ] Per-step timeout of 15 seconds, verified by injecting a prompt that causes Ollama to stall (e.g., an unrealistically long generation) and observing a fallback result within 20 seconds.
- [ ] Retry logic: at least 2 retries with exponential backoff for transient Ollama failures, verified by temporarily stopping and restarting the Ollama container during processing.
- [ ] Error mapping: all MCP tool calls return structured dicts with a `status` field (`"ok"` or `"error"`) and never raise raw exceptions to the LangGraph runtime.
- [ ] Auth: the MCP server rejects requests that do not pass a configured `MCP_API_KEY` environment variable.
- [ ] All blog posts listed in the specification have been read, and the solution's architecture decisions reference specific posts as rationale.

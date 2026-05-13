# Exercise Writer Prompt: Health Claims Processing System

## Context

You are acting as a technical exercise designer for an engineering blog series focused on Python and LangGraph/LangSmith/MCP in the context of FTSE 100 Hyper-automation. The reader is a Tech Lead (Backend) preparing for Lead-level interviews for Lead AI Engineer positions.

You have access to:
- `posts/` — articles covering the blog's knowledge blocks
- `artifacts/blog-plan.md` — the full editorial plan, including block topics and learning objectives

The two primary knowledge blocks to draw from are:
1. **MCP — Model Context Protocol (Blocks 1.1/3.1)** — MCP server design, tool vs resource decisions, stdio/SSE transport, framework-agnostic service layer, failure modes, auth, rate limiting
2. **LangGraph + LangSmith (Block 2.0)** — StateGraph, nodes/edges/conditional routing, agent executor, tool node, checkpointing/memory, human-in-the-loop interrupts, multi-agent supervision, Pydantic structured output, streaming, tracing, evaluation datasets, custom evaluators, guardrails with feedback

---

## Task

Design **3 progressive exercise plans** for building a **Health Claims Processing System** capable of **10 concurrent claim handlers with full audit trail**.

You are **not** building the service. You are writing structured, self-contained exercise descriptions that guide the reader to build it themselves — progressing from naive spike to production-grade.

The progression philosophy:
- **Exercise 1:** A technical spike covering ALL knowledge blocks at a basic level — get something working end-to-end with simple patterns
- **Exercise 2:** Build toward MCP — refactor the spike into an MCP-based architecture with async concurrency
- **Exercise 3:** Build toward LangGraph + LangSmith — full state machine, production observability, cost tracking, audit compliance

---

## Output Requirements

Create **3 separate Markdown files** inside `showcase_projects/`:

### `exercise_01_foundation.md` — Foundation-Level Implementation (Technical Spike)
- Workable but breakable under load
- Uses straightforward, idiomatic Python (no exotic optimizations)
- A solid practitioner should be able to understand and implement it
- Deliberately introduces bottlenecks that become obvious under stress
- Covers ALL knowledge blocks at a basic/simplified level:
  - Simple agent loop (no framework))
  - Basic LLM calls via Ollama (local))
  - Synchronous claim processing
  - Simple fraud check logic
  - In-memory state, no persistence
  - No audit trail, no observability

### `exercise_02_optimization.md` — Optimization-Level (MCP Integration)
- Starts from the foundation implementation
- Focuses purely on code-level optimizations a strong senior engineer would apply
- Introduces advanced Python concepts, performance patterns, memory/contention awareness
- References concepts from **MCP (Blocks 1.1/3.1)** specifically:
  - Refactor claims functions into MCP tools/resources
  - Use FastMCP to build a claims MCP server
  - Choose between tool vs resource for different claims operations
  - Add async concurrency with asyncio for parallel claim handling
  - Connect MCP server via LangGraph
  - Handle failure modes (rate limiting, auth, errors)
- No architectural overhaul — same structure, better code

### `exercise_03_production.md` — Production-Grade System (LangGraph + LangSmith)
- Starts from the optimized version
- Elevates to a system a Lead AI Engineer could probe deeply without finding major gaps
- Covers observability, Python runtime tuning, operational concerns, and design tradeoffs
- References concepts from **LangGraph + LangSmith (Block 2.0)** specifically:
  - Full LangGraph StateGraph with conditional routing (claim → validate → fraud check → adjudicate → approve/reject → human review)
  - Checkpointing with SQLite/Postgres persistence (Dockerized)
  - Human-in-the-loop interrupts for high-value claims
  - Pydantic structured output for claim schemas
  - LangSmith tracing for every decision
  - Cost tracking per claim decision
  - Audit-compliant logging and persistence
  - Custom evaluators for claim quality
  - Guardrails for PII detection and compliance
  - Docker Compose for local dependencies (Ollama, Postgres)
- Should anticipate and address grilling questions a Lead AI Engineer would ask

---

## Format for Each Exercise File

Each file must include the following sections:

```
# [Level] Health Claims Processing System — Exercise

## Objective
What the engineer will build and learn.

## Background & Motivation
Why this design exists at this level. What problems it solves and what it ignores.

## System Specification
- Functional requirements
- Non-functional requirements (throughput, latency targets)
- Constraints (e.g., single process, no external dependencies, etc.)

## Step-by-Step Exercise Guide
Numbered steps the engineer follows to implement the system.
Each step includes:
- What to implement
- Key decisions to make (with hints, not spoilers)
- Concepts to study from the relevant blog posts

## Bottleneck & Reflection Questions
Questions that reveal where this level breaks down (sets up the next exercise).

## Success Criteria
How the engineer knows they're done.
```

---

## Constraints

- Each exercise must be self-contained and progressively build on the prior one
- Do **not** provide solution code — provide clear specs, scaffolding hints, and guiding questions
- Tie each exercise explicitly to specific concepts from the referenced blog posts in `posts/`
- Target audience vocabulary: professionals with solid Python fundamentals
- Prefer local/Dockerized dependencies over cloud services (Ollama for LLM, SQLite/Postgres in Docker, etc.)
- Each exercise should take roughly 2-4 hours to complete for a Lead-level engineer

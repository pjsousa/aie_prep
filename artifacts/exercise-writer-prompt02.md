# Exercise Writer Prompt — Progression 2: OpenAI SDK → CrewAI → Synthesis

## Context

You are acting as a technical exercise designer for an engineering blog series focused on Python and AI agent frameworks in the context of FTSE 100 Hyper-automation. The reader is a Tech Lead (Backend) preparing for Lead-level interviews for Lead AI Engineer positions.

You have access to:
- `posts/` — articles covering the blog's knowledge blocks
- `artifacts/blog-plan.md` — the full editorial plan

The three knowledge blocks to draw from are:
1. **OpenAI Agents SDK (Block 2.1)** — Agent loop, handoffs, guardrails, tool calling, function tool vs hosted tool, tracing, comparison with LangGraph
2. **CrewAI (Block 3.0)** — Agents with roles/goals/backstories, tasks, sequential vs hierarchical processes, crew kickoff, tool integration, callbacks, comparison with LangGraph and AutoGen
3. **Tradeoff Synthesis (Block 3.2)** — Framework decision matrix across 5 axes: state management, complexity ceiling, observability, production readiness, MCP support. Mock interview prep.

---

## Task

Design **3 progressive exercise plans** for building a **Health Claims Processing System** (same domain as Progression 1) capable of **10 concurrent claim handlers with full audit trail**.

You are writing structured, self-contained exercise descriptions — not building the service.

The progression:
- **Exercise 1:** Foundation spike using OpenAI Agents SDK — single agent with handoffs, tool calling, guardrails
- **Exercise 2:** Optimization — refactor into CrewAI multi-agent crew with roles, hierarchical process
- **Exercise 3:** Production-grade — framework decision matrix, architectural blueprint for coexisting frameworks, mock interview prep

---

## Output Requirements

Create **3 separate Markdown files** inside `showcase_projects/progression-2-sdk-crewai-synthesis/`:

### `exercise_01_foundation.md` — OpenAI Agents SDK Spike
- Workable but limited — single-agent with handoffs
- Uses OpenAI Agents SDK with local Ollama as the LLM backend
- Covers:
  - Agent loop setup with the SDK
  - Handoffs between sub-agents (Claims Intake → Fraud Check → Adjudication)
  - Function tools for claims DB queries
  - Input/output guardrails for PII and compliance
  - Basic tracing
- Deliberate bottleneck: handoffs are simple and linear, no multi-agent coordination, no state persistence, no parallel processing

### `exercise_02_optimization.md` — CrewAI Multi-Agent
- Starts from the SDK foundation
- Refactors into CrewAI multi-agent crew with defined roles:
  - Claims Intake Agent (role, goal, backstory)
  - Fraud Analyst Agent
  - Adjudicator Agent
  - Compliance Auditor Agent
- Covers:
  - Task definitions with expected outputs
  - Sequential vs hierarchical process selection and justification
  - Tool integration for each agent
  - Crew kickoff and monitoring
  - Callbacks for observability
  - Comparison with LangGraph approach from Progression 1
- References: CrewAI block posts, LangGraph comparison post

### `exercise_03_production.md` — Tradeoff Synthesis & Interview Prep
- Produces the framework decision matrix comparing all 4 approaches:
  - LangGraph + MCP (from Progression 1)
  - OpenAI Agents SDK
  - CrewAI
  - Across 5 axes: state management, complexity ceiling, observability, production readiness, MCP support
- Covers:
  - Decision matrix with scenario-based recommendations
  - Architectural blueprint for a unified enterprise platform where all 4 coexist
  - Mock interview: "The Skeptical Architect" scenario from the coach report
  - Grilling questions and how to answer them
  - Talking point templates for the Lead AI Engineer interview
- References: Tradeoff Synthesis block, mock interview post, decision matrix post

---

## Format for Each Exercise File

Each file must include:

```
# [Level] Health Claims Processing System — Exercise N

## Objective

## Background & Motivation

## System Specification
- Functional requirements
- Non-functional requirements (throughput, latency targets)
- Constraints

## Step-by-Step Exercise Guide
Numbered steps with:
- What to implement
- Key decisions (with hints)
- Concepts to study from relevant blog posts in `posts/`

## Bottleneck & Reflection Questions (Exercises 1 & 2)
What breaks under load, what's missing.

## Success Criteria
```

For Exercise 3, replace Bottleneck & Reflection Questions with:
```
## Grilling Questions & Talking Points
Questions a Lead AI Engineer interviewer would ask, with hints on how to think about them.

## Decision Matrix Template
Framework comparison across the 5 axes.
```

---

## Constraints

- No solution code — only specs, hints, and guiding questions
- Each step must reference specific blog posts from `posts/` by file path
- Prefer local/Docker dependencies (Ollama for LLM, SQLite/Postgres in Docker)
- Exercise 3 should explicitly reference and compare with Progression 1's exercises

# Tasks in CrewAI: Descriptions and Expected Outputs

**Series:** CrewAI — Multi-Agent Orchestration  
**Reading time:** ~5 min  
**Target:** Lead AI Engineer — FTSE 100 Hyper-automation

---

In CrewAI, agents are the *who* and tasks are the *what*. If agents are the cast, tasks are the script — each task tells an agent what to do, what context to use, and what to produce.

Tasks are the edges in CrewAI's implicit execution graph. Unlike LangGraph where you explicitly draw edges between nodes, CrewAI infers the flow from task dependencies.

## The Task Primitive

```python
from crewai import Task

research_task = Task(
    description="""
    Research {lead_name} from {company_name}.

    1. Find the company's recent funding rounds and valuation
    2. Identify the decision-makers (CEO, CTO, VP Engineering)
    3. Check for recent news, product launches, or strategic shifts
    4. Summarize in a structured format
    """,
    expected_output="A structured research brief with sections: Company Overview, Funding, Key People, Recent News",
    agent=lead_researcher,
    context=[],
)
```

The `description` and `expected_output` fields serve different purposes:

- **`description`**: The instruction given to the agent. Templated with curly-brace variables, populated at crew kickoff from inputs.
- **`expected_output`**: The quality standard. The agent uses this to self-evaluate whether its output is complete. Also used downstream by dependent tasks.

## How Tasks Become the Implicit Graph

CrewAI determines execution order from three signals:

1. **Task dependencies** — If task B lists task A in its `context`, B waits for A.
2. **Process type** — Sequential runs tasks in declared order; hierarchical lets the manager decide.
3. **Agent assignments** — An agent can only work on one task at a time, so agent availability constrains scheduling.

```python
research_task = Task(...)
outreach_task = Task(
    description="Using the research brief, craft a personalized outreach email...",
    expected_output="A complete email draft with subject line, body, and signature",
    agent=outreach_writer,
    context=[research_task],
)
scheduling_task = Task(
    description="...",
    expected_output="...",
    agent=scheduler,
    context=[outreach_task],
)
```

This creates an implicit DAG:

```
research_task --> outreach_task --> scheduling_task
```

CrewAI resolves this at kickoff time. If tasks have no inter-dependencies, they can run in parallel (agents permitting).

## Task Context and Output Access

Accessing a previous task's output is done through the `context` parameter and template variables:

```python
scrape_task = Task(
    description="Scrape the company website for product info",
    expected_output="Raw markdown of product pages",
    agent=scraper,
)

summarize_task = Task(
    description="Summarize the scraped content",
    expected_output="A 3-paragraph summary of the company's product offering",
    agent=summarizer,
    context=[scrape_task],
)
```

Under the hood, CrewAI serializes each completed task's `output` field and injects it into the description template of dependent tasks.

## Production Task Patterns

### Parallel fan-out

```python
financial_research = Task(description="...", agent=lead_researcher)
tech_stack_research = Task(description="...", agent=tech_researcher)
cultural_research = Task(description="...", agent=cultural_analyst)

synthesis_task = Task(
    description="Synthesize research findings into unified profile",
    expected_output="A unified company profile",
    agent=synthesis_agent,
    context=[financial_research, tech_stack_research, cultural_research],
)
```

Three independent tasks run in parallel; the synthesis task waits for all three.

### Human review gate

```python
review_task = Task(
    description="Review the drafted email for compliance and quality",
    expected_output="APPROVED or REVISION_NOTES with specific feedback",
    agent=compliance_officer,
    human_input=True,
)
```

The `human_input=True` flag pauses execution and surfaces the task output for human review before proceeding.

## Task Output Object

Each task produces a `TaskOutput` with these attributes:

| Attribute | Type | Description |
|-----------|------|-------------|
| `description` | str | The original task description |
| `output` | str | The agent's final output |
| `raw_output` | str | Unprocessed agent response before framework formatting |
| `agent` | str | Name of the agent that executed it |
| `used_tools` | list[str] | Tools called during execution |

```python
result = crew.kickoff()
for task_result in result.tasks_output:
    print(f"[{task_result.agent}] {task_result.output[:100]}...")
```

## Common Pitfalls

### 1. Missing `expected_output`
Without an expected output, the agent has no quality target. The output becomes unfocused and varies between runs. Always specify what "done" looks like.

### 2. Overly long descriptions
A task description is an instruction, not a novel. Keep it focused. If a task needs 2000 words of instructions, split it into subtasks.

### 3. Forgetting `context`
If Task B needs Task A's output but you omit `context=[Task_A]`, the framework has no way to know. The agent will receive an empty template variable and produce poor results.

### 4. Circular dependencies
CrewAI will deadlock if Task A depends on Task B and Task B depends on Task A. The dependency resolution detects cycles and raises `CrewTaskDependencyError` at kickoff time.

## The Lead AI Engineer Takeaway

Tasks are CrewAI's mechanism for defining workflow without writing graph code. The tradeoff is simplicity versus expressiveness: you cannot represent complex conditional branches or loops (for that, you need LangGraph). But for linear and fan-out workflows — which cover 80% of multi-agent use cases — tasks are the cleanest abstraction available.

When asked in an interview: "How do you define a multi-agent workflow in CrewAI?" — your answer should trace the task definition pattern: description, expected_output, agent assignment, context dependencies. That's the complete mental model.

---

**Next in series:** *Process Flows: Sequential vs Hierarchical Crews*

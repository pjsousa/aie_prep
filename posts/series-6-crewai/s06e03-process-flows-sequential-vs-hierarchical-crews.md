# Process Flows: Sequential vs Hierarchical Crews

**Series:** CrewAI — Multi-Agent Orchestration  
**Reading time:** ~5 min  
**Target:** Lead AI Engineer — FTSE 100 Hyper-automation

---

CrewAI offers two built-in execution models for running multi-agent workflows: **sequential** and **hierarchical**. The choice between them shapes how tasks are assigned, how agents communicate, and how decisions are made.

This is the core architectural decision when building a CrewAI system — analogous to choosing between a pipeline and a manager in human team design.

## Sequential Process

In sequential mode, tasks execute in the order they are declared. Agent A completes Task 1, its output feeds Task 2 handled by Agent B, and so on.

```python
from crewai import Crew, Process

crew = Crew(
    agents=[researcher, writer, scheduler],
    tasks=[research_task, write_task, schedule_task],
    process=Process.sequential,
    verbose=True,
)
```

Execution flow:

```
Agent A (Researcher) --> Task 1 output --> Agent B (Writer) --> Task 2 output --> Agent C (Scheduler)
```

Each agent works independently. The only information passed between agents is the output of the preceding task, injected via template variables.

### When to use sequential

- The workflow is a clear linear pipeline (research -> draft -> review -> send)
- Each step depends on the previous step's output
- Agents do not need to collaborate or ask each other questions
- The team is small and roles are clearly sequential

### Limitations

- No agent-to-agent communication — researcher cannot ask writer for clarification
- No dynamic task assignment — every task runs every time
- Errors in early tasks cascade without recovery

## Hierarchical Process

Hierarchical mode introduces a **manager agent** that coordinates the work. The manager decides which agent should do what, in what order, and reviews intermediate results.

```python
from crewai import Crew, Process
from langchain_openai import ChatOpenAI

crew = Crew(
    agents=[researcher, writer, scheduler],
    tasks=[research_task, write_task, schedule_task],
    process=Process.hierarchical,
    manager_llm=ChatOpenAI(model="gpt-4o"),
    verbose=True,
)
```

Execution flow:

```
                    +-----------------+
                    |  Manager Agent  |
                    |  (gpt-4o, plans |
                    |   and delegates)|
                    +------+--+--+----+
                           |  |  |
                    +------+  |  +------+
                    v         v         v
              +----------+ +------+ +---------+
              |Researcher| |Writer| |Scheduler|
              +----------+ +------+ +---------+
```

The manager agent:

1. **Plans** — Breaks the overall goal into sub-tasks
2. **Assigns** — Routes each sub-task to the best-suited agent
3. **Reviews** — Checks outputs and requests revisions if needed
4. **Synthesizes** — Combines results into the final output

### When to use hierarchical

- Work requires the manager to make dynamic decisions about what to do next
- Some agents may need to delegate sub-tasks to others
- Output quality benefits from managerial review and iteration
- The workflow has conditional branches (do step C only if step B finds X)

### Limitations

- Higher LLM cost — every delegation decision and review is an LLM call
- Slower execution — manager overhead adds latency
- Manager quality depends on the LLM — a weak manager agent produces poor plans
- Less predictable — the same inputs can produce different execution paths

## Key Comparison

| Aspect | Sequential | Hierarchical |
|--------|-----------|--------------|
| Execution order | Fixed, declaration-order | Dynamic, manager-decided |
| Agent communication | None (data-only) | Manager-mediated delegation |
| Cost | Lower (one LLM call per task) | Higher (manager + task calls) |
| Predictability | High | Medium |
| Error recovery | None | Manager can reassign |
| Complexity ceiling | Linear pipelines only | Conditional branching |
| Best for | Known, stable workflows | Exploratory, quality-sensitive workflows |

## Common Pitfalls

### 1. Sequential with interdependent agents
If Agent B needs to ask Agent A a question mid-task, sequential mode cannot support this. Consider hierarchical if agents need to interact.

### 2. Hierarchical without a strong manager LLM
Using gpt-4o-mini as the manager leads to poor task decomposition. Give the manager the best LLM.

### 3. Forgetting manager_llm in hierarchical
Hierarchical requires a manager LLM. If omitted, CrewAI defaults to the crew LLM or raises an error.

### 4. Over-delegation in hierarchical
Without guardrails, the manager may over-delegate, creating a deep chain of micro-tasks. Use max_execution_time and max_retry_limit to bound this.

## The Lead AI Engineer Takeaway

Sequential vs hierarchical is the CrewAI equivalent of choosing between a pipeline and a supervisor pattern in LangGraph. Make this decision based on:

- **Predictability**: Regulated workflows favor sequential
- **Quality requirement**: High-stakes outputs benefit from hierarchical review
- **Cost sensitivity**: Sequential is cheaper; hierarchical adds 30-50% in tokens
- **Workflow complexity**: Linear pipelines use sequential; branching needs hierarchical

In an interview: "Sequential for known, linear workflows where cost and predictability matter. Hierarchical for complex, quality-sensitive workflows where the extra LLM cost is justified by better outcomes."

---

**Next in series:** *Crew Kickoff: Running and Monitoring Your Crew*

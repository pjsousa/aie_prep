# Crew Kickoff: Running and Monitoring Your Crew

**Series:** CrewAI — Multi-Agent Orchestration  
**Reading time:** ~5 min  
**Target:** Lead AI Engineer — FTSE 100 Hyper-automation

---

Defining agents and tasks is design-time. **Kickoff** is run-time — the moment the crew activates and agents start working.

Understanding the kickoff lifecycle, result propagation, and monitoring hooks is essential for production deployments. A Lead needs to know not just how to start a crew, but how to observe, debug, and recover it.

## The Kickoff API

```python
from crewai import Crew, Process

crew = Crew(
    agents=[researcher, writer, scheduler],
    tasks=[research_task, write_task, schedule_task],
    process=Process.sequential,
    verbose=True,
)

# Basic kickoff — no inputs
result = crew.kickoff()

# Kickoff with input variables
result = crew.kickoff(inputs={
    "lead_name": "Alice Chen",
    "company_name": "Acme Corp",
    "company_domain": "acme.com",
})
```

The `inputs` dictionary passes runtime data into task templates. Any `{variable_name}` in a task's `description` is resolved from this dictionary or from previous task outputs.

## What Happens During Kickoff

### Phase 1: Dependency Resolution
CrewAI builds the execution graph from task `context` lists. It detects cycles, validates that all referenced agents exist, and computes the topological order.

### Phase 2: Variable Injection
Input variables and task output references are resolved. CrewAI walks each task's `description` and replaces template variables with their values.

```
Before: "Research {lead_name} from {company_name}"
After:  "Research Alice Chen from Acme Corp"
```

### Phase 3: Execution
Tasks execute according to the process type (sequential or hierarchical). In verbose mode, you see each agent's reasoning and tool calls streamed to stdout.

### Phase 4: Output Collection
Each completed task's output is captured in a `TaskOutput` object and stored in the crew's result.

### Phase 5: Result Assembly
The `CrewOutput` object is assembled with all task outputs, token usage statistics, and timing information.

## The Result Object

```python
result = crew.kickoff(inputs={"lead_name": "Alice Chen"})

# Task-level outputs
for task_output in result.tasks_output:
    print(f"Agent: {task_output.agent}")
    print(f"Task: {task_output.description[:50]}...")
    print(f"Output: {task_output.output[:200]}...")

# Token usage
print(f"Total tokens: {result.token_usage.total_tokens}")
print(f"Prompt tokens: {result.token_usage.prompt_tokens}")
print(f"Completion tokens: {result.token_usage.completion_tokens}")
```

```python
@dataclass
class CrewOutput:
    tasks_output: list[TaskOutput]
    token_usage: TokenUsage
    raw: str
    json_dict: dict
```

## Async Kickoff

```python
import asyncio

async def run_crew():
    crew = Crew(
        agents=[researcher, writer, scheduler],
        tasks=[research_task, write_task, schedule_task],
        process=Process.sequential,
    )
    result = await crew.kickoff_async(inputs={
        "lead_name": "Alice Chen",
        "company_name": "Acme Corp",
    })
    return result

result = asyncio.run(run_crew())
```

Async kickoff releases the event loop between LLM calls, allowing concurrent crew runs.

## Batch Processing

```python
leads = [
    {"lead_name": "Alice Chen", "company_name": "Acme Corp"},
    {"lead_name": "Bob Smith", "company_name": "Beta Inc"},
]

for lead in leads:
    result = crew.kickoff(inputs=lead)
    print(f"Completed: {lead['lead_name']} — tokens: {result.token_usage.total_tokens}")
```

Parallel batch with async:

```python
async def process_all(leads):
    tasks = [crew.kickoff_async(inputs=lead) for lead in leads]
    return await asyncio.gather(*tasks)
```

## Monitoring During Kickoff

### Verbose Mode
```python
crew = Crew(..., verbose=True)
```
Prints every LLM call, tool invocation, and agent thought. Essential for development; too noisy for production.

### Step Callback
```python
def step_callback(step_output):
    print(f"[{step_output.agent}] Step {step_output.step_number}: {step_output.output[:100]}")

crew = Crew(
    agents=agents,
    tasks=tasks,
    step_callback=step_callback,
)
```

### Task Callback
```python
def task_callback(task_output):
    print(f"Task complete: {task_output.description[:50]}...")
    print(f"Agent: {task_output.agent}")
    print(f"Output length: {len(task_output.output)} chars")

crew = Crew(
    agents=agents,
    tasks=tasks,
    task_callback=task_callback,
)
```

## Error Handling

### Task-level retry
```python
risky_task = Task(
    description="...",
    expected_output="...",
    agent=researcher,
    max_retry_limit=3,
)
```

### Crew-level timeout
```python
crew = Crew(
    agents=agents,
    tasks=tasks,
    max_execution_time=120,  # Kill the crew after 120 seconds
)
```

### Graceful degradation
```python
try:
    result = crew.kickoff(inputs={"lead_name": "Alice Chen"})
except Exception as e:
    crew.process = Process.sequential
    result = crew.kickoff(inputs={"lead_name": "Alice Chen"})
```

## Common Pitfalls

### 1. Forgetting `inputs`
If a task references `{lead_name}` but you call `crew.kickoff()` without inputs, the template variable remains unresolved.

### 2. Blocking the event loop
Calling `crew.kickoff()` in an async context blocks the event loop. Always use `kickoff_async()`.

### 3. No timeout
A crew with a buggy agent can run indefinitely. Always set `max_execution_time`.

### 4. Ignoring token usage
Without tracking `result.token_usage`, you won't notice runaway token consumption. Log tokens per run.

## The Lead AI Engineer Takeaway

Kickoff is the runtime surface area of CrewAI. Know:

- The input/output contract (inputs dict -> CrewOutput)
- The async vs sync distinction
- The callback hooks for observability
- The error recovery patterns (retry, timeout, fallback)

In an interview, when asked "How do you run and monitor a CrewAI system?", structure your answer around the kickoff lifecycle, callbacks, and error handling.

---

**Next in series:** *Tool Integration in CrewAI*

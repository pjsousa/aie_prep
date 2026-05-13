# CrewAI Callbacks and Event Emitters

**Series:** CrewAI — Multi-Agent Orchestration  
**Reading time:** ~5 min  
**Target:** Lead AI Engineer — FTSE 100 Hyper-automation

---

Production agent systems need observability. You need to know what each agent is doing, how long it's taking, how many tokens it's consuming, and when things go wrong.

CrewAI provides a callback and event system that lets you hook into the agent lifecycle without modifying agent or task code.

## The Callback Model

CrewAI exposes callbacks at multiple levels:

| Callback | Triggered When | Data Received |
|----------|---------------|---------------|
| `step_callback` | After each agent step (LLM call + tool execution) | `StepOutput` |
| `task_callback` | After each task completes | `TaskOutput` |
| `crew_callback` | After the entire crew run completes | `CrewOutput` |

### Step Callback

Fires after each atomic agent action — each LLM call, tool invocation, reasoning step.

```python
def on_agent_step(step_output):
    print(f"[{step_output.agent}] Step #{step_output.step_number}")
    print(f"  Action: {step_output.action}")
    print(f"  Output: {step_output.output[:100]}...")
    print(f"  Tokens: {step_output.token_usage.total_tokens}")

crew = Crew(
    agents=[researcher, writer],
    tasks=[research_task, write_task],
    step_callback=on_agent_step,
)
```

`StepOutput` fields:

| Field | Type | Description |
|-------|------|-------------|
| `agent` | str | Agent name |
| `step_number` | int | Step index within the task |
| `action` | str | "reason", "tool_call", or "respond" |
| `output` | str | Agent's output at this step |
| `token_usage` | TokenUsage | Tokens consumed in this step |
| `tool_name` | str \| None | Tool name if action was a tool call |
| `tool_arguments` | dict \| None | Arguments used for the tool call |
| `tool_output` | str \| None | Tool result |

### Task Callback

Fires once per task, on completion (success or error).

```python
def on_task_complete(task_output):
    metrics = {
        "agent": task_output.agent,
        "task": task_output.description[:60],
        "output_length": len(task_output.output),
        "total_tokens": task_output.token_usage.total_tokens if task_output.token_usage else 0,
        "success": task_output.success,
    }
    send_metrics("crewai_task", metrics)
    
    if not task_output.success:
        alert_on_failure(metrics)

crew = Crew(
    agents=[researcher, writer],
    tasks=[research_task, write_task],
    task_callback=on_task_complete,
)
```

### Crew Callback

Fires once per complete crew run.

```python
def on_crew_complete(crew_output):
    report = {
        "total_tasks": len(crew_output.tasks_output),
        "total_tokens": crew_output.token_usage.total_tokens,
        "task_breakdown": [
            {
                "agent": t.agent,
                "tokens": t.token_usage.total_tokens if t.token_usage else 0,
            }
            for t in crew_output.tasks_output
        ],
    }
    save_to_db("crew_runs", report)
```

## Event Emitters

CrewAI also exposes an event emitter interface for more granular monitoring:

```python
from crewai.events import CrewEventEmitter

class MetricsEmitter(CrewEventEmitter):
    async def on_agent_start(self, agent_name: str, task_description: str):
        await self._emit("agent_started", {
            "agent": agent_name,
            "task": task_description,
            "timestamp": time.time(),
        })
    
    async def on_agent_end(self, agent_name: str, output: str, token_usage: dict):
        await self._emit("agent_completed", {
            "agent": agent_name,
            "output_length": len(output),
            "tokens": token_usage,
            "timestamp": time.time(),
        })
    
    async def on_tool_call(self, agent_name: str, tool_name: str, arguments: dict, result: str):
        await self._emit("tool_called", {
            "agent": agent_name,
            "tool": tool_name,
            "arguments": arguments,
            "timestamp": time.time(),
        })
    
    async def on_error(self, agent_name: str, error: str):
        await self._emit("agent_error", {
            "agent": agent_name,
            "error": error,
            "timestamp": time.time(),
        })

emitter = MetricsEmitter()
crew = Crew(
    agents=[researcher, writer],
    tasks=[research_task, write_task],
    event_emitter=emitter,
)
```

The event emitter gives finer control — react to specific events individually rather than parsing a generic callback payload.

## Instrumenting Custom Tools

```python
import time
import logging
from functools import wraps
from crewai.tools import tool

def instrument_tool(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        start = time.time()
        try:
            result = func(*args, **kwargs)
            duration = time.time() - start
            logging.info(f"TOOL|{func.__name__}|success|{duration:.2f}s")
            return result
        except Exception as e:
            duration = time.time() - start
            logging.error(f"TOOL|{func.__name__}|error|{duration:.2f}s|{str(e)}")
            raise
    return wrapper

@tool("Search")
@instrument_tool
def search(query: str) -> str:
    ...
```

## Production Monitoring Pipeline

```
Agent Step --> StepCallback --> Log to stdout/file
                                    |
                                    v
                               Structured JSON
                                    |
                    +---------------+---------------+
                    v               v               v
              CloudWatch/     OpenTelemetry     Local file
              DataDog         Collector         (debugging)

Task Complete --> TaskCallback --> Metrics aggregation
                                    |
                                    v
                                Alert rules
                    +---------------+---------------+
                    v               v               v
               p50/p99 latency  Token budget    Error rate
               > threshold      > threshold     > threshold
```

```python
import json
import logging

def structured_log_callback(step_output):
    log_entry = {
        "event": "agent_step",
        "agent": step_output.agent,
        "step": step_output.step_number,
        "action": step_output.action,
        "tokens": step_output.token_usage.total_tokens if step_output.token_usage else 0,
        "timestamp": time.time(),
    }
    logging.info(json.dumps(log_entry))
```

## Common Pitfalls

### 1. Blocking in callbacks
Callbacks run synchronously inside the agent loop. Slow I/O blocks the entire crew. Use async callbacks or offload to a queue:

```python
async def async_step_callback(step_output):
    await metrics_client.send(step_output)

crew = Crew(step_callback=async_step_callback)
```

### 2. Logging sensitive data
Tool arguments and outputs may contain PII. Sanitize before logging:

```python
import re
def sanitize(step_output):
    output = step_output.output
    output = re.sub(r'\b[\w\.-]+@[\w\.-]+\.\w+\b', '[EMAIL]', output)
    output = re.sub(r'\b\d{10,}\b', '[PHONE]', output)
    return output
```

### 3. Missing error callbacks
Default callbacks don't fire on errors. Add explicit error handling:

```python
def error_callback(error: Exception, agent_name: str, task_description: str):
    logging.error(f"Agent {agent_name} failed: {error}")
    pagerduty.trigger(severity="critical", summary=f"CrewAI failure: {agent_name}")
```

## The Lead AI Engineer Takeaway

Callbacks and event emitters are CrewAI's observability API. Know:

- **Three levels**: step, task, crew — choose the granularity
- **Event emitters** for fine-grained event-driven monitoring
- **Instrumentation pattern**: log, metric, alert for each callback
- **Performance**: callbacks run in the hot path — keep them fast

In an interview, when asked "How do you monitor a CrewAI system in production?", cover the callback hierarchy, what data each provides, how to ship to an observability platform, and how to avoid blocking the hot path or leaking PII.

---

**Next in series:** *Sales Development Crew: Multi-Agent Lead Research, Outreach, and Scheduling with CrewAI*

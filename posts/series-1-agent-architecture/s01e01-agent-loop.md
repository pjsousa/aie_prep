# The Agent Loop: How LLMs Become Autonomous Systems

**Series:** Agent Architecture & Design Patterns  
**Reading time:** ~5 min  
**Target:** Lead AI Engineer — FTSE 100 Hyper-automation

---

An LLM API call returns text. An *agent* performs tasks, uses tools, remembers context, and makes decisions. The difference is the **agent loop** — the architectural pattern that transforms a stateless completion engine into an autonomous reasoning system.

Every agent framework you'll encounter — LangGraph, OpenAI Agents SDK, CrewAI, AutoGen — is a different flavor of this same underlying loop. If you understand the loop from first principles, you can reason about any framework.

## The Core Loop

```
┌───────────────────────────────────────────────────┐
│                   AGENT LOOP                      │
│                                                   │
│   ┌──────────┐     ┌──────────┐     ┌──────────┐  │
│   │  INPUT   │────►│  LLM     │────►│ DECISION │  │
│   │ (User +  │     │ REASON   │     │ (Tool /  │  │
│   │  State)  │     │          │     │  Respond)│  │
│   └──────────┘     └──────────┘     └────┬─────┘  │
│                                          │        │
│               ┌──────────────────────────┘        │
│               ▼                                   │
│        ┌──────────────┐                           │
│        │  TOOL EXEC   │     (if tool called)      │
│        │  + OBSERVE   │──────────────────────────►│
│        └──────────────┘                           │
│                                                   │
│               if respond: output final answer     │
└───────────────────────────────────────────────────┘
```

At its simplest, the loop has four phases:

1. **Reason** — Feed the LLM the current state (user message + conversation history + tool results)
2. **Decide** — The LLM produces either a tool call (JSON) or a final response
3. **Act** — If a tool call, execute the function and collect the result
4. **Repeat** — Append the observation to state and loop back to Reason

The loop terminates when the LLM decides to respond directly, or when a policy limit (max iterations, token budget, timeout) forces termination.

## Why a Loop? Why Not Just Prompt Engineering?

Without a loop, an LLM call is a single-shot inference. It cannot:

- **Use tools** — It can *describe* what tool it *would* call, but nothing happens
- **Recover from errors** — If a tool fails, there's no second chance to try again or pick a different tool
- **Chain reasoning** — Each step of reasoning adds tokens, and the model sees its own previous reasoning, enabling more complex problem-solving

The loop provides the scaffolding for agency. The LLM stays stateless — the *loop* holds the state.

## State: The Hidden Complexity

Every agent framework centers on a **state object**. In LangGraph this is explicit (typed `State` subclass of `TypedDict`). In simpler frameworks it's implicit (a list of messages). The state object tracks:

```python
@dataclass
class AgentState:
    messages: list[dict]              # Full conversation + tool results
    pending_tool_calls: list[dict]    # Tools identified but not yet executed
    iteration_count: int              # Loop counter for termination
    accumulated_context: dict         # Additional context (retrieved docs, etc.)
```

The loop manager does:

```python
async def agent_loop(state: AgentState, llm, tools: dict) -> str:
    while state.iteration_count < MAX_ITERATIONS:
        response = await llm.chat(
            messages=state.messages,
            tools=list(tools.keys())
        )

        if response.tool_calls:
            for tc in response.tool_calls:
                result = await tools[tc.name](**tc.args)
                state.messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result
                })
            state.iteration_count += 1
        else:
            return response.content

    return "Max iterations reached. Last state: ..."
```

This is the essence. Everything else — guardrails, memory, multi-agent delegation — wraps around this core.

## Termination Conditions

A production agent loop cannot run forever. You need hard and soft guards:

| Condition | Type | What happens |
|-----------|------|-------------|
| LLM responds directly | Normal | Return response |
| Max iterations | Hard limit | Return partial result or error |
| Token budget exceeded | Budget limit | Return current answer or fallback |
| Timeout | Wall-clock limit | Cancel current tool call, return partial |
| Guardrail triggered | Safety | Interrupt and escalate |

In an interview, the most common follow-up to "explain the agent loop" is "what happens when it doesn't terminate?" — have answers for each of these.

## Framework Comparison: Same Loop, Different Abstraction

| Framework | Loop Abstraction | State Model | Termination |
|-----------|-----------------|-------------|-------------|
| LangGraph | Explicit graph nodes + edges | Typed State subclass | Max steps, conditional edges |
| OpenAI SDK | Implicit `Runner.run()` | Message list | `max_turns` parameter |
| CrewAI | Process (sequential/hierarchical) | Task outputs | All tasks complete |
| Raw loop (DIY) | `while` + conditionals | Your data structure | Your rules |

A **Lead AI Engineer** doesn't just know one framework — they understand that every framework implements the same fundamental loop with different ergonomics. When a new framework ships, you can decompose it into this loop model immediately.

## The Interview Takeaway

When asked "How do LLMs become agents?" your answer should trace the loop end-to-end:

> *"A raw LLM is a text-in-text-out function. To make it an agent, we wrap it in a loop. The loop maintains state, presents the LLM with available tools, executes any tool calls the LLM requests, feeds the results back in, and repeats until the LLM produces a final answer. The loop manages termination — max iterations, timeouts, token budgets — because an LLM left to itself will happily run forever. Every agent framework is a refinement of this loop with different approaches to state, routing, and safety."*

Then be ready to write the loop on a whiteboard or in a shared doc. The code above, with proper async handling and error recovery, is what a Lead should be able to sketch.

---

**Next in series:** *Tool Calling vs Function Calling: What's the Difference and Why It Matters*

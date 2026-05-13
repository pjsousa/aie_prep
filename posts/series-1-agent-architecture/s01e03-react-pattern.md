# The ReAct Pattern: Reasoning, Acting, and Observing in Agent Loops

**Series:** Agent Architecture & Design Patterns  
**Reading time:** ~5 min  
**Target:** Lead AI Engineer — FTSE 100 Hyper-automation

---

ReAct — **Rea**soning + **Act**ing — is the most cited pattern in the agent literature, and for good reason. It's the bridge between a naive agent loop ("call tool, get result, repeat") and a genuinely intelligent system that can plan, correct itself, and explain its decisions.

Published by Yao et al. in 2022, the core insight is elegantly simple: instead of treating reasoning and action as separate stages, interleave them. Each cycle produces a **Thought** (reasoning trace), an **Action** (tool call), and an **Observation** (tool result). The thought trace is the key differentiator — it makes the model's reasoning visible, auditable, and self-correcting.

## The ReAct Cycle

```
Cycle 1:
  Thought: I need to find the customer's account to check their subscription status.
  Action: lookup_account(customer_id="CUST-7821")
  Observation: {"name": "Acme Corp", "plan": "enterprise", "status": "active", "expires": "2026-01-15"}

Cycle 2:
  Thought: The account is active on an enterprise plan. The customer is asking about downgrading.
           Enterprise plans have a 30-day cancellation notice. I should check if they're in the notice period.
  Action: check_cancellation_policy(plan="enterprise")
  Observation: {"notice_period_days": 30, "early_termination_fee": "20%"}

Cycle 3:
  Thought: The account expires in January 2026, and enterprise plans require 30 days notice.
           They are not in a notice period. I should inform them of the options.
  Action: generate_downgrade_options(customer_id="CUST-7821")
  Observation: {"options": [{"plan": "professional", "price": "...", "effective": "next_billing"}, ...]}

Cycle 4:
  Thought: I have all the information needed. The customer has two options.
  Answer: Here are your downgrade options...
```

Each cycle has three parts:

```
Thought:  "I need to..."   ← reasoning trace (not sent to user)
Action:   tool_name(args)  ← what the model wants to execute  
Observation: result        ← what came back
```

The cycle repeats until the model produces an `Answer:` instead of an `Action:`.

## Why ReAct Works

### 1. The Reasoning Trace Improves Accuracy

The thought is not decorative — it's functional. By writing out its reasoning step by step, the model:

- **Incrementally builds context** — Each thought adds tokens that inform subsequent reasoning
- **Self-corrects** — If an observation contradicts the previous thought, the next thought can adjust
- **Avoids shortcut bias** — LLMs tend to jump to conclusions. Forcing a reasoning step reduces hallucination

Studies show ReAct improves factual accuracy by 10-20% over direct prompting on multi-step reasoning tasks.

### 2. Auditable Decision Chains

In a FTSE 100 regulated environment, this is critical. Every decision the agent makes is traceable through the thought-action-observation chain. Compliance teams can review *why* the agent called a particular tool, what it expected to find, and how it responded to the result.

### 3. Natural Error Recovery

When a tool fails, the model sees the error in the Observation and can reason about what to do next:

```
Thought: The account lookup failed with a timeout. I should retry once, then escalate if it fails again.
Action: lookup_account(customer_id="CUST-7821")
Observation: {"error": "timeout", "retry_after": 5}
Thought: The system suggested a retry. Waiting 5 seconds...
Action: lookup_account(customer_id="CUST-7821")  [after delay]
```

Without the thought trace, the model would see a raw error string and might produce garbled output.

## Implementing ReAct

A minimal ReAct loop in Python:

```python
import json
from openai import OpenAI

client = OpenAI()

def react_loop(prompt: str, tools: dict, max_steps: int = 10) -> str:
    messages = [
        {"role": "system", "content": (
            "You are a ReAct agent. For each step, respond with:\n"
            "Thought: <your reasoning>\n"
            "Action: <tool_name>(<args>)\n"
            "or when done:\n"
            "Answer: <final response>"
        )},
        {"role": "user", "content": prompt}
    ]

    for step in range(max_steps):
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=messages,
            temperature=0
        )
        output = response.choices[0].message.content

        if "Answer:" in output:
            return output.split("Answer:")[-1].strip()

        # Parse Action from output
        if "Action:" in output:
            action_line = [l for l in output.split("\n") if l.startswith("Action:")][0]
            action_text = action_line.replace("Action:", "").strip()

            # Simple parsing: tool_name(arg1="val1", ...)
            tool_name = action_text.split("(")[0]
            args_str = action_text.split("(", 1)[1].rsplit(")", 1)[0]
            args = parse_args(args_str)  # implement per your convention

            result = tools[tool_name](**args)

            messages.append({"role": "assistant", "content": output})
            messages.append({"role": "tool", "content": json.dumps(result), "tool_call_id": tool_name})

    return "Max steps reached."

def parse_args(args_str: str) -> dict:
    """Parse simple key=value or key="value" args."""
    # In production, use structured output instead
    ...
```

In practice, you won't parse ReAct text manually — you'll use native tool calling (OpenAI's `tools` parameter). But understanding the raw pattern is essential for interviews and for debugging when frameworks abstract it away.

## ReAct with Native Tool Calling

Modern frameworks implement ReAct using the LLM's built-in tool calling rather than parsing text:

```python
async def react_with_tools(llm, messages, tools: dict, max_steps: int = 10):
    for step in range(max_steps):
        response = await llm.chat(
            messages=messages,
            tools=[t.openai_schema for t in tools.values()]
        )

        msg = response.choices[0].message

        if not msg.tool_calls:
            # No tools requested — this is the Answer
            return msg.content

        messages.append(msg)
        for tc in msg.tool_calls:
            tool = tools[tc.function.name]
            result = await tool(**json.loads(tc.function.arguments))
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": str(result)
            })

    return "Max steps exceeded"
```

The thought trace is still there — it's in the `content` field of the assistant message alongside the tool calls. The LLM includes reasoning before each tool call:

```json
{
  "role": "assistant",
  "content": "The customer's account needs a subscription check. Let me look up their record.",
  "tool_calls": [{"id": "call_1", "function": {"name": "lookup", "arguments": "..."}}]
}
```

## Common ReAct Failure Modes

| Failure | Symptom | Fix |
|---------|---------|-----|
| **Thoughtless acting** | Model calls tools without reasoning | Use lower temperature, enforce thought in system prompt |
| **Circular reasoning** | Same thought repeats across cycles | Add anti-loop detection, force diversity |
| **Over-thinking** | 10 thoughts for a simple question | Limit steps, use confidence threshold |
| **Action hallucination** | Model invents tool names | Validate against tool registry before executing |
| **Observation poisoning** | Large tool output consumes context | Truncate or summarize observations |

## ReAct vs. CoT (Chain-of-Thought)

A common interview question: *"When would you use ReAct vs. just Chain-of-Thought prompting?"*

| Aspect | CoT | ReAct |
|--------|-----|-------|
| Interaction | Internal reasoning only | Reasoning + external tool use |
| State | Static prompt | Dynamic (tool outputs) |
| Hallucination risk | Higher — no grounding | Lower — observations ground reasoning |
| Latency | One LLM call | Multiple calls (each tool = round trip) |
| Best for | Pure reasoning (math, logic) | Tasks requiring external data or actions |

**Rule of thumb:** If the answer depends only on what the LLM already knows, use CoT. If the answer requires external data or actions, use ReAct.

## The Interview Takeaway

When asked to trace a ReAct cycle, use a concrete example:

> *"The customer asks 'Can I downgrade my plan?' Cycle 1: The model thinks 'I need to check their account status' and calls `lookup_account`. The observation shows they're on enterprise. Cycle 2: The model thinks 'Enterprise requires a notice period' and calls `check_policy`. Cycle 3: The model has all the information and produces an Answer. Each thought is a reasoning trace that makes the system auditable and self-correcting — if the lookup failed, the model would see the error in the observation and retry or escalate."*

Draw the cycle on the whiteboard. Show the three parts (Thought, Action, Observation). Explain why each exists. Then connect it to the agent loop from Post 1 — ReAct is a *policy* that governs what the LLM outputs at each step of the loop.

---

**Next in series:** *Multi-Agent Delegation Topologies: When Agents Talk to Agents*

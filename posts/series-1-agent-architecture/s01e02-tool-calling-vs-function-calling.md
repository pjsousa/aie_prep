# Tool Calling vs Function Calling: What's the Difference and Why It Matters

**Series:** Agent Architecture & Design Patterns  
**Reading time:** ~5 min  
**Target:** Lead AI Engineer — FTSE 100 Hyper-automation

---

Ask ten AI engineers to define "function calling" and you'll get ten overlapping but distinct answers. OpenAI's API has evolved through three generations of this feature, each with a different name, and framework maintainers added their own layers on top. The result is confusion that a Lead AI Engineer must be able to untangle in an interview.

## The Short Answer

**Function calling** is the original pattern: the LLM outputs a JSON object describing a function to call. **Tool calling** is the generalized successor: the LLM can choose among multiple *tool types* — functions, code interpreters, retrievals, web searches — each with its own schema.

```
Function Calling:
  LLM ──► {"name": "get_weather", "arguments": {"city": "London"}}

Tool Calling:
  LLM ──► [
    {"type": "function", "function": {"name": "get_weather", ...}},
    {"type": "code_interpreter", ...},
    {"type": "retrieval", ...}
  ]
```

Function calling is a *subset* of tool calling. Every function is a tool, but not every tool is a function.

---

## A Brief History (Interview Perspective)

### Generation 1: Prompted JSON (GPT-3 era)

Before structured function calling, you'd prompt the model to output JSON and hope it matched your schema. Unreliable, no guarantee of correctness, manual parsing.

### Generation 2: Function Calling (GPT-3.5 Turbo, June 2023)

OpenAI introduced `functions` as a top-level API parameter. You'd pass a list of function definitions, and the model could return a `function_call` JSON object. This was the breakthrough — the model was *trained* to output structured function calls, not just text that happened to look like JSON.

```python
response = openai.chat.completions.create(
    model="gpt-3.5-turbo",
    messages=[{"role": "user", "content": "What's the weather in London?"}],
    functions=[{
        "name": "get_weather",
        "parameters": {
            "type": "object",
            "properties": {
                "city": {"type": "string"},
                "unit": {"type": "string", "enum": ["celsius", "fahrenheit"]}
            },
            "required": ["city"]
        }
    }],
    function_call="auto"
)
```

### Generation 3: Tool Calling (GPT-4 Turbo, November 2023)

OpenAI deprecated `functions` in favor of `tools`. The `tools` parameter accepts a list of tool objects, where each tool has a `type`:

```python
response = openai.chat.completions.create(
    model="gpt-4-turbo",
    messages=[...],
    tools=[{
        "type": "function",
        "function": {
            "name": "get_weather",
            "parameters": {...}
        }
    }],
    tool_choice="auto"
)
```

The key difference: `type: "function"` is now one case of a generic `type` field. This opens the door to other tool types. Today, OpenAI supports:

| Tool Type | Purpose |
|-----------|---------|
| `function` | User-defined function calling |
| `code_interpreter` | Execute Python code (Assistants API) |
| `retrieval` | File search / knowledge retrieval |
| `web_search` | Browse the internet |
| `data_analysis` | Analyze uploaded data |

## Why This Matters for Production Systems

### 1. Tool Calling Enables Multi-Modal Agents

In a function-calling-only world, every capability must be implemented as a function you host. With tool calling, capabilities like code execution, file search, and web browsing are handled by the API provider. Your agent can be thinner — you define only domain-specific functions and rely on built-in tools for the rest.

### 2. Parallel Tool Calls

Tool calling supports parallel execution natively. The response can contain multiple `tool_calls` in a single turn:

```python
# LLM returns multiple tool calls in one response
response.choices[0].message.tool_calls = [
    ToolCall(id="call_1", function=Function(name="get_weather", arguments='{"city": "London"}')),
    ToolCall(id="call_2", function=Function(name="get_weather", arguments='{"city": "Paris"}'))
]
```

Your loop must submit *all* results back in a single response, keyed by `tool_call_id`. This is a common bug — sending results one at a time breaks the model's expectation.

### 3. The `tool_choice` Setting

A common interview trap: *"How do you force the model to always call a tool?"*

```python
# Let the model decide (default)
tool_choice = "auto"

# Force a specific tool
tool_choice = {"type": "function", "function": {"name": "get_weather"}}

# Force *some* tool call (no direct text response)
tool_choice = "required"

# Never call tools
tool_choice = "none"
```

`tool_choice: "required"` is useful for classification agents that must always produce a structured output.

## Implementation Details for the Agent Loop

In your agent loop, tool calling adds complexity over function calling:

```python
async def execute_tool_calls(
    tool_calls: list[ToolCall],
    tool_registry: dict[str, Tool]
) -> list[dict]:
    results = []
    for tc in tool_calls:
        if tc.type != "function":
            # Handle non-function tool types
            results.append({
                "tool_call_id": tc.id,
                "output": await handle_builtin_tool(tc)
            })
            continue

        func = tool_registry.get(tc.function.name)
        if not func:
            results.append({
                "tool_call_id": tc.id,
                "output": json.dumps({"error": f"Unknown tool: {tc.function.name}"})
            })
            continue

        try:
            args = json.loads(tc.function.arguments)
            output = await func(**args)
            results.append({
                "tool_call_id": tc.id,
                "output": str(output)
            })
        except Exception as e:
            results.append({
                "tool_call_id": tc.id,
                "output": json.dumps({"error": str(e)})
            })

    return results
```

Key production considerations:

- **Error recovery** — Return errors as tool outputs, not exceptions. The model can self-correct if it sees the error in context.
- **Streaming tool calls** — Delta-based tool calls arrive in chunks. Accumulate the delta until complete.
- **Token accounting** — Tool definitions consume tokens from your context window. For large tool registries, use dynamic tool selection.

## The Framework Perspective

| Framework | API Used | Abstraction |
|-----------|----------|-------------|
| OpenAI Python SDK | `tools` parameter | `ChatCompletionMessageToolCall` |
| LangGraph | `ToolNode` | Converts tool calls to state transitions |
| OpenAI Agents SDK | `function_tool` decorator | Wraps function → tool schema |
| Anthropic Claude | `tools` parameter | Similar structure, different naming |

As a Lead, your value isn't in memorizing framework APIs — it's in knowing that beneath the `@function_tool` decorator is a JSON schema being generated, serialized into a `tools` array, and parsed back into function calls on the other side.

## The Interview Takeaway

The question *"Explain the difference between function calling and tool calling"* tests:

1. **Historical knowledge** — Do you know the API evolution?
2. **Protocol understanding** — Do you understand that `function` is a subtype of `tool`?
3. **Production awareness** — Do you know about parallel calls, error handling, and token costs?
4. **Framework independence** — Can you explain the concept without referencing a specific library?

Your answer should start with the history, land on the generalization, and end with production patterns:

> *"Function calling was OpenAI's first attempt — the model returns a single JSON function call. Tool calling generalizes this: multiple tool types including functions, code execution, and retrieval. The function type is still the most common, but the architecture now supports parallel calls and heterogeneous tools. In production, this means building a tool registry with error recovery, handling parallel responses correctly, and being strategic about which tools you define locally vs. use from the API provider."*

---

**Next in series:** *The ReAct Pattern: Reasoning, Acting, and Observing in Agent Loops*

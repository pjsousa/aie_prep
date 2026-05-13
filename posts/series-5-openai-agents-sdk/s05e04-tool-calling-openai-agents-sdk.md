# Tool Calling in OpenAI Agents SDK: Function Tools and Hosted Tools

The OpenAI Agents SDK distinguishes two tool categories: **function tools** (user-defined Python functions decorated with `@function_tool`) and **hosted tools** (OpenAI-managed tools like Code Interpreter, File Search, and Web Browsing). Both surface as tools the model can call, but they differ fundamentally in where execution happens, how data flows, and what you control.

## Function Tools: Your Code, Your Infra

A function tool wraps any Python function into an OpenAI-compatible tool definition:

```python
from agents import function_tool, Runner, Agent

@function_tool
async def search_knowledge_base(query: str) -> str:
    """Search the internal knowledge base for relevant documents."""
    # Your code, your database, your infrastructure
    results = await db.query("SELECT content FROM docs WHERE embedding MATCH ?", query)
    return "\n".join(results)

agent = Agent(
    name="SupportAgent",
    instructions="Search the knowledge base before answering.",
    tools=[search_knowledge_base],
)
```

The `@function_tool` decorator does three things:

1. **Generates the JSON schema** — Inspects the function signature, type hints, and docstring to produce an OpenAI tool definition.
2. **Registers the function** — The SDK's runner can dispatch tool calls to this function by name.
3. **Wraps with error handling** — Exceptions are caught and returned as tool error messages the model can interpret.

```python
# What @function_tool generates under the hood:
tool_definition = {
    "type": "function",
    "function": {
        "name": "search_knowledge_base",
        "description": "Search the internal knowledge base...",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "..."}
            },
            "required": ["query"],
        },
    },
}
```

## Hosted Tools: OpenAI's Infra, OpenAI's Data

Hosted tools run on OpenAI's infrastructure. You declare them on the agent and the SDK sends the execution context to OpenAI:

```python
from agents import Agent, Runner
from agents.hosted_tools import CodeInterpreterTool, FileSearchTool

agent = Agent(
    name="DataAnalysisAgent",
    instructions="Analyze uploaded files and answer questions.",
    tools=[
        CodeInterpreterTool(),
        FileSearchTool(
            vector_store_ids=["vs_xxx"],
            max_num_results=5,
        ),
    ],
)
```

With hosted tools:
- **Code execution** happens on OpenAI's servers (sandboxed Python).
- **File search** uses OpenAI's vector store — you upload files there, the SDK searches them.
- **Web browsing** uses OpenAI's browser infrastructure.
- **You never see the tool internals.** The model calls them, results come back as messages.

## The Fundamental Difference

| Dimension | Function Tool | Hosted Tool |
|---|---|---|
| Execution location | Your infrastructure | OpenAI servers |
| Data residency | Your control | OpenAI's control |
| Latency | Network + your compute | Network + OpenAI compute |
| Debugging | Full visibility (your code) | Black box |
| Cost | Your compute + API tokens | API tokens + hosted tool fees |
| Customization | Unlimited — any Python | Fixed capabilities |
| Audit | Full logs in your system | OpenAI's logs (if enabled) |
| Internet access | Your network | OpenAI's network |

## Production Considerations

**When function tools win:**

- **Data sovereignty** — FTSE 100 compliance often prohibits sending PII or financial data to third-party execution environments. Function tools keep execution in your VPC.
- **Custom business logic** — Your `calculate_refund` function uses your pricing engine, your database, your rounding rules.
- **System integration** — Calling internal REST APIs, writing to Kafka, querying PostgreSQL. These must run on your infrastructure.
- **Debugging** — You can attach a debugger, add logging, and trace performance.

```python
@function_tool
async def calculate_refund(invoice_id: str, customer_id: str) -> dict:
    """Calculate refund amount based on internal pricing rules."""
    invoice = await billing_service.get_invoice(invoice_id)
    customer = await crm.get_customer(customer_id)
    # Your business logic, your data, your debugger
    refund = invoice.total * customer.tier.discount_factor
    return {"refund_amount": refund, "currency": "GBP"}
```

**When hosted tools win:**

- **Code execution sandbox** — User uploads a CSV and asks "run a regression analysis." CodeInterpreter runs untrusted code in a sandboxed environment. Running this on your infra is a security risk.
- **File search over large document sets** — OpenAI managed vector stores handle indexing, chunking, and search. Building equivalent functionality takes weeks.
- **Web browsing** — The hosted web browser tool handles cookies, redirects, CAPTCHAs. Writing a production-grade browser tool is a full-time project.
- **Rapid prototyping** — No infrastructure work. Add a hosted tool, ship.

```python
# Prototype in 5 minutes with hosted tools
agent = Agent(
    name="ResearchAgent",
    instructions="Search the web and analyze data files.",
    tools=[WebBrowserTool(), CodeInterpreterTool()],
    # No infrastructure to set up
)
```

## The Middle Ground: Hybrid

Production agents often use both:

```python
agent = Agent(
    name="HybridSupportAgent",
    instructions="Use hosted tools for data analysis, "
                 "function tools for internal systems.",
    tools=[
        # Hosted — sandboxed code execution
        CodeInterpreterTool(),
        # Function — internal systems
        search_knowledge_base,
        get_customer_details,
        create_support_ticket,
    ],
)
```

The model decides which tool to call based on the task. Your job is to define the boundary: what runs in your data plane vs what runs in OpenAI's.

## Tradeoff: The Interview Question

An interviewer will ask: "When would you use a function tool vs a hosted tool?"

Your answer should cover three axes:

1. **Data sensitivity** — "If the tool touches PII, financial data, or internal business logic, it must be a function tool for data sovereignty."
2. **Execution safety** — "If the tool runs untrusted user code, use a hosted Code Interpreter for sandbox isolation."
3. **Infrastructure cost** — "If building the capability yourself is expensive (web browsing, PDF parsing), a hosted tool is cheaper to start."

Then land the comparison: "Function tools give you control. Hosted tools give you capability. The architecture decision is which capabilities to build vs buy."

## Interview Takeaway

The OpenAI SDK's two tool types map directly to the build-vs-buy decision every Lead AI Engineer makes. Function tools are your existing backend capabilities exposed as LLM-callable primitives. Hosted tools are OpenAI-managed capabilities you consume as a service. The framework does not force one over the other — and the best production systems use both with a clear data boundary between them.

The kick-off prompt for this post: *"Two tool types — function_tool decorator vs hosted tools. Understand the tradeoff."*

# Function Tool vs Hosted Tool: When to Use Each

Post 4 introduced the two tool types. This post answers the production question: given a specific capability, do you build a function tool or use a hosted tool? The decision is a risk/reward calculation across data sovereignty, execution environment, development cost, and operational overhead.

## Decision Matrix

```
                           ┌─────────────────────────────┐
                           │  Can the tool touch your     │
                           │  internal systems or data?   │
                           │        (DB, API, PII)        │
                           └─────────────┬───────────────┘
                                        │
                    ┌───────────────────┼───────────────────┐
                    │ YES               │                   │ NO
                    ▼                   │                   ▼
          ┌──────────────────┐          │         ┌──────────────────┐
          │ FUNCTION TOOL    │          │         │ Can you build it │
          │ (data sovereignty)│          │         │ in < 1 week?     │
          └──────────────────┘          │         └────────┬─────────┘
                                        │                  │
                                    ┌───┴───┐      ┌───────┴───────┐
                                    │       │      │ YES           │ NO
                                    │       │      ▼               ▼
                                    │       │  ┌──────────┐ ┌──────────────┐
                                    │       │  │ FUNCTION │ │ HOSTED TOOL │
                                    │       │  │  TOOL    │ │ (build vs   │
                                    │       │  │          │ │  buy bias)  │
                                    │       │  └──────────┘ └──────────────┘
                                    │       │
                                    ▼       ▼
                              ┌──────────────────────┐
                              │ Does it run untrusted │
                              │ user code?            │
                              └──────────┬───────────┘
                                         │
                        ┌────────────────┼────────────────┐
                        │ YES            │                │ NO
                        ▼                │                ▼
              ┌──────────────────┐       │      ┌──────────────────┐
              │ HOSTED TOOL      │       │      │ FUNCTION TOOL    │
              │ (sandbox safety) │       │      │ (your logic)     │
              └──────────────────┘       │      └──────────────────┘
                                         ▼
                               ┌──────────────────────┐
                               │ FUNCTION TOOL        │
                               │ + sandboxed exec     │
                               │ (best of both)       │
                               └──────────────────────┘
```

## Rule 1: Data Sovereignty → Function Tool

If the tool touches data that cannot leave your infrastructure, it must be a function tool. Period.

```python
# ❌ Wrong — PII goes to OpenAI's execution environment
agent = Agent(
    tools=[CodeInterpreterTool()],  # User uploads a CSV with customer PII
)

# ✅ Correct — query stays in your VPC
@function_tool
async def query_customer_data(customer_id: str) -> dict:
    """Query internal CRM. No data leaves our network."""
    return await crm.get_customer(customer_id)
```

FTSE 100 compliance obligations (GDPR, SOX, PCI-DSS) make this non-negotiable. If the tool reads from a database containing PII or financial records, the execution must happen on your infrastructure.

## Rule 2: Untrusted User Code → Hosted Tool

If the tool runs code provided by the user, a hosted Code Interpreter is the safest option:

```python
# User says: "Run this regression on my CSV"
@function_tool
async def run_user_code(code: str, dataset: str) -> str:
    # ❌ You do NOT want to exec() user code on your server
    return exec(code)  # Security nightmare

# ✅ Use hosted Code Interpreter — OpenAI's sandbox
agent = Agent(
    tools=[CodeInterpreterTool()],  # Runs in isolated sandbox
)
```

OpenAI's Code Interpreter runs each execution in a disposable sandbox with no network access. Replicating this security boundary for a function tool requires a container runtime, resource limits, timeout enforcement, and filesystem isolation — a substantial engineering investment.

## Rule 3: Complex Infrastructure → Hosted Tool (Build vs Buy)

Some tools require infrastructure you do not want to build:

| Capability | Function Tool Cost | Hosted Tool Cost |
|---|---|---|
| Web browsing | Proxy rotation, JS rendering, CAPTCHA solving, cookie management | Included |
| PDF parsing | OCR pipeline, table extraction, layout analysis | Included |
| Vector search | Embedding pipeline, vector DB, chunking strategy | Included |
| Code execution | Sandboxed container runtime, timeout, filesystem isolation | Included |

For a prototype or a team of 3, building a production-grade web browsing tool is a multi-week distraction. The hosted tool is the correct call.

## Rule 4: Existing Internal API → Function Tool

If your organization already has the capability behind an internal API, exposing it as a function tool is hours of work:

```python
# Existing: a REST endpoint for refund calculation
# POST /api/v1/refunds { invoice_id, customer_id } → { amount, currency }

@function_tool
async def calculate_refund(invoice_id: str, customer_id: str) -> dict:
    """Calculate refund using internal billing engine."""
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            "http://billing-internal/refunds",
            json={"invoice_id": invoice_id, "customer_id": customer_id},
        )
        resp.raise_for_status()
        return resp.json()
```

The function tool is a thin adapter. No new infrastructure, no build-vs-buy decision — just a decorator on an HTTP call.

## Rule 5: High-Volume / Low-Latency → Function Tool

Hosted tools add network round-trips to OpenAI's servers. For high-frequency calls, a function tool that runs in your region with a warm connection pool will be faster:

```python
@function_tool
async def lookup_product_price(sku: str) -> float:
    """Fast product price lookup."""
    # In-memory cache, same region, sub-millisecond
    return price_cache.get(sku, await db.fetch_price(sku))
```

Hosted tools add 100-500ms of overhead per call for the execution environment setup and result serialization. If your tool returns in <50ms, a function tool is strictly better.

## Rule 6: Audit and Observability → Function Tool

Function tools execute on your infrastructure, so they naturally log to your observability stack:

```python
@function_tool
async def create_support_ticket(
    customer_id: str, issue: str, priority: str = "normal"
) -> str:
    """Create a ticket in the support system."""
    ticket = await support_api.create(customer_id, issue, priority)
    logger.info(f"Ticket created", extra={
        "ticket_id": ticket.id,
        "customer_id": customer_id,
        "priority": priority,
        "tool": "create_support_ticket",
    })
    return f"Ticket {ticket.id} created"
```

Hosted tools log to OpenAI's system. You can retrieve logs through the API, but they are not in your Splunk/Elasticsearch/Datadog pipeline unless you build a custom `TraceProcessor` to export them.

## Summary Decision Table

| Scenario | Choice | Why |
|---|---|---|
| Reads PII or financial data | Function tool | Data sovereignty |
| Runs user-submitted code | Hosted tool | Sandbox security |
| Capability is complex to build (browser, PDF) | Hosted tool | Build-vs-buy economics |
| Wraps an existing internal API | Function tool | Thin adapter, zero new infra |
| High-frequency, low-latency calls | Function tool | Avoid extra network hops |
| Needs full audit trail in your SIEM | Function tool | Your logs, your retention |
| Prototyping / MVP | Hosted tool | Fastest path to working |
| Requires offline / air-gapped execution | Function tool | No external API dependency |

## Interview Takeaway

When asked "Function tool vs hosted tool — how do you decide?", structure your answer around the three axes: data (sovereignty), safety (code execution), and cost (build vs buy). Then give a concrete example for each axis from your experience or from the patterns above. The ability to articulate this decision framework — rather than listing API differences — is what separates a Lead AI Engineer from a developer who has read the docs.

The kick-off prompt for this post: *"Production decision. Hosted tools run on OpenAI infra, function tools run locally."*

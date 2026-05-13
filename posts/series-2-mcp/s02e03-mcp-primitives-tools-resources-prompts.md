# MCP Primitives: Tools, Resources, and Prompts

MCP defines three capability primitives that a server can expose: **tools**, **resources**, and **prompts**. Each serves a different purpose in the host-agent interaction, and choosing the right one for the job is a design decision that separates a thoughtful integration from a haphazard one.

Interviewers love asking: *"When would you expose something as a tool vs a resource?"* This post gives you the framework to answer that precisely.

---

## The Three Primitives at a Glance

| Primitive | What it does | When to use | Analogy |
|-----------|-------------|-------------|---------|
| **Tool** | An action the LLM can *invoke* to affect the world | Mutations, computations, external API calls | A function call — input in, output out, side effects |
| **Resource** | Data the host can *read* (or subscribe to) | Static or dynamic data the LLM needs context from | A file or API endpoint — read-only, content-addressable |
| **Prompt** | A template the host can *render* into a conversation | Pre-written instructions, few-shot examples, system prompts | A macro or snippet — text that gets inserted into the dialogue |

---

## Tools: Actions That Change State

Tools are the workhorse of MCP. They are operations the LLM decides to call based on its reasoning loop. A tool:

- Accepts typed arguments
- Returns typed content
- Can have side effects (create a ticket, send an email, query a database)

### Defining a Tool

```python
@mcp.tool()
def create_support_ticket(
    customer_id: str,
    subject: str,
    priority: int = 3
) -> str:
    """Create a support ticket in the CRM system."""
    ticket_id = crm_api.create_ticket(customer_id, subject, priority)
    return f"Created ticket {ticket_id}"
```

### Tool Response Format

Tools return a list of content items. Each item has a `type`:

- `text` — plain or markdown text
- `image` — base64-encoded image data (with `mimeType`)
- `resource` — an embedded resource (resource content inlined in the response)
- `audio` / `video` — streaming-ready media content

```python
from mcp.types import TextContent, ImageContent

@mcp.tool()
def get_chart(metric: str) -> list[TextContent | ImageContent]:
    chart_data = generate_chart(metric)
    return [
        TextContent(type="text", text=f"{metric} chart generated"),
        ImageContent(type="image", data=chart_data, mimeType="image/png")
    ]
```

### Tool Design Heuristics

For FTSE 100 production systems:

- **One tool, one responsibility** — don't create a "super tool" that accepts a `mode` parameter to do different things. Each distinct action gets its own tool definition. LLMs choose better when the semantic boundary is clear.
- **Return structured data** — return dicts/lists, not formatted strings. The host may need to process the result programmatically.
- **Be idempotent where possible** — if a tool creates a resource, consider supporting an idempotency key to avoid duplicates on retry.

---

## Resources: Read-Only Context

Resources expose data to the host. Unlike tools, the LLM doesn't "call" a resource — the host fetches it and includes the content in the conversation context.

A resource has:

- A **URI** (e.g., `crm://customers/{id}`, `docs://api/v2/overview`)
- A **MIME type** (text/markdown, application/json, image/png)
- Optional **subscription** support — the host can watch for changes

### Defining a Resource

```python
@mcp.resource("crm://customers/{customer_id}")
def get_customer_info(customer_id: str) -> str:
    """Get customer profile information."""
    customer = crm_api.get_customer(customer_id)
    return f"Name: {customer.name}\nEmail: {customer.email}\nTier: {customer.tier}"

@mcp.resource("docs://api/v2/overview")
def api_overview() -> str:
    """API v2 documentation overview."""
    return read_file("docs/api-v2-overview.md")
```

### Resource Templates

Parameterized resources use URI templates (RFC 6570):

```python
@mcp.resource("crm://tickets/{status}?limit={limit}")
def list_tickets(status: str = "open", limit: int = 10) -> str:
    """List tickets filtered by status."""
    tickets = crm_api.list_tickets(status=status, limit=limit)
    return "\n".join(f"#{t.id}: {t.subject}" for t in tickets)
```

### When to Use Resources vs Tools

This is the interview question. Here's the decision framework:

| Criterion | Use a Resource | Use a Tool |
|-----------|---------------|------------|
| Read-only data | Yes | No |
| Has side effects | No | Yes |
| Data is large/paginated | Yes (host fetches incrementally) | No (returned in one response) |
| Content should be in context automatically | Yes (host can pre-fetch) | No (LLM decides to call) |
| Needs LLM reasoning to decide | No | Yes |

**Example**: A documentation lookup should be a resource — the host fetches docs and places them in context automatically. A ticket creation should be a tool — the LLM decides when to create one and what arguments to use.

---

## Prompts: Reusable Templates

Prompts are pre-written templates that the host can render. They're not called by the LLM but by the host application to inject structured content into the conversation.

### Defining a Prompt

```python
@mcp.prompt()
def support_agent_intro(customer_name: str) -> str:
    """System prompt for a customer support agent."""
    return f"""You are a customer support agent for Acme Corp.
Your customer is {customer_name}.
Be polite, helpful, and efficient.
Always verify customer identity before making account changes.
If you cannot resolve the issue, escalate to a human agent."""

@mcp.prompt()
def ticket_response_format() -> str:
    """Format requirements for ticket responses."""
    return """When responding to a ticket, use this format:

## Summary
[one-line summary of the issue]

## Resolution
[detailed steps taken]

## Status
[resolved / pending / escalated]
"""
```

### Prompt Arguments

Prompts can accept arguments that are rendered into the template:

```python
@mcp.prompt()
def escalation_reason(issue_type: str, priority: int) -> str:
    return f"""This ticket has been escalated.
Issue type: {issue_type}
Priority: {priority}
Reason for escalation: [to be completed by agent]"""
```

### When Prompts Make Sense

In practice, prompts are the least-used primitive because most hosts (Claude Desktop, agent frameworks) manage their own system prompts. But they are valuable when:

- Multiple servers provide domain-specific prompt fragments that compose together
- You want version-controlled, server-side prompt management
- A tool result needs a specific interpretation context

---

## Composing Primitives in Practice

A real MCP server will typically expose a mix:

```python
@mcp.tool()
def search_products(query: str) -> list[dict]:
    """Search the product catalog."""
    return catalog_api.search(query)

@mcp.resource("products://{product_id}")
def product_details(product_id: str) -> str:
    """Get full product details."""
    return catalog_api.get_product(product_id)

@mcp.prompt()
def sales_agent_template() -> str:
    return "You are a sales agent. Help the customer find products..."
```

The host flow:
1. Connect, initialize, discover capabilities
2. Pre-fetch relevant resources (e.g., product catalog CSV)
3. LLM reasons and decides to call `search_products`
4. LLM reads returned product IDs, host fetches `products://{id}` for details
5. LLM generates response using the sales prompt template

---

## Common Pitfall: Overusing Resources

The most common mistake is exposing everything as a resource. Resources are pre-fetched by the host, which means they consume context window. If a resource returns 10,000 tickets, every LLM call pays the token cost of reading those tickets.

**Rule of thumb**: If the LLM needs to *decide* whether to access data, make it a tool. If the data is always relevant context, make it a resource. If you're unsure, start with a tool — it's easier to cache a tool result than to shrink an oversized resource.

---

## Interview Takeaway

"When I design an MCP server, I think in terms of the three primitives. Tools for actions with side effects — the LLM calls them. Resources for read-only data — the host fetches them. Prompts for reusable instructions — the host renders them. The key design question is always: who decides this data is relevant — the LLM or the host?"

**Next up:** *Stdio vs SSE Transport: Choosing the Right MCP Transport* — how to decide the transport layer for your deployment environment.

# MCP as a Universal Service Layer for Agents

We've connected MCP servers to LangGraph and to the OpenAI Agents SDK. Now let's step back and see the architecture that emerges: **MCP as a universal service layer** — a single, protocol-defined interface that any agent framework can use to access any internal capability.

For a Lead AI Engineer at an FTSE 100 company, this is the killer use case. Your organisation has dozens of internal APIs (CRM, billing, inventory, HR, procurement, analytics). Every team wants to build agents, but every framework speaks a different tool dialect. MCP solves this by providing a framework-agnostic tool interface.

---

## The Problem: Framework Proliferation

Without MCP, each agent framework requires its own tool integration:

```
LangGraph Agent          OpenAI SDK Agent         CrewAI Agent
     |                         |                       |
     v                         v                       v
  @tool def                 @function_tool          @tool def
  crm_search():            def crm_search():        def crm_search():
     |                         |                       |
     v                         v                       v
  CRM API                  CRM API                  CRM API
  (HTTP client)            (HTTP client)            (HTTP client)
```

Every framework rewrites the same HTTP calls. Every team duplicates auth logic, error handling, and rate limiting. If the CRM API changes its contract, every agent team must update their tools.

---

## The Solution: MCP Service Layer

With MCP, the tool implementation lives in one place — the MCP server:

```
LangGraph Agent          OpenAI SDK Agent         CrewAI Agent
     |                         |                       |
     v                         v                       v
  MCP Adapter              MCP Adapter              MCP Adapter
     |                         |                       |
     +-------------------------+-----------------------+
                              |
                         MCP Server
                              |
                         Internal APIs
                         (CRM, Billing, etc.)
```

Each framework connects via a thin adapter (10-30 lines). The adapter discovers tools from the MCP server and converts them to the framework's native tool format. The tool implementation itself lives in the MCP server, shared by all frameworks.

---

## Architecture: The Universal Service Layer

```
                    +------------------------------------+
                    |         Agent Farm                 |
                    |  +----------+  +---------+  +----+ |
                    |  | LangGraph |  | OpenAI  |  |Crew| |
                    |  | Agent     |  | SDK     |  | AI | |
                    |  +-----+----+  +----+----+  +-+--+ |
                    |        |            |          |    |
                    +--------+------------+----------+----+
                             |            |
                    +--------v------------v----------+
                    |      MCP Protocol (SSE)        |
                    +--------+----------------+------+
                             |                |
                    +--------v--------+  +----v----------+
                    |  MCP Server     |  |  MCP Server   |
                    |  (CRM + Billing)|  |  (Inventory)  |
                    +--------+--------+  +-------+-------+
                             |                    |
                    +--------v--------+  +--------v-------+
                    |  CRM REST API   |  | Inventory gRPC |
                    +-----------------+  +----------------+
```

---

## Designing the Service Layer

### 1. One MCP Server per Domain Boundary

Don't build one monolithic MCP server. Build one per bounded context:

```yaml
servers:
  crm:
    port: 8001
    apis: [customer, ticket, contact]
  billing:
    port: 8002
    apis: [invoice, payment, subscription]
  inventory:
    port: 8003
    apis: [product, stock, warehouse]
  hr:
    port: 8004
    apis: [employee, leave, timesheet]
```

Each server is independently deployable, scalable, and versioned. An agent connects only to the servers it needs.

### 2. Standardized Auth at the MCP Layer

Centralize authentication in the MCP server, not in individual tools:

```python
from fastapi import HTTPException, Depends
from fastapi.security import HTTPBearer

security = HTTPBearer()

class AuthenticatedMCPServer:
    def __init__(self, name: str):
        self.mcp = FastMCP(name)
        self._register_auth()

    def _register_auth(self):
        @self.mcp.middleware("call")
        async def auth_middleware(request: dict):
            token = request.get("meta", {}).get("authorization")
            if not self._validate_token(token):
                raise HTTPException(status_code=401, detail="Invalid token")
            return request
```

Each agent gets a service account token. The MCP server validates the token and logs the call for audit.

### 3. Unified Error Mapping

Map internal API errors to consistent MCP errors:

```python
ERROR_MAP = {
    400: "INVALID_ARGUMENT",
    401: "UNAUTHENTICATED",
    403: "PERMISSION_DENIED",
    404: "NOT_FOUND",
    429: "RATE_LIMITED",
    500: "INTERNAL_ERROR",
    503: "UNAVAILABLE"
}

@mcp.tool()
def get_customer(customer_id: str) -> dict:
    try:
        response = crm_api.get(f"/customers/{customer_id}")
        response.raise_for_status()
        return response.json()
    except requests.HTTPError as e:
        error_code = ERROR_MAP.get(e.response.status_code, "UNKNOWN")
        return {
            "isError": True,
            "content": [{"type": "text", "text": f"{error_code}: {e.response.text}"}]
        }
```

---

## Universal Adapter Pattern

Once your MCP servers exist, the adapter pattern for any framework is the same:

```python
# Generic MCP adapter template
class GenericMCPAdapter:
    async def connect(self, url: str):
        # 1. Open transport (stdio or SSE)
        # 2. Initialize session
        # 3. Discover tools

    async def get_native_tools(self) -> list:
        # 4. Wrap each MCP tool in the framework's tool format
        #    (BaseTool, function_tool, @tool, etc.)
        pass
```

This adapter is the only code that changes per framework. Everything else is shared.

---

## Framework-Agnostic Auth

Because MCP carries metadata with each request, you can implement auth at the protocol layer, not the framework layer:

```python
# Agent configures auth once
agent = Agent(
    name="support_agent",
    instructions="...",
    tools=mcp_adapter.get_tools(
        metadata={"authorization": "Bearer <jwt>"}
    )
)

# MCP server validates every tool call
@mcp.middleware("call")
async def check_auth(ctx: Context):
    token = ctx.meta.get("authorization", "")
    claims = verify_jwt(token)
    ctx.user = claims["sub"]
    ctx.roles = claims["roles"]
```

This means one auth policy across all agent frameworks.

---

## Real-World Example: FTSE 100 Service Layer

Imagine an enterprise with these internal APIs:

| API | Domain | MCP Server | Tools |
|-----|--------|------------|-------|
| Salesforce REST | CRM | `mcp-crm:8001` | `search_customers`, `get_account`, `create_opportunity` |
| Zuora REST | Billing | `mcp-billing:8002` | `get_invoice`, `process_refund`, `list_subscriptions` |
| NetSuite SOAP | Inventory | `mcp-inventory:8003` | `check_stock`, `reserve_item`, `get_warehouse` |
| Workday REST | HR | `mcp-hr:8004` | `get_employee`, `submit_leave_request` |
| Jira REST | Engineering | `mcp-jira:8005` | `search_issues`, `create_ticket`, `get_sprint` |

A customer support agent built with LangGraph would connect to the CRM and billing servers. An internal IT agent built with OpenAI SDK would connect to HR and Jira servers. Both share the same MCP infrastructure.

### Agent Configuration

```python
# Customer support agent (LangGraph)
support_agent = build_langgraph_agent([
    "mcp-crm.internal:8001",
    "mcp-billing.internal:8002",
])

# IT helpdesk agent (OpenAI SDK)
it_agent = build_openai_agent([
    "mcp-hr.internal:8004",
    "mcp-jira.internal:8005",
])
```

Both `build_langgraph_agent` and `build_openai_agent` use the same `MCPClientManager` under the hood, just with different adapter wrappers.

---

## Operational Benefits

| Without MCP | With MCP |
|-------------|----------|
| Each agent team writes its own API clients | One MCP server per domain, all agents share it |
| API contract changes require N agent updates | Change the MCP server, all agents adapt (or old version keeps working) |
| Auth logic duplicated per framework | Auth at the MCP layer, one policy |
| No central audit of agent tool usage | Every tool call is logged by the MCP server |
| New agents can't talk to old APIs | All APIs have an MCP interface |

---

## Performance Considerations

For FTSE 100 scale, consider:

- **Connection pooling** — MCP SSE servers handle multiple concurrent agents. Use async I/O to avoid blocking one agent by another.
- **Caching** — read-only tools (resource lookups) benefit from server-side caching. MCP's resource subscription model helps.
- **Latency budget** — each MCP hop adds ~1-5ms LAN latency. For an agent loop making 5-10 tool calls, that's 5-50ms total — negligible compared to LLM inference time (500-5000ms).
- **Graceful degradation** — if an MCP server is down, its tools should return a clear error rather than crashing the agent.

---

## Interview Takeaway

"MCP as a universal service layer decouples tool implementation from agent framework. At our FTSE 100, we deploy one MCP server per domain boundary — CRM, billing, inventory — each independently scalable and versioned. Any agent framework connects via a thin adapter. When a new team wants to build agents, they don't need to learn five API clients — they just point to the MCP servers they need. This is the architecture that scales across the enterprise."

**Next up:** *MCP vs Function Calling vs Plugin Architectures: A Decision Framework* — when to use MCP versus alternatives.

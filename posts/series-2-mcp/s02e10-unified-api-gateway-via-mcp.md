# Unified API Gateway via MCP: Connecting 10 Internal APIs to Any Agent Framework

**Read time: ~15 minutes | Series 2 Showcase**

---

You're a Lead AI Engineer at an FTSE 100 company. Your organisation has 10 internal REST APIs — CRM, billing, inventory, HR, procurement, analytics, document management, ticketing, notifications, and reporting. Three different teams want to build agents using three different frameworks: LangGraph, OpenAI Agents SDK, and CrewAI.

Your task: connect all 10 APIs to all 3 frameworks without writing 30 integrations.

This is the problem MCP was designed to solve. This article walks through building a production MCP gateway that wraps 10 internal APIs behind a unified protocol, then connects it to every major agent framework.

---

## The Architecture

```
                          +-----------------------------------+
                          |         Agent Farm               |
                          |  +----------+  +---------+       |
                          |  |LangGraph |  | OpenAI  |       |
                          |  | Agent    |  | SDK Agent|       |
                          |  +----+-----+  +----+----+       |
                          |       |              |            |
                          +-------+--------------+------------+
                                  |              |
                          +-------v--------------v------+
                          |    MCP Gateway (SSE)        |
                          |    localhost:8000/sse        |
                          +-------+--------------+------+
                                  |              |
         +------------------------+--------------+------------------------+
         |             |             |             |             |        |
    +----v---+   +----v---+   +----v---+   +----v---+   +----v---+  +---v----+
    | CRM    |   |Billing |   |Inven-  |   |  HR    |   |Procure |  |Analytics|
    | (SFDC) |   |(Zuora) |   |tory    |   |(WD)    |   |(SAP)   |  |(Snow)   |
    +--------+   +--------+   +--------+   +--------+   +--------+  +---------+
    ... and 4 more APIs ...
```

One MCP gateway. Ten APIs. Three agent frameworks.

---

## Step 1: Design the MCP Gateway

### Gateway Server Structure

```python
from mcp.server.fastmcp import FastMCP
from token_bucket import TokenBucket
import logging, os, json
from typing import Any

logger = logging.getLogger("mcp-gateway")

# Rate limiters — one per domain
rate_limiters = {
    "crm": TokenBucket(rate=10, capacity=20),
    "billing": TokenBucket(rate=5, capacity=10),
    "inventory": TokenBucket(rate=20, capacity=40),
    "hr": TokenBucket(rate=3, capacity=6),
    "procurement": TokenBucket(rate=8, capacity=16),
    "analytics": TokenBucket(rate=2, capacity=4),
    "documents": TokenBucket(rate=10, capacity=20),
    "ticketing": TokenBucket(rate=15, capacity=30),
    "notifications": TokenBucket(rate=30, capacity=60),
    "reporting": TokenBucket(rate=1, capacity=2),
}

# Auth config
API_KEYS = json.loads(os.environ.get("MCP_API_KEYS", "{}"))

gateway = FastMCP("Enterprise API Gateway")
```

---

## Step 2: Implement the Ten API Modules

Each internal API becomes a set of MCP tools. Here are three representative examples:

### CRM Module (Salesforce)

```python
import httpx

CRM_BASE = os.environ["CRM_API_URL"]
CRM_TOKEN = os.environ["CRM_API_TOKEN"]

@gateway.tool()
async def crm_search_customers(query: str, limit: int = 10) -> list[dict]:
    """Search customers in CRM by name, email, or account number."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{CRM_BASE}/search",
            params={"q": query, "limit": limit},
            headers={"Authorization": f"Bearer {CRM_TOKEN}"}
        )
        resp.raise_for_status()
        return resp.json()["records"]

@gateway.tool()
async def crm_get_account(account_id: str) -> dict:
    """Get full account details by account ID."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{CRM_BASE}/accounts/{account_id}",
            headers={"Authorization": f"Bearer {CRM_TOKEN}"}
        )
        if resp.status_code == 404:
            return {"isError": True, "content": [{"type": "text", "text": f"Account {account_id} not found"}]}
        resp.raise_for_status()
        return resp.json()

@gateway.tool()
async def crm_create_opportunity(
    account_id: str,
    product: str,
    value: float,
    stage: str = "prospecting"
) -> dict:
    """Create a new sales opportunity in CRM."""
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{CRM_BASE}/opportunities",
            json={
                "accountId": account_id,
                "product": product,
                "value": value,
                "stage": stage
            },
            headers={"Authorization": f"Bearer {CRM_TOKEN}"}
        )
        resp.raise_for_status()
        return resp.json()
```

### Billing Module (Zuora)

```python
@gateway.tool()
async def billing_get_invoice(invoice_id: str) -> dict:
    """Get invoice details by invoice ID."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{BILLING_BASE}/invoices/{invoice_id}",
            headers={"Authorization": f"Bearer {BILLING_TOKEN}"}
        )
        if resp.status_code == 404:
            return {"isError": True, "content": [{"type": "text", "text": f"Invoice {invoice_id} not found"}]}
        resp.raise_for_status()
        return resp.json()

@gateway.tool()
async def billing_list_invoices(customer_id: str, status: str = "open") -> list[dict]:
    """List invoices for a customer, optionally filtered by status."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{BILLING_BASE}/customers/{customer_id}/invoices",
            params={"status": status},
            headers={"Authorization": f"Bearer {BILLING_TOKEN}"}
        )
        resp.raise_for_status()
        return resp.json()

@gateway.tool()
async def billing_process_refund(invoice_id: str, amount: float, reason: str) -> dict:
    """Process a refund for a given invoice."""
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{BILLING_BASE}/refunds",
            json={
                "invoiceId": invoice_id,
                "amount": amount,
                "reason": reason
            },
            headers={"Authorization": f"Bearer {BILLING_TOKEN}"}
        )
        resp.raise_for_status()
        return resp.json()
```

### Inventory Module (NetSuite)

```python
@gateway.tool()
async def inventory_check_stock(sku: str, warehouse_id: str = "default") -> dict:
    """Check current stock level for a product SKU."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{INVENTORY_BASE}/stock/{sku}",
            params={"warehouse": warehouse_id},
            headers={"Authorization": f"Bearer {INVENTORY_TOKEN}"}
        )
        resp.raise_for_status()
        data = resp.json()
        return {
            "sku": sku,
            "available": data["quantity"],
            "reserved": data["reserved"],
            "warehouse": warehouse_id
        }

@gateway.tool()
async def inventory_reserve_item(order_id: str, sku: str, quantity: int) -> dict:
    """Reserve inventory items for an order."""
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{INVENTORY_BASE}/reserve",
            json={
                "orderId": order_id,
                "sku": sku,
                "quantity": quantity
            },
            headers={"Authorization": f"Bearer {INVENTORY_TOKEN}"}
        )
        if resp.status_code == 409:
            return {"isError": True, "content": [{"type": "text", "text": f"Insufficient stock for {sku}"}]}
        resp.raise_for_status()
        return resp.json()
```

The remaining 7 modules (HR, Procurement, Analytics, Documents, Ticketing, Notifications, Reporting) follow the same pattern — one Python file per module, each exposing `@gateway.tool()` functions.

---

## Step 3: Cross-Cutting Concerns

### Auth Middleware

```python
import jwt

VALID_TOKENS = {}  # In production: JWKS endpoint or OAuth2 introspection

@gateway.middleware("call")
async def auth_middleware(request: dict):
    meta = request.get("meta", {})
    token = meta.get("authorization", "").replace("Bearer ", "")

    try:
        payload = jwt.decode(token, os.environ["JWT_SECRET"], algorithms=["HS256"])
        request["_user"] = payload["sub"]
        request["_roles"] = payload.get("roles", [])
    except jwt.InvalidTokenError:
        return {
            "jsonrpc": "2.0",
            "id": request.get("id"),
            "error": {"code": -32001, "message": "Authentication failed"}
        }

    # RBAC check
    tool_name = request.get("params", {}).get("name", "")
    required_role = TOOL_ROLE_MAP.get(tool_name, "user")
    if required_role not in request["_roles"]:
        return {
            "jsonrpc": "2.0",
            "id": request.get("id"),
            "error": {"code": -32003, "message": "Forbidden"}
        }

    return request
```

### Rate Limiting Middleware

```python
@gateway.middleware("call")
async def rate_limit_middleware(request: dict):
    tool_name = request.get("params", {}).get("name", "")
    domain = tool_name.split("_")[0]

    if domain in rate_limiters:
        limiter = rate_limiters[domain]
        if not await limiter.acquire():
            return {
                "jsonrpc": "2.0",
                "id": request.get("id"),
                "result": {
                    "content": [{"type": "text", "text": f"RATE_LIMITED: {domain} API rate limit exceeded. Try again later."}],
                    "isError": True
                }
            }
    return request
```

### Audit Logging

```python
@gateway.middleware("call")
async def audit_middleware(request: dict):
    tool_name = request.get("params", {}).get("name", "")
    user = request.get("_user", "unknown")
    params = request.get("params", {}).get("arguments", {})

    logger.info(json.dumps({
        "event": "tool_call",
        "tool": tool_name,
        "user": user,
        "params": params,
        "timestamp": datetime.utcnow().isoformat()
    }))

    # In production: write to a secure audit log (e.g., ELK, Splunk, or immutable store)
    return request
```

---

## Step 4: Run the Gateway

```python
if __name__ == "__main__":
    gateway.run(
        transport="sse",
        host="0.0.0.0",
        port=8000
    )
```

```bash
python enterprise_gateway.py
```

The gateway is now live at `http://localhost:8000/sse`. Let's verify:

```bash
# List all available tools (requires auth)
curl -X POST http://localhost:8000/sse \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","method":"tools/list","id":1}'
```

Response should list all tools from all 10 modules — approximately 30+ tools.

---

## Step 5: Connect to LangGraph

```python
import asyncio
from mcp import ClientSession
from mcp.client.sse import sse_client
from langgraph.graph import StateGraph, MessagesState, START, END
from langgraph.prebuilt import ToolNode, tools_condition
from langchain_openai import ChatOpenAI
from langchain_core.tools import BaseTool
from langchain_core.messages import HumanMessage, SystemMessage
from typing import Any

class GatewayToolWrapper(BaseTool):
    def __init__(self, session: ClientSession, tool_name: str, description: str, timeout: float = 30.0):
        super().__init__()
        self._name = tool_name
        self._description = description
        self.session = session
        self.timeout = timeout

    @property
    def name(self) -> str: return self._name

    @property
    def description(self) -> str: return self._description

    async def _arun(self, **kwargs: Any) -> str:
        try:
            result = await asyncio.wait_for(
                self.session.call_tool(self._name, arguments=kwargs),
                timeout=self.timeout
            )
            if result.isError:
                error_text = "; ".join(item.text for item in result.content if hasattr(item, 'text'))
                return f"TOOL_ERROR: {error_text}"
            texts = [item.text for item in result.content if hasattr(item, 'text')]
            return "\n".join(texts)
        except asyncio.TimeoutError:
            return f"TOOL_ERROR: {self._name} timed out after {self.timeout}s"

async def build_langgraph_agent(gateway_url: str, token: str):
    # Connect to MCP gateway
    headers = {"Authorization": f"Bearer {token}"}
    read, write = await sse_client(gateway_url, headers=headers).__aenter__()
    session = await ClientSession(read, write).__aenter__()
    await session.initialize()

    # Discover tools
    tools_result = await session.list_tools()
    tools = []
    for t in tools_result.tools:
        tools.append(GatewayToolWrapper(
            session=session,
            tool_name=t.name,
            description=t.description or ""
        ))

    # Build LangGraph
    llm = ChatOpenAI(model="gpt-4o")
    tool_node = ToolNode(tools)
    llm_with_tools = llm.bind_tools(tools)

    def call_model(state: MessagesState):
        response = llm_with_tools.invoke(state["messages"])
        return {"messages": [response]}

    graph = StateGraph(MessagesState)
    graph.add_node("agent", call_model)
    graph.add_node("tools", tool_node)
    graph.add_conditional_edges("agent", tools_condition)
    graph.add_edge("tools", "agent")
    graph.add_edge(START, "agent")

    return graph.compile()

# Run
async def main():
    agent = await build_langgraph_agent(
        "http://mcp-gateway.internal:8000/sse",
        token=os.environ["LANGGRAPH_SERVICE_TOKEN"]
    )
    result = await agent.ainvoke({
        "messages": [
            SystemMessage(content="You are an enterprise assistant with access to CRM, billing, and inventory systems."),
            HumanMessage(content="Find customer Acme Corp in CRM, check their open invoices, and verify we have stock for product SKU-001 in the default warehouse.")
        ]
    })
    print(result["messages"][-1].content)

asyncio.run(main())
```

---

## Step 6: Connect to OpenAI Agents SDK

```python
from agents import Agent, function_tool, Runner, RunContextWrapper
from mcp import ClientSession
from mcp.client.sse import sse_client
from typing import Any
import asyncio, json

class OpenAIGatewayAdapter:
    def __init__(self, url: str, token: str):
        self.url = url
        self.token = token
        self.session = None

    async def connect(self):
        headers = {"Authorization": f"Bearer {self.token}"}
        read, write = await sse_client(self.url, headers=headers).__aenter__()
        self.session = await ClientSession(read, write).__aenter__()
        await self.session.initialize()

    async def get_tools(self):
        tools_result = await self.session.list_tools()
        sdk_tools = []

        for mcp_tool in tools_result.tools:
            tool_name = mcp_tool.name
            tool_desc = mcp_tool.description or ""
            session = self.session

            @function_tool(name_override=tool_name, description_override=tool_desc)
            async def wrapped(ctx: RunContextWrapper, **kwargs: Any) -> str:
                try:
                    result = await asyncio.wait_for(
                        session.call_tool(tool_name, arguments=kwargs),
                        timeout=30.0
                    )
                    if result.isError:
                        errs = "; ".join(i.text for i in result.content if hasattr(i, 'text'))
                        return f"TOOL_ERROR: {errs}"
                    texts = [i.text for i in result.content if hasattr(i, 'text')]
                    return "\n".join(texts)
                except asyncio.TimeoutError:
                    return f"TOOL_ERROR: {tool_name} timed out"

            sdk_tools.append(wrapped)

        return sdk_tools

async def run_openai_agent():
    adapter = OpenAIGatewayAdapter(
        "http://mcp-gateway.internal:8000/sse",
        token=os.environ["OPENAI_SDK_SERVICE_TOKEN"]
    )
    await adapter.connect()
    tools = await adapter.get_tools()

    agent = Agent(
        name="enterprise_agent",
        instructions="You are an enterprise assistant. You have access to CRM, billing, HR, inventory, ticketing, and reporting systems.",
        tools=tools
    )

    result = await Runner.run(agent, "Create a support ticket for customer ABC-123 about a billing discrepancy on invoice INV-456.")
    print(result.final_output)

asyncio.run(run_openai_agent())
```

---

## Step 7: Connect to CrewAI

```python
from crewai import Agent, Task, Crew, Process
from mcp import ClientSession
from mcp.client.sse import sse_client
from typing import Any
import asyncio

class CrewMCPTool:
    """CrewAI-compatible wrapper that delegates to MCP gateway."""

    def __init__(self, session: ClientSession, tool_name: str, description: str):
        self.name = tool_name
        self.description = description
        self.session = session

    def run(self, **kwargs) -> str:
        return asyncio.run(self._arun(**kwargs))

    async def _arun(self, **kwargs) -> str:
        result = await self.session.call_tool(self.name, arguments=kwargs)
        texts = [item.text for item in result.content if hasattr(item, 'text')]
        return "\n".join(texts)

async def build_crew():
    # Connect to gateway
    headers = {"Authorization": f"Bearer {os.environ['CREW_SERVICE_TOKEN']}"}
    read, write = await sse_client(
        "http://mcp-gateway.internal:8000/sse",
        headers=headers
    ).__aenter__()
    session = await ClientSession(read, write).__aenter__()
    await session.initialize()

    # Discover tools
    tools_result = await session.list_tools()
    tools = [CrewMCPTool(session, t.name, t.description or "") for t in tools_result.tools]

    # Define CrewAI agents
    researcher = Agent(
        role="Customer Researcher",
        goal="Look up customer information from CRM and billing systems",
        backstory="Expert at navigating enterprise systems to find customer data.",
        tools=tools
    )

    analyst = Agent(
        role="Business Analyst",
        goal="Analyze customer data and generate insights",
        backstory="Skilled at interpreting CRM, billing, and inventory data.",
        tools=tools
    )

    # Tasks
    research = Task(
        description="Find customer ABC-123 in CRM and get their invoice history",
        expected_output="Customer profile and recent invoices",
        agent=researcher
    )

    analysis = Task(
        description="Analyze the customer data and suggest next best actions",
        expected_output="Analysis report with recommendations",
        agent=analyst
    )

    crew = Crew(
        agents=[researcher, analyst],
        tasks=[research, analysis],
        process=Process.sequential
    )

    return crew

async def run_crew():
    crew = await build_crew()
    result = crew.kickoff()
    print(result)

asyncio.run(run_crew())
```

---

## Step 8: Deployment (Docker + Kubernetes)

```dockerfile
FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install mcp httpx pyjwt

COPY enterprise_gateway/ .

EXPOSE 8000
CMD ["python", "enterprise_gateway.py"]
```

```yaml
# kubernetes/deployment.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: mcp-gateway
spec:
  replicas: 3
  selector:
    matchLabels:
      app: mcp-gateway
  template:
    metadata:
      labels:
        app: mcp-gateway
    spec:
      containers:
      - name: gateway
        image: enterprise/mcp-gateway:latest
        ports:
        - containerPort: 8000
        env:
        - name: JWT_SECRET
          valueFrom:
            secretKeyRef:
              name: mcp-auth
              key: jwt-secret
        - name: CRM_API_URL
          value: "http://crm.internal:8080"
        # ... other API URLs ...
        resources:
          requests:
            memory: "256Mi"
            cpu: "250m"
          limits:
            memory: "512Mi"
            cpu: "500m"
        livenessProbe:
          httpGet:
            path: /health
            port: 8000
          initialDelaySeconds: 10
          periodSeconds: 15
```

---

## Step 9: Testing the Unified Gateway

```python
import asyncio
from mcp import ClientSession
from mcp.client.sse import sse_client

async def test_gateway():
    """Integration test — connect and call one tool from each domain."""
    read, write = await sse_client(
        "http://localhost:8000/sse",
        headers={"Authorization": "Bearer test-token"}
    ).__aenter__()
    session = await ClientSession(read, write).__aenter__()
    await session.initialize()

    tools = await session.list_tools()
    print(f"Discovered {len(tools.tools)} tools:\n")
    for t in tools.tools:
        print(f"  {t.name}: {t.description[:60]}...")

    domains = ["crm", "billing", "inventory", "hr", "ticketing"]
    for domain in domains:
        matching = [t for t in tools.tools if t.name.startswith(domain)]
        if matching:
            first_tool = matching[0]
            result = await session.call_tool(first_tool.name, arguments={"query": "test"})
            status = "OK" if not result.isError else f"ERR: {result.content[0].text[:40]}"
            print(f"  [{status}] {first_tool.name}")
        else:
            print(f"  [SKIP] No tools found for {domain}")

asyncio.run(test_gateway())
```

---

## Tradeoffs and Design Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| One gateway vs per-domain servers | One gateway for simplicity in this example | For production FTSE 100, per-domain servers scale better |
| SSE vs stdio | SSE | Multiple agents need concurrent access; Docker deployment |
| Auth at transport vs tool level | Transport (JWT middleware) | Consistent enforcement; single point of auth logic |
| Rate limiting: per-domain | Token bucket per API domain | Prevents one chatty tool from starving another domain |
| Error format | Standardised isError with text content | LLM-friendly error messages the agent can understand |

---

## The Full Picture

```
                          +---------------------------------------+
                          |         Any Agent Framework            |
                          |  LangGraph | OpenAI SDK | CrewAI       |
                          +------------+------------+--------------+
                                       |     |
                          +------------v-----v--------------+
                          |    MCP Adapter Layer              |
                          |    (30 lines per framework)       |
                          +------------+---------------------+
                                       |
                          +------------v---------------------+
                          |    MCP Gateway (SSE)              |
                          |    port 8000                      |
                          |    + Auth (JWT)                   |
                          |    + Rate Limiting (Token Bucket) |
                          |    + Audit Logging                |
                          +----+----+----+----+----+----+----+
                               |    |    |    |    |    |
                          CRM  Bill Inv  HR  Proc Docs ...
```

---

## Interview Takeaway

"The unified MCP gateway is the architecture that scales across a large enterprise. One protocol, ten internal APIs, three agent frameworks — zero duplicated tool code. The gateway handles auth centrally with JWT, rate-limits per API domain to protect downstream systems, logs every tool call for audit compliance, and presents a consistent error format that any agent framework can handle. When we add an eleventh API, we deploy new tools to the gateway and every agent discovers them automatically on next connection. That's the power of MCP as a universal service layer — it decouples tool provision from agent consumption, and at FTSE 100 scale, that decoupling is worth every line of infrastructure code."

---

*This concludes Series 2: MCP — Model Context Protocol (Consumer to Builder). Next up: Series 3 — Async Python for Agent Workloads.*

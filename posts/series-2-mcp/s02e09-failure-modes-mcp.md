# Failure Modes of MCP: Rate Limiting, Auth, Error Handling

MCP makes connecting agents to tools easy. But easy connections mean easy mistakes — and production FTSE 100 systems fail hard without rate limiting, auth, and proper error handling.

This post covers the failure modes you'll encounter running MCP at scale, and the patterns to prevent them.

---

## Failure Mode 1: Rate Limiting (The Chatty Agent Problem)

An agent loop can call the same tool dozens of times in seconds. If that tool wraps an API with a rate limit, you'll hit 429s fast.

### The Problem

```
Agent: calls search_crm("customer_A")
Agent: calls search_crm("customer_B")
Agent: calls search_crm("customer_C")
  ... 10 more calls in 2 seconds ...
CRM API: 429 Too Many Requests
Agent: ERROR → retry → still 429 → agent confused
```

### Solution 1: Server-Side Rate Limiting with Token Bucket

```python
import time
import asyncio
from collections import defaultdict

class TokenBucket:
    """Token bucket rate limiter per tool or per client."""

    def __init__(self, rate: float, capacity: int):
        self.rate = rate          # tokens per second
        self.capacity = capacity  # max tokens
        self.tokens = capacity
        self.last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> bool:
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self.last_refill
            self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
            self.last_refill = now

            if self.tokens >= 1:
                self.tokens -= 1
                return True
            return False

class RateLimitedMCPServer:
    def __init__(self):
        self.mcp = FastMCP("Enterprise Server")
        self.buckets = defaultdict(lambda: TokenBucket(rate=10, capacity=20))

    async def rate_limit_middleware(self, request: dict):
        tool_name = request.get("params", {}).get("name", "unknown")
        bucket = self.buckets[tool_name]

        if not await bucket.acquire():
            raise RateLimitError(
                f"Tool {tool_name} rate limit exceeded. Try again shortly."
            )
        return request
```

### Solution 2: Token Bucket per API

For tools that wrap APIs with different rate limits:

```python
RATE_LIMITS = {
    "search_crm": TokenBucket(rate=5, capacity=10),    # CRM: 5 req/s
    "create_ticket": TokenBucket(rate=1, capacity=3),  # Jira: 1 req/s
    "get_weather": TokenBucket(rate=20, capacity=50),  # Free API: 20 req/s
}
```

### Solution 3: Client-Side Backoff

The MCP client should implement exponential backoff:

```python
import random
import asyncio

async def call_with_retry(session, tool_name: str, arguments: dict, max_retries=3):
    for attempt in range(max_retries):
        try:
            result = await session.call_tool(tool_name, arguments=arguments)
            if result.isError and "RATE_LIMITED" in str(result.content):
                wait = (2 ** attempt) + random.uniform(0, 1)
                await asyncio.sleep(wait)
                continue
            return result
        except Exception as e:
            if "429" in str(e) and attempt < max_retries - 1:
                wait = (2 ** attempt) + random.uniform(0, 1)
                await asyncio.sleep(wait)
                continue
            raise
    raise Exception(f"Tool {tool_name} failed after {max_retries} retries")
```

---

## Failure Mode 2: Authentication (The Unauthorised Tool Access)

Without auth, anyone who can reach your SSE endpoint can call any tool.

### The Problem

```
curl http://mcp-server.internal:8000/sse
→ SSE connection accepted
→ Any tool call succeeds
→ No audit trail of who called it
```

### Solution: OAuth2 Client Credentials at the Transport Level

```python
from fastapi import FastAPI, HTTPException, Depends
from fastapi.security import HTTPBearer
import jwt

app = FastAPI()
security = HTTPBearer()

# MCP SSE endpoint with auth
@app.post("/mcp/message")
async def handle_message(
    request: dict,
    credentials = Depends(security)
):
    # Validate JWT
    try:
        payload = jwt.decode(
            credentials.credentials,
            os.environ["JWT_SECRET"],
            algorithms=["HS256"]
        )
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

    # Extract identity for audit
    service_account = payload["sub"]
    roles = payload.get("roles", [])

    # Check RBAC
    tool_name = request.get("params", {}).get("name", "")
    if not has_permission(service_account, tool_name, roles):
        raise HTTPException(status_code=403, detail="Forbidden")

    # Log audit
    log_audit(service_account, tool_name, request)

    return await mcp_router.handle(request)
```

### Client Config

```python
class AuthenticatedMCPClient:
    def __init__(self, server_url: str, client_id: str, client_secret: str):
        self.server_url = server_url
        self.token = None
        self._auth(client_id, client_secret)

    def _auth(self, client_id: str, client_secret: str):
        response = requests.post(
            f"{self.server_url}/auth/token",
            json={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret
            }
        )
        self.token = response.json()["access_token"]
```

### For stdio transport

Stdio is inherently secure (process isolation) but can still benefit from tool-level auth when the server itself needs to authenticate to downstream APIs:

```python
@mcp.tool()
def get_salary_data(employee_id: str) -> dict:
    """Only HR admins can access salary data."""
    # Tool-level auth check
    role = current_context.get("role", "")
    if role != "hr_admin":
        return {"isError": True, "content": [{"type": "text", "text": "FORBIDDEN: Insufficient permissions"}]}
    return hr_api.get_salary(employee_id)
```

---

## Failure Mode 3: Error Handling (The Silent Failure)

MCP has two error channels, and confusing them leads to silent failures.

### Channel 1: JSON-RPC Protocol Errors

Errors in the transport/protocol layer (connection failed, method not found, invalid JSON):

```json
{
  "jsonrpc": "2.0",
  "id": "req-001",
  "error": {
    "code": -32601,
    "message": "Method not found",
    "data": {"method": "tools/call_unknown"}
  }
}
```

These are *protocol-level* failures. The client should raise an exception — something is fundamentally wrong.

### Channel 2: Tool-Level Errors (isError)

The tool executed but returned a business-level failure:

```json
{
  "jsonrpc": "2.0",
  "id": "req-001",
  "result": {
    "content": [
      {"type": "text", "text": "Customer not found: ABC-999"}
    ],
    "isError": true
  }
}
```

These are *domain-level* failures. The client should pass the error to the LLM so it can decide what to do (apologize, ask for different input, escalate).

### The Mistake

Treating tool-level errors (`isError: true`) as protocol errors. If your adapter raises an exception on `isError: true`, the LLM never sees the error message and can't recover gracefully.

```python
# WRONG — hides error from LLM
if result.isError:
    raise Exception("Tool failed")

# RIGHT — gives LLM a chance to handle it
if result.isError:
    error_text = "; ".join(item.text for item in result.content)
    return f"Error: {error_text}"  # LLM sees this and can respond
```

### Structured Error Taxonomy

Define a consistent error format across all MCP servers:

| Error Type | MCP Channel | HTTP analogy | Example |
|------------|-------------|-------------|---------|
| Parse error | JSON-RPC error (-32700) | 400 | Malformed JSON payload |
| Invalid params | JSON-RPC error (-32602) | 422 | Missing required argument |
| Rate limited | Tool-level (isError) | 429 | Token bucket exceeded |
| Not found | Tool-level (isError) | 404 | Customer ID doesn't exist |
| Timeout | Adapter-level | 504 | Downstream API timed out |
| Auth failed | Transport-level | 401 | Invalid/expired token |

---

## Failure Mode 4: Connection Management (The Zombie Session)

MCP SSE connections can silently drop. The agent keeps calling tools, getting connection errors, and failing.

### Solution: Health Checks and Reconnection

```python
class ResilientMCPClient:
    def __init__(self, url: str):
        self.url = url
        self.session = None
        self._reconnect_task = None

    async def ensure_connected(self):
        if self.session is None or not self._is_alive():
            await self.connect()

    async def connect(self):
        """Connect with retry."""
        for attempt in range(3):
            try:
                self.session = await self._create_session()
                return
            except Exception as e:
                if attempt == 2:
                    raise
                await asyncio.sleep(2 ** attempt)

    def _is_alive(self) -> bool:
        """Ping the server or check transport health."""
        # SSE: check if the read stream is still open
        # stdio: check if the subprocess is still running
        pass
```

### Graceful Degradation

When an MCP server is down, the agent should degrade gracefully rather than crash:

```python
def build_safe_agent(mcp_tools: list, fallback_response: str):
    for tool in mcp_tools:
        original_call = tool._arun
        async def safe_call(**kwargs):
            try:
                return await original_call(**kwargs)
            except Exception as e:
                logger.error(f"Tool {tool.name} unavailable: {e}")
                return f"I'm sorry, but the {tool.name} service is currently unavailable. {fallback_response}"
        tool._arun = safe_call
    return agent
```

---

## Failure Mode 5: Timeout Everywhere

Every layer in the MCP stack can hang. Set timeouts at each layer:

```
LLM → Tool Call: 30s timeout
    → MCP Server → Downstream API: 25s timeout
        → Internal Service: 20s timeout
```

```python
# MCP tool — server side
@mcp.tool()
async def slow_database_query(query: str) -> list[dict]:
    try:
        result = await asyncio.wait_for(
            database.query(query),
            timeout=20.0
        )
        return result
    except asyncio.TimeoutError:
        return {
            "isError": True,
            "content": [{"type": "text", "text": "TIMEOUT: Database query exceeded 20s"}]
        }

# MCP adapter — client side
async def safe_tool_call(session, tool_name, arguments, timeout=30.0):
    try:
        return await asyncio.wait_for(
            session.call_tool(tool_name, arguments=arguments),
            timeout=timeout
        )
    except asyncio.TimeoutError:
        return {"content": [{"type": "text", "text": f"Tool '{tool_name}' timed out"}], "isError": True}
```

---

## Production Checklist

Before deploying MCP to production:

- [ ] **Rate limiting**: token bucket per tool (server-side) + exponential backoff (client-side)
- [ ] **Auth**: JWT validation on SSE endpoint, service accounts per agent
- [ ] **RBAC**: restrict tool access by service account role
- [ ] **Audit logging**: log every tool call with identity, timestamp, arguments, result
- [ ] **Timeouts**: cascade from agent → adapter → server → downstream API
- [ ] **Health checks**: SSE endpoint `GET /health` returns server status
- [ ] **Graceful degradation**: unavailable tools produce polite error messages, not crashes
- [ ] **Error taxonomy**: consistent error format across all MCP servers

---

## Interview Takeaway

"MCP makes tool integration easy, but production readiness requires the same concerns as any distributed system: rate limiting to protect downstream APIs, auth at the transport layer with JWT validation, cascading timeouts, and a clear error taxonomy that separates protocol errors from business errors. I design the error handling so the LLM can recover gracefully — tool errors are information, not exceptions."

**Next up:** *Unified API Gateway via MCP: Connecting 10 Internal APIs to Any Agent Framework* — the series showcase.

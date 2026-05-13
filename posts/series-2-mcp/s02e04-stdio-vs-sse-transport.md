# Stdio vs SSE Transport: Choosing the Right MCP Transport

MCP defines two standard transports: **stdio** (standard input/output) and **SSE** (Server-Sent Events). The choice between them is one of the first architecture decisions you make when deploying an MCP server, and it has implications for security, scalability, latency, and deployment topology.

This post breaks down the tradeoffs so you can make the right call for your FTSE 100 production environment.

---

## Transport Comparison

| Dimension | stdio | SSE |
|-----------|-------|-----|
| **Connection model** | Subprocess — client spawns the server | HTTP — client connects to a running server |
| **Security boundary** | OS-level process isolation | Network-level (TLS, auth middleware) |
| **Lifetime** | Tied to client lifetime | Server is long-running, independent |
| **Latency** | Near-zero (pipe, no network) | Network RTT |
| **Scaling** | One process per connection | Shared server, multiple connections |
| **Resource sharing** | None — each connection gets a fresh server | Shared — connection pooling, caching across clients |
| **Deployment** | Bundled with the client | Independent service (Docker, k8s) |
| **Debugging** | Harder — invisible pipes | Easier — curl, browser dev tools |
| **Ideal for** | Local CLI tools, desktop agents, dev | Production services, multi-tenant, remote |

---

## How stdio Works

The client spawns the server as a child process and communicates over its stdin/stdout pipes:

```
Client Process                Server Process (child)
┌─────────────┐              ┌──────────────────┐
│ write stdin ──────────────>│ read stdin        │
│              │  JSON-RPC   │                  │
│ read stdout <──────────────│ write stdout     │
└─────────────┘              └──────────────────┘
```

### Client-side code

```python
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

server_params = StdioServerParameters(
    command="python",
    args=["weather_server.py"],
    env={  # optional environment overrides
        "API_KEY": os.environ.get("WEATHER_API_KEY"),
        "LOG_LEVEL": "DEBUG"
    }
)

async with stdio_client(server_params) as (read, write):
    async with ClientSession(read, write) as session:
        await session.initialize()
        # ... use session
```

### Pros

- **No network exposure** — the server is invisible to the network. No open ports, no TLS config, no auth middleware needed.
- **OS process isolation** — each connection runs in its own process. A crash or memory leak in one server doesn't affect others.
- **Simple deployment** — deploy as part of the application package. No separate service to manage.

### Cons

- **No server reuse** — every new client spawns a new process. Startup overhead on every connection.
- **State loss** — if the server loads data on startup (e.g., a large model), that work is repeated per process.
- **Portability issues** — doesn't work across container boundaries. You can't "stdio" into a Docker container from outside.
- **Debugging difficulty** — you can't curl a server. You need to attach a debugger or add logging.

---

## How SSE Works

The client connects to an HTTP endpoint. The server pushes events via SSE (Server-Sent Events); the client sends JSON-RPC requests via HTTP POST:

```
Client                      Server (HTTP)
┌───────────┐              ┌──────────────┐
│ GET /sse  ──────────────>│               │
│           │  SSE stream  │               │
│ <─────────│──────────────│ push events   │
│           │              │               │
│ POST /msg ──────────────>│               │
│           │  JSON-RPC    │               │
│ <─────────│──────────────│ response      │
└───────────┘              └──────────────┘
```

### Client-side code

```python
from mcp.client.sse import sse_client

async with sse_client("http://localhost:8000/sse") as (read, write):
    async with ClientSession(read, write) as session:
        await session.initialize()
        # ... same API after initialization
```

### Server-side (FastMCP)

```python
mcp.run(transport="sse", host="0.0.0.0", port=8000)
```

### Pros

- **Stateless server model** — one server serves many clients. Cache connections, pool database connections, load models once.
- **Horizontal scaling** — put behind a load balancer, run in Kubernetes, scale replicas.
- **Debugging** — curl the SSE endpoint, inspect HTTP traffic, use browser dev tools.
- **Container-friendly** — works with Docker, orchestration platforms, service meshes.

### Cons

- **Network attack surface** — needs TLS, auth middleware, rate limiting, CORS config.
- **Latency** — every request incurs network RTT (though usually negligible within a datacenter).
- **Operational complexity** — now you have a service to deploy, monitor, and scale.
- **SSE limitations** — HTTP/1.1 SSE connections are limited per browser/client (usually 6 per domain). For high-volume agent infrastructure, consider WebSocket-based alternatives or HTTP/2 multiplexing.

---

## Decision Framework

Choose based on your deployment context:

### Use stdio when:

- **The agent runs on a user's machine** — desktop app, CLI tool, VS Code extension
- **The server is a "thin proxy"** — small, stateless, quick to start
- **Security requirements are strict** — no network exposure allowed
- **Single-user, single-session** — no need to share state across connections

### Use SSE when:

- **The server wraps expensive resources** — LLM model, database connection pool, cache
- **Multiple agents need the same tools** — shared service for the org
- **The server runs in a container** — Docker, ECS, Kubernetes
- **You need centralised auth and audit** — OAuth2, API keys, access logs
- **The server must be always-on** — independent of any single client

---

## Hybrid Pattern: stdio + SSE Proxy

For FTSE 100 environments, a common pattern is to deploy the MCP server as an SSE service behind a reverse proxy, but also offer a stdio "sidecar" for local development:

```yaml
# docker-compose.yml
services:
  mcp-server:
    build: .
    ports:
      - "8000:8000"
    environment:
      - MCP_TRANSPORT=sse
      - DB_URL=postgres://...
```

For local dev, developers run:

```bash
python server.py  # runs on stdio by default
```

The same server code works for both — transport is a configuration parameter.

---

## What About WebSocket?

MCP's spec currently defines stdio and SSE as the standard transports. WebSocket is not yet standardised but is commonly implemented as a custom transport:

```python
# Pattern for a custom WebSocket MCP transport
class WebSocketTransport:
    async def connect(self, url: str):
        self.ws = await websockets.connect(url)
    async def read(self):
        return await self.ws.recv()
    async def write(self, message: str):
        await self.ws.send(message)
```

WebSocket is a natural fit for bidirectional streaming and is likely to become a standard transport in a future protocol version.

---

## Production Checklist for SSE

1. **Add rate limiting** — prevent a single agent from flooding the server
2. **Set timeouts** — idle timeout for SSE connections, request timeout for tool calls
3. **Enable TLS** — never expose MCP over plain HTTP in production
4. **Add health checks** — `GET /health` for the orchestrator
5. **Log all tool calls** — audit trail for compliance (FTSE 100 requirement)

---

## Interview Takeaway

"At our FTSE 100, we use SSE in production because our MCP server connects to shared databases and LLM endpoints — we want connection pooling and centralised auth. But our developers run the same server locally on stdio for rapid iteration. The transport abstraction means we don't change a line of tool code between environments."

**Next up:** *Connecting MCP Servers to LangGraph Agents* — integrating MCP tools with LangGraph's state machine.

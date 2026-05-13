# Building Your First MCP Server with FastMCP

In the previous post, we explored the MCP protocol lifecycle at the JSON-RPC level. Now we build. FastMCP is a Python framework that eliminates the boilerplate of writing MCP servers by hand — you define Python functions, and FastMCP handles the wire protocol, capability negotiation, and transport for you.

By the end of this post, you'll have a working MCP server that a LangGraph agent, OpenAI SDK agent, or Claude Desktop can talk to.

---

## Why FastMCP?

Writing an MCP server from scratch requires implementing the full JSON-RPC 2.0 handler: `initialize`, `tools/list`, `tools/call`, error serialization, capability negotiation, and transport management. That's ~300+ lines of protocol glue.

FastMCP (from the `mcp` PyPI package) gives you:

- **Decorator-based tool registration** — one decorator, one tool
- **Automatic schema generation** — Pydantic models from type hints
- **Multiple transport support** — stdio and SSE in the same server
- **Lifecycle hooks** — startup/shutdown, tool validation

---

## Setup

```bash
pip install mcp httpx
```

That's it. `mcp` includes the FastMCP framework, the client SDK, and CLI tools.

---

## Step 1: Hello World Server

Create `weather_server.py`:

```python
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("Weather Server")

@mcp.tool()
def get_weather(city: str) -> str:
    """Get the current weather for a city."""
    return f"Current weather in {city}: 15 C, partly cloudy"

@mcp.tool()
def get_forecast(city: str, days: int = 3) -> list[str]:
    """Get a weather forecast for a city."""
    forecasts = []
    for d in range(days):
        forecasts.append(f"Day {d + 1}: 12-18 C, light rain possible")
    return forecasts

if __name__ == "__main__":
    mcp.run(transport="stdio")
```

Run it:

```bash
python weather_server.py
```

At this point, the server is running on stdio, waiting for JSON-RPC messages. It won't print anything until a client connects — this is expected for stdio transport.

---

## Step 2: Testing with the MCP CLI

The `mcp` package includes a CLI client for interactive testing:

```bash
mcp run weather_server.py
```

Or use the dev inspector:

```bash
npx @anthropic-ai/mcp-inspector weather_server.py
```

This opens a web UI where you can see the tools list, inspect schemas, and call tools interactively.

---

## Step 3: Writing a Test Client

Let's write a Python client that connects to our server:

```python
import asyncio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

async def main():
    server_params = StdioServerParameters(
        command="python",
        args=["weather_server.py"]
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            # List tools
            tools = await session.list_tools()
            print("Available tools:")
            for tool in tools.tools:
                print(f"  - {tool.name}: {tool.description}")
                print(f"    Input schema: {tool.inputSchema}")

            # Call a tool
            result = await session.call_tool(
                "get_weather",
                arguments={"city": "London"}
            )
            print(f"\nResult: {result.content[0].text}")

asyncio.run(main())
```

Run it:

```bash
python test_client.py
```

Output:

```
Available tools:
  - get_weather: Get the current weather for a city.
    Input schema: {'city': {'type': 'string', 'description': '...'}}
  - get_forecast: Get a weather forecast for a city.
    Input schema: {'city': {'type': 'string', ...}, 'days': {'type': 'integer', ...}}

Result: Current weather in London: 15 C, partly cloudy
```

You've now traced through the full lifecycle: client connects via stdio, initializes, discovers tools, and calls one. This is the same flow a LangGraph agent or Claude Desktop would use.

---

## Step 4: Adding Input Validation with Pydantic

FastMCP automatically generates JSON Schema from type hints, but for production you'll want explicit Pydantic models:

```python
from pydantic import BaseModel

class WeatherQuery(BaseModel):
    city: str
    units: str = "celsius"
    include_uv: bool = False

@mcp.tool()
def get_weather_detailed(query: WeatherQuery) -> dict:
    """Get detailed weather with validation."""
    base = {
        "city": query.city,
        "temperature": 15 if query.units == "celsius" else 59,
        "conditions": "partly cloudy"
    }
    if query.include_uv:
        base["uv_index"] = 3
    return base
```

FastMCP introspects the Pydantic model and generates a nested JSON Schema. The client receives this schema during `tools/list` and can validate arguments client-side before sending.

---

## Step 5: SSE Transport for Remote Access

Change one line to expose your server over HTTP:

```python
if __name__ == "__main__":
    mcp.run(transport="sse")
```

Or use environment-driven configuration:

```python
import os

transport = os.environ.get("MCP_TRANSPORT", "stdio")
mcp.run(transport=transport)
```

For SSE, you need an HTTP framework. FastMCP uses Starlette under the hood:

```bash
pip install mcp[httpx]
```

```python
mcp.run(transport="sse", host="0.0.0.0", port=8000)
```

Now your server is reachable at `http://localhost:8000/sse`. The client connects via `SSEClientParameters` instead of `StdioServerParameters`:

```python
from mcp.client.sse import sse_client

async def main():
    async with sse_client("http://localhost:8000/sse") as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            # ... same API after initialization
```

---

## Step 6: Adding Context and Lifecycle

MCP servers can access request context and run lifecycle hooks:

```python
from mcp.server.fastmcp import Context

@mcp.tool()
def slow_tool(query: str, ctx: Context) -> str:
    """A tool that reports progress."""
    ctx.info(f"Processing query: {query}")
    ctx.report_progress(0, 100)
    # ... do work
    ctx.report_progress(100, 100)
    return f"Result for: {query}"

@mcp.startup()
def startup():
    print("Server starting up — initialize DB connections here")

@mcp.shutdown()
def shutdown():
    print("Server shutting down — close connections here")
```

The `Context` object gives access to:
- `ctx.info(msg)` / `ctx.warning(msg)` / `ctx.error(msg)` — logging
- `ctx.report_progress(current, total)` — progress notifications
- `ctx.request_id` — current request identifier (for tracing)

---

## Production Checklist

Before deploying an MCP server to production:

1. **Error handling** — wrap tool implementations in try/except and return `isError: true` for expected failures
2. **Timeouts** — set a timeout on tool execution to prevent hanging
3. **Logging** — use `ctx.info()` for audit trails
4. **Auth** — for SSE transport, add middleware (OAuth2 client credentials, API key validation)
5. **Startup checks** — verify downstream dependencies are reachable in `@mcp.startup()`

---

## Common Mistakes

1. **Running stdio servers in Docker** — stdio is a child process protocol. It doesn't work well across container boundaries. Use SSE for Docker.

2. **Blocking the event loop** — FastMCP runs on asyncio. If your tool does CPU-bound work or synchronous I/O, wrap it with `asyncio.to_thread()` or use `run_in_executor`.

3. **Missing docstrings** — FastMCP uses the function docstring as the tool description. Without it, the LLM gets an opaque schema and doesn't know when to call the tool.

---

## Interview Takeaway

"FastMCP lets me define a tool server in ~10 lines of Python. I can expose it over stdio for local development and SSE for production deployment. The same server works with any MCP-compatible host — Claude Desktop, LangGraph, OpenAI SDK — without changing a line of code. That's why MCP is valuable: it decouples tool implementation from agent framework."

**Next up:** *MCP Primitives: Tools, Resources, and Prompts* — understanding the three capability types and when to use each.

# Connecting MCP Servers to OpenAI Agents SDK

The OpenAI Agents SDK has a different tool model than LangGraph. Instead of a `ToolNode` that wraps callable functions, the SDK uses `function_tool` decorators and hosted tools. MCP integration requires adapting the JSON-RPC protocol into the SDK's tool-calling interface.

This post shows three approaches, from simplest to most production-ready.

---

## SDK Tool Model Primer

The OpenAI Agents SDK defines tools in two ways:

```python
from agents import Agent, function_tool

# Option 1: function_tool decorator
@function_tool
def get_weather(city: str) -> str:
    """Get the weather for a city."""
    return f"Weather in {city}: 15 C"

# Option 2: Hosted tool (runs on OpenAI infra)
from agents import HostedTool
search_tool = HostedTool(
    name="web_search",
    description="Search the web"
)

agent = Agent(
    name="weather_agent",
    instructions="You are a weather assistant.",
    tools=[get_weather, search_tool]
)
```

For MCP integration, we need to make MCP tools look like `function_tool` to the SDK.

---

## Approach 1: Direct Wrapper with function_tool

Create Python functions that internally call an MCP server:

```python
import json
import asyncio
from agents import Agent, function_tool, Runner
from mcp import ClientSession
from mcp.client.stdio import stdio_client, StdioServerParameters

# Global session (simplified — see Approach 2 for production)
session: ClientSession = None

async def get_session():
    global session
    if session is None:
        params = StdioServerParameters(command="python", args=["weather_server.py"])
        read, write = await stdio_client(params).__aenter__()
        session = await ClientSession(read, write).__aenter__()
        await session.initialize()
    return session

@function_tool
async def get_weather(city: str) -> str:
    """Get current weather for a city. Args: city (str): The city name."""
    s = await get_session()
    result = await s.call_tool("get_weather", arguments={"city": city})
    texts = [item.text for item in result.content if hasattr(item, 'text')]
    return "\n".join(texts)

@function_tool
async def get_forecast(city: str, days: int = 3) -> str:
    """Get weather forecast for a city.
    Args:
        city (str): The city name.
        days (int): Number of days (default 3).
    """
    s = await get_session()
    result = await s.call_tool("get_forecast", arguments={"city": city, "days": days})
    texts = [item.text for item in result.content if hasattr(item, 'text')]
    return "\n".join(texts)

agent = Agent(
    name="weather_agent",
    instructions="You are a helpful weather assistant.",
    tools=[get_weather, get_forecast]
)

async def main():
    result = await Runner.run(agent, "What's the weather in London and Tokyo?")
    print(result.final_output)

asyncio.run(main())
```

### Problem

This approach hardcodes each tool. Every MCP tool change requires redeploying the agent code. For a dynamic MCP server where tools may change at runtime, we need discovery.

---

## Approach 2: Dynamic Tool Generation

Generate `function_tool` wrappers dynamically from MCP server discovery:

```python
from agents import Agent, function_tool, FunctionTool, RunContextWrapper, Runner
from typing import Any, Optional

class MCPClientManager:
    """Manages MCP session and generates SDK-compatible tools."""

    def __init__(self):
        self.session: Optional[ClientSession] = None

    async def connect(self, command: str, args: list[str]):
        params = StdioServerParameters(command=command, args=args)
        read, write = await stdio_client(params).__aenter__()
        self.session = await ClientSession(read, write).__aenter__()
        await self.session.initialize()

    async def create_tools(self) -> list[FunctionTool]:
        tools_result = await self.session.list_tools()
        sdk_tools = []

        for mcp_tool in tools_result.tools:
            tool = self._wrap_mcp_tool(mcp_tool)
            sdk_tools.append(tool)

        return sdk_tools

    def _wrap_mcp_tool(self, mcp_tool) -> FunctionTool:
        tool_name = mcp_tool.name
        tool_description = mcp_tool.description or ""
        session_ref = self  # capture for closure

        @function_tool(
            name_override=tool_name,
            description_override=tool_description
        )
        async def wrapped_tool(ctx: RunContextWrapper, **kwargs: Any) -> str:
            result = await session_ref.session.call_tool(
                tool_name,
                arguments=kwargs
            )
            texts = []
            for item in result.content:
                if hasattr(item, 'text'):
                    texts.append(item.text)
            return "\n".join(texts)

        return wrapped_tool
```

Usage:

```python
async def main():
    manager = MCPClientManager()
    await manager.connect("python", ["weather_server.py"])
    tools = await manager.create_tools()

    agent = Agent(
        name="weather_agent",
        instructions="You are a weather assistant.",
        tools=tools
    )

    result = await Runner.run(agent, "Compare weather in London, Paris, and Tokyo")
    print(result.final_output)
```

This is better — the agent adapts to whatever tools the MCP server exposes. Add a new tool to the server, restart the server, and the agent picks it up on the next connection.

---

## Approach 3: Production-Grade with Error Handling and SSE

For FTSE 100 environments, wrap everything with production concerns:

```python
import logging
import asyncio
from typing import Any
from datetime import datetime, timezone
from agents import Agent, function_tool, FunctionTool, RunContextWrapper, Runner, set_default_openai_key
from mcp import ClientSession
from mcp.client.sse import sse_client

logger = logging.getLogger(__name__)

class ProductionMCPAdapter:
    """Production-ready MCP adapter for OpenAI Agents SDK."""

    def __init__(self, server_url: str, api_key: str = None):
        self.server_url = server_url
        self.api_key = api_key
        self.session: ClientSession = None
        self._read = None
        self._write = None
        self._tool_cache = None

    async def connect(self):
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        self._read, self._write = await sse_client(
            self.server_url,
            headers=headers
        ).__aenter__()

        self.session = await ClientSession(self._read, self._write).__aenter__()
        await self.session.initialize()
        logger.info(f"Connected to MCP server at {self.server_url}")

    async def disconnect(self):
        if self.session:
            await self.session.__aexit__(None, None, None)
        logger.info("Disconnected from MCP server")

    async def create_tools(self) -> list[FunctionTool]:
        start = datetime.now(timezone.utc)
        tools_result = await self.session.list_tools()
        logger.info(f"Discovered {len(tools_result.tools)} tools in {(datetime.now(timezone.utc) - start).total_seconds():.2f}s")

        sdk_tools = []
        for mcp_tool in tools_result.tools:
            sdk_tools.append(self._build_sdk_tool(mcp_tool))

        self._tool_cache = sdk_tools
        return sdk_tools

    def _build_sdk_tool(self, mcp_tool) -> FunctionTool:
        tool_name = mcp_tool.name
        tool_description = mcp_tool.description or ""
        session = self.session

        @function_tool(
            name_override=tool_name,
            description_override=tool_description,
        )
        async def wrapped(ctx: RunContextWrapper, **kwargs: Any) -> str:
            try:
                result = await asyncio.wait_for(
                    session.call_tool(tool_name, arguments=kwargs),
                    timeout=30.0
                )
                if result.isError:
                    error_text = "; ".join(
                        item.text for item in result.content
                        if hasattr(item, 'text')
                    )
                    logger.warning(f"Tool {tool_name} returned error: {error_text}")
                    return f"ERROR: {error_text}"

                texts = [item.text for item in result.content if hasattr(item, 'text')]
                return "\n".join(texts)

            except asyncio.TimeoutError:
                logger.error(f"Tool {tool_name} timed out")
                return f"ERROR: Tool {tool_name} timed out after 30s"
            except Exception as e:
                logger.error(f"Tool {tool_name} failed: {e}")
                return f"ERROR: {str(e)}"

        return wrapped
```

Usage with SSE:

```python
async def main():
    adapter = ProductionMCPAdapter(
        server_url="http://mcp-server.internal:8000/sse",
        api_key=os.environ["MCP_API_KEY"]
    )

    try:
        await adapter.connect()
        tools = await adapter.create_tools()

        agent = Agent(
            name="enterprise_agent",
            instructions="You are an enterprise assistant connected to internal systems.",
            tools=tools
        )

        result = await Runner.run(
            agent,
            "Look up customer ABC-123 and check their billing status"
        )
        print(result.final_output)
    finally:
        await adapter.disconnect()
```

---

## Key Differences from LangGraph Integration

| Aspect | LangGraph | OpenAI Agents SDK |
|--------|-----------|-------------------|
| Tool interface | `BaseTool` class | `function_tool` decorator / `FunctionTool` |
| Async support | Both sync and async | Async preferred (SDK runs on asyncio) |
| Tool discovery | Explicit wrapper list | Dynamic via `function_tool` generation |
| Error handling | In wrapper `_arun` | In wrapped function body |
| State management | LangGraph `StateGraph` | SDK `Runner.run` (no persistent state) |

---

## Common Pitfalls

1. **Missing docstring format** — The SDK parses function signatures and docstrings to generate JSON Schema for the LLM. If your wrapper function doesn't have proper type hints and descriptions, the LLM won't know what arguments to pass. Include argument descriptions in the docstring.

2. **Sync vs async** — `function_tool` supports both sync and async, but the SDK's `Runner.run` is async. Always use `async def` for MCP wrappers since `call_tool` is async.

3. **Session reconnection** — If the MCP server goes down, the SDK agent has no built-in reconnection. Wrap tool calls with retry logic at the adapter level.

4. **Tool name limits** — OpenAI's model has tool name length limits. MCP tool names longer than ~64 characters may be truncated. Keep tool names concise.

---

## Interview Takeaway

"I build an MCP adapter that sits between the OpenAI Agents SDK and my MCP servers. The adapter connects to the MCP server, discovers available tools dynamically, and generates SDK-compatible `function_tool` wrappers. This means my agent framework code never imports a specific tool — it just points to an MCP server URL. Adding a new capability means deploying a new MCP server, not changing agent code."

**Next up:** *MCP as a Universal Service Layer for Agents* — why this pattern scales across the enterprise.

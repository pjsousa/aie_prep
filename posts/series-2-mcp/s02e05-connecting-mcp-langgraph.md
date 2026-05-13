# Connecting MCP Servers to LangGraph Agents

LangGraph is a state machine framework for building agents. MCP is a protocol for exposing tools. Together, they form a powerful combination: LangGraph provides the orchestration and state management, MCP provides the tool interface layer.

The challenge is that LangGraph talks to tools through its own `ToolNode` abstraction, while MCP servers speak JSON-RPC. Bridging them requires an adapter pattern.

---

## The Integration Challenge

LangGraph's tool model is simple: you define Python functions decorated with `@tool`, register them with a `ToolNode`, and the LLM calls them through the agent executor.

MCP tools live in a separate process (or remote server) and communicate over a transport. They are discovered at runtime, not imported at compile time.

The bridge: wrap an MCP client session inside a LangGraph-compatible tool.

---

## Approach 1: MCPToolWrapper (Simplest)

Create a Python class that implements LangGraph's `BaseTool` interface by wrapping an MCP tool:

```python
import json
from typing import Any
from langchain_core.tools import BaseTool
from mcp import ClientSession

class MCPToolWrapper(BaseTool):
    """A LangGraph-compatible tool that delegates to an MCP server."""

    def __init__(self, session: ClientSession, tool_name: str, tool_schema: dict):
        super().__init__()
        self.session = session
        self.tool_name = tool_name
        self.tool_schema = tool_schema

    @property
    def name(self) -> str:
        return self.tool_name

    @property
    def description(self) -> str:
        return self.tool_schema.get("description", "")

    def _run(self, **kwargs: Any) -> Any:
        """Sync execution - wraps async call."""
        import asyncio
        return asyncio.run(self._arun(**kwargs))

    async def _arun(self, **kwargs: Any) -> Any:
        result = await self.session.call_tool(
            self.tool_name,
            arguments=kwargs
        )
        # Extract text content from MCP response
        texts = [item.text for item in result.content if hasattr(item, 'text')]
        return "\n".join(texts)
```

---

## Approach 2: Dynamic Tool Discovery

Rather than hardcoding tool wrappers, discover tools dynamically from the MCP server:

```python
from typing import Sequence
from langchain_core.tools import BaseTool

class MCPToolProvider:
    """Discovers and wraps all tools from an MCP server."""

    def __init__(self, session: ClientSession):
        self.session = session

    async def get_tools(self) -> Sequence[BaseTool]:
        tools_result = await self.session.list_tools()
        tools = []
        for tool in tools_result.tools:
            wrapper = MCPToolWrapper(
                session=self.session,
                tool_name=tool.name,
                tool_schema={
                    "description": tool.description,
                    "input_schema": tool.inputSchema
                }
            )
            tools.append(wrapper)
        return tools
```

---

## Approach 3: Production-Grade Integration

For FTSE 100 production systems, you need more than a simple wrapper. Here's a robust integration:

```python
import asyncio
import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator, Any

from langgraph.graph import StateGraph, MessagesState
from langgraph.prebuilt import ToolNode
from langchain_core.tools import BaseTool
from langchain_core.messages import HumanMessage
from mcp import ClientSession
from mcp.client.stdio import stdio_client, StdioServerParameters

logger = logging.getLogger(__name__)

class ResilientMCPToolWrapper(BaseTool):
    """MCP tool wrapper with error handling and timeout."""

    session: ClientSession
    tool_name: str
    timeout: float = 30.0

    async def _arun(self, **kwargs: Any) -> str:
        try:
            result = await asyncio.wait_for(
                self.session.call_tool(self.tool_name, arguments=kwargs),
                timeout=self.timeout
            )
            if result.isError:
                error_text = "\n".join(
                    item.text for item in result.content
                    if hasattr(item, 'text')
                )
                return f"TOOL ERROR: {error_text}"
            texts = [item.text for item in result.content if hasattr(item, 'text')]
            return "\n".join(texts)
        except asyncio.TimeoutError:
            logger.error(f"Tool {self.tool_name} timed out after {self.timeout}s")
            return f"TOOL ERROR: {self.tool_name} timed out"
        except Exception as e:
            logger.error(f"Tool {self.tool_name} failed: {e}")
            return f"TOOL ERROR: {str(e)}"
```

---

## Full Integration Example

Here's a complete LangGraph agent that talks to an MCP weather server:

```python
import asyncio
from langgraph.graph import StateGraph, MessagesState, START, END
from langgraph.prebuilt import ToolNode, tools_condition
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage
from mcp import ClientSession
from mcp.client.stdio import stdio_client, StdioServerParameters

async def build_mcp_agent():
    # 1. Connect to MCP server
    server_params = StdioServerParameters(
        command="python",
        args=["weather_server.py"]
    )
    read, write = await stdio_client(server_params).__aenter__()
    session = await ClientSession(read, write).__aenter__()
    await session.initialize()

    # 2. Discover tools and wrap them
    tools_result = await session.list_tools()
    mcp_tools = []
    for tool in tools_result.tools:
        mcp_tools.append(ResilientMCPToolWrapper(
            session=session,
            tool_name=tool.name,
            timeout=10.0
        ))

    # 3. Build LangGraph
    llm = ChatOpenAI(model="gpt-4o")

    tool_node = ToolNode(mcp_tools)
    llm_with_tools = llm.bind_tools(mcp_tools)

    def call_model(state: MessagesState):
        messages = state["messages"]
        response = llm_with_tools.invoke(messages)
        return {"messages": [response]}

    graph = StateGraph(MessagesState)
    graph.add_node("agent", call_model)
    graph.add_node("tools", tool_node)
    graph.add_conditional_edges(
        "agent",
        tools_condition,
    )
    graph.add_edge("tools", "agent")
    graph.add_edge(START, "agent")

    app = graph.compile()

    # 4. Run
    result = await app.ainvoke({
        "messages": [
            SystemMessage(content="You are a weather assistant."),
            HumanMessage(content="What's the weather in London and Paris?")
        ]
    })
    return result["messages"][-1].content

result = asyncio.run(build_mcp_agent())
print(result)
```

---

## Architecture: MCP + LangGraph

```
Agent Loop (LangGraph)
+-------------------+       +-------------------+
|                   |       |                   |
|  LLM (gpt-4o)     |       |   ToolNode        |
|  +-----------+    |       |   +-----------+    |
|  | bind_tools|----+------>|   | MCPWrapper |   |
|  +-----------+    |       |   +-----------+    |
|                   |       |       |            |
+-------------------+       +-------+------------+
                                    |
                            stdin/stdout or HTTP
                                    |
                            +-------v------------+
                            |                    |
                            |  MCP Server        |
                            |  (weather_server)  |
                            +--------------------+
```

The key design point: the MCP wrapper lives inside LangGraph's `ToolNode`. LangGraph manages the agent loop — reasoning, tool selection, state — and delegates actual execution to MCP servers.

---

## Handling Multiple MCP Servers

A production LangGraph agent might need tools from multiple MCP servers (CRM, billing, inventory). Connect to each server, merge the tool lists:

```python
async def connect_servers(server_configs: list[dict]) -> list[BaseTool]:
    all_tools = []
    sessions = []

    for config in server_configs:
        params = StdioServerParameters(
            command=config["command"],
            args=config["args"]
        )
        read, write = await stdio_client(params).__aenter__()
        session = await ClientSession(read, write).__aenter__()
        await session.initialize()
        sessions.append(session)

        tools_result = await session.list_tools()
        for tool in tools_result.tools:
            all_tools.append(ResilientMCPToolWrapper(
                session=session,
                tool_name=tool.name
            ))

    return all_tools

# Usage
all_tools = await connect_servers([
    {"command": "python", "args": ["crm_mcp_server.py"]},
    {"command": "python", "args": ["billing_mcp_server.py"]},
])
```

---

## Common Pitfalls

1. **Session lifetime** — the MCP session must outlive the LangGraph run. If the session closes mid-graph, tool calls fail. Manage sessions at the application level, not the tool level.

2. **Tool name collisions** — two MCP servers might both expose a tool named `search`. Prefix tool names with the server name: `crm_search`, `docs_search`.

3. **State across calls** — MCP servers are stateless by design. Each `tools/call` is independent. If your LangGraph agent needs conversational memory, manage it in LangGraph's state, not the MCP server.

4. **Serialization** — MCP tool results must be JSON-serializable. If a tool returns a complex Python object, convert it to a dict before returning.

---

## Interview Takeaway

"LangGraph handles the agent loop and state; MCP handles the tool interface. I build an adapter layer — a wrapper that implements LangGraph's BaseTool by delegating to an MCP client session. This lets my LangGraph agent transparently use any tool exposed via MCP. For production, I add timeouts, error wrapping, and logging in the wrapper layer so the agent loop stays clean."

**Next up:** *Connecting MCP Servers to OpenAI Agents SDK* — the same MCP server, a different agent framework.

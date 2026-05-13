# Tool Integration in CrewAI

**Series:** CrewAI — Multi-Agent Orchestration  
**Reading time:** ~5 min  
**Target:** Lead AI Engineer — FTSE 100 Hyper-automation

---

Agents without tools are just chatbots with elaborate personas. Tools are what give CrewAI agents the ability to act — search the web, query databases, send emails, call APIs.

CrewAI's tool integration model is straightforward: attach tools to agents, and the framework handles discovery and invocation during task execution.

## The Tool Primitive

CrewAI tools are callable objects with a name, description, and implementation. The framework uses the name and description to tell the LLM when to use the tool, and passes the parsed arguments to the implementation.

```python
from crewai.tools import tool

@tool("WebSearch")
def web_search(query: str) -> str:
    """Search the web for information. Use this when you need current data."""
    import requests
    response = requests.get(f"https://api.search.com?q={query}")
    return response.json()["results"]

@tool("CompanyDB")
def lookup_company(domain: str) -> dict:
    """Look up company information by domain name."""
    import requests
    response = requests.get(f"https://api.companydb.com/{domain}")
    return response.json()
```

Each tool needs:
- A **name** (used by the LLM to identify the tool)
- A **description** (used by the LLM to decide when to call it)
- A **function signature with type hints** (used by the LLM to construct arguments)

## Attaching Tools to Agents

```python
from crewai import Agent

researcher = Agent(
    role="Lead Researcher",
    goal="Find detailed information about target companies",
    backstory="You are an expert research analyst...",
    tools=[web_search, lookup_company, document_parser],
)

writer = Agent(
    role="Outreach Writer",
    goal="Write personalized outreach emails",
    backstory="You are a senior copywriter...",
    tools=[grammar_checker, email_template_tool],
)
```

Each agent gets its own tool set. The framework constructs a tool description block in the agent's system prompt:

```
You have access to the following tools:

Tool: WebSearch
Description: Search the web for information.
Arguments: query (str)

Tool: CompanyDB
Description: Look up company information by domain name.
Arguments: domain (str)
```

When the LLM decides to use a tool, it returns a JSON tool call:

```json
{
  "tool": "WebSearch",
  "arguments": {
    "query": "Acme Corp funding round 2024"
  }
}
```

CrewAI dispatches the call, passes the result back, and the agent continues.

## Built-in Tools

CrewAI ships with several pre-built tools via the `crewai-tools` package:

| Tool | Purpose |
|------|---------|
| `SerperDevTool` | Google search via Serper API |
| `ScrapeWebsiteTool` | Web scraping |
| `PDFSearchTool` | Semantic search over PDFs |
| `FileReadTool` | Read local files |
| `DirectoryReadTool` | List directory contents |
| `DOCXSearchTool` | Semantic search over Word docs |
| `TXTSearchTool` | Semantic search over text files |
| `JSONSearchTool` | Semantic search over JSON files |
| `CSVSearchTool` | Semantic search over CSV files |
| `MySQLSearchTool` | Query MySQL databases |
| `PGSearchTool` | Query PostgreSQL databases |

```python
from crewai_tools import SerperDevTool, ScrapeWebsiteTool

search_tool = SerperDevTool()
scraper_tool = ScrapeWebsiteTool()

research_agent = Agent(
    role="Researcher",
    goal="Research companies",
    backstory="...",
    tools=[search_tool, scraper_tool],
)
```

## Custom Tool Patterns

### Pydantic-based tools (for complex argument schemas)

```python
from pydantic import BaseModel, Field
from crewai.tools import tool

class LeadResearchInput(BaseModel):
    company_name: str = Field(description="The name of the company to research")
    include_funding: bool = Field(default=True, description="Whether to include funding info")
    max_news_items: int = Field(default=5, description="Max recent news to retrieve")

@tool("ResearchCompany", args_schema=LeadResearchInput)
def research_company(company_name: str, include_funding: bool, max_news_items: int) -> str:
    """Research a company and return a structured brief."""
    return brief
```

### LangChain-compatible tools

CrewAI agents use LangChain's LLM under the hood, so any LangChain tool works:

```python
from langchain_community.tools import DuckDuckGoSearchRun

search = DuckDuckGoSearchRun()
agent = Agent(
    role="Researcher",
    goal="Search the web",
    backstory="...",
    tools=[search],
)
```

## Tool Execution Flow

```
Task description --> Agent LLM --> Tool call decision
                                      |
                                      v
                              Tool dispatched with
                              parsed arguments
                                      |
                                      v
                              Result returned to agent
                                      |
                                      v
                              Agent continues reasoning
                              with tool output in context
```

Key behaviors:
- The tool output is appended to the conversation as a "tool" role message
- The agent can call multiple tools sequentially within one task
- Tool failures return error messages; the agent can decide to retry or move on
- `max_retry_limit` on the agent controls retry count per tool

## Tool Integration vs LangGraph Tool Node

| Aspect | CrewAI | LangGraph |
|--------|--------|-----------|
| Attachment | Per-agent `tools=[]` list | Central `ToolNode` in graph |
| Discovery | LLM decides from tool descriptions | LLM decides from tool descriptions |
| Error handling | Agent-level retry | Node-level fallback edges |
| State visibility | Agent's conversation context only | Full graph state access |
| Multiple toolsets | Different agents = different tools | Single registry or multiple tool nodes |
| Adding a tool | Drop into agent's tool list | Add node + edge to graph |

The practical difference: CrewAI's tool model is simpler but gives you less control. You cannot say "use this tool only in this specific condition" — the LLM decides. LangGraph lets you wire tool nodes into specific graph paths for conditional execution.

## Production Considerations

### Rate limiting

```python
from crewai.tools import tool
import asyncio

@tool("RateLimitedSearch")
async def rate_limited_search(query: str) -> str:
    """Search with rate limiting."""
    await asyncio.sleep(1)
    return results
```

### Tool authentication

```python
import os
from crewai.tools import tool

@tool("InternalAPI")
def call_internal_api(endpoint: str) -> dict:
    """Call an internal company API."""
    api_key = os.environ["INTERNAL_API_KEY"]
    response = requests.get(
        f"https://internal.company.com/{endpoint}",
        headers={"Authorization": f"Bearer {api_key}"},
    )
    return response.json()
```

### Tool observability

```python
import logging
from functools import wraps

def logged_tool(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        logging.info(f"Tool called: {func.__name__}, args={kwargs}")
        try:
            result = func(*args, **kwargs)
            return result
        except Exception as e:
            logging.error(f"Tool failed: {func.__name__}, error={e}")
            raise
    return wrapper

@tool("Search")
@logged_tool
def search(query: str) -> str:
    ...
```

## Common Pitfalls

### 1. Poor tool descriptions
```
@tool("DataTool")
def data_tool(query: str):
    """A tool for getting data."""  # Too vague
```
Be specific about when and why to use it.

### 2. Missing type hints
CrewAI uses function type hints to generate the LLM's tool schema. Without type hints, arguments default to strings.

### 3. Too many tools on one agent
Agents with 10+ tools tend to make poor selection decisions. Limit to 5-7 per agent.

### 4. Synchronous tools in async context
CrewAI's async kickoff expects async-compatible tools. Synchronous API calls block the event loop.

## The Lead AI Engineer Takeaway

CrewAI's tool model is intentionally simple: `@tool` decorator, attach to agent, done. This simplicity is a strength for rapid development but a limitation for complex routing logic.

In an interview, compare it to LangGraph's ToolNode: "CrewAI binds tools to agents, not to the workflow graph. This means tool availability is per-agent, not per-task — the LLM decides when to use tools. For most workflows this is sufficient. When you need conditional tool execution, LangGraph gives you more control with explicit tool nodes and conditional edges."

---

**Next in series:** *CrewAI vs LangGraph: Tradeoffs and Decision Criteria*

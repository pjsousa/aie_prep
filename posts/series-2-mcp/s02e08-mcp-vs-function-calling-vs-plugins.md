# MCP vs Function Calling vs Plugin Architectures: A Decision Framework

As a Lead AI Engineer, you'll need to choose how your agents talk to the outside world. Three primary patterns exist: **native function calling** (framework-level tool definitions), **MCP** (protocol-level tool definitions), and **plugin architectures** (platform-specific extensions).

Each has tradeoffs. This post gives you a decision framework — because the right answer depends on your scale, your framework diversity, and your operational maturity.

---

## The Three Patterns

### 1. Native Function Calling

The agent framework provides a native way to define tools as functions in your codebase.

```python
# LangGraph
@tool
def search_crm(query: str) -> list[dict]:
    return crm_api.search(query)

# OpenAI SDK
@function_tool
def search_crm(query: str) -> str:
    return json.dumps(crm_api.search(query))
```

**Characteristics:**
- Tools are code — importable, testable, version-controlled
- Tightly coupled to the framework
- Framework manages schema extraction and invocation
- No network boundary — tools run in-process

### 2. MCP (Model Context Protocol)

Tools live in an external server, discovered and invoked over a standard protocol.

```python
# MCP server
@mcp.tool()
def search_crm(query: str) -> list[dict]:
    return crm_api.search(query)

# Client — any framework, same server
tools = await mcp_adapter.get_tools()
```

**Characteristics:**
- Tools are services — independently deployable, scalable
- Framework-agnostic — same server works with LangGraph, OpenAI SDK, CrewAI
- Network boundary — tools run in a separate process or host
- Dynamic discovery — tools are discovered at runtime, not import time

### 3. Plugin Architecture

Tools are packaged as platform-specific plugins that the agent host loads at runtime.

```python
# Example: LangChain plugin
class CRMPlugin(BasePlugin):
    def load(self):
        self.register_tool("search_crm", self.search_crm)

    def search_crm(self, query: str) -> list[dict]:
        return crm_api.search(query)
```

**Characteristics:**
- Platform-specific — plugins for Claude Desktop, ChatGPT plugins, VS Code extensions
- Usually packaged as installable artifacts (ZIP, wheel, npm package)
- Platform handles discovery, lifecycle, and isolation
- Heavyweight — requires a plugin runtime and packaging pipeline

---

## Decision Matrix

| Dimension | Function Calling | MCP | Plugin Architecture |
|-----------|-----------------|-----|--------------------|
| **Coupling** | Tight — tool = code | Loose — tool = service | Medium — tool = package |
| **Framework dependency** | Changes with framework | Framework-agnostic | Platform-specific |
| **Deployment** | Redeploy agent code | Deploy server independently | Install plugin package |
| **Dynamic discovery** | No — compile-time | Yes — runtime | Partial — load-time |
| **Scaling** | Per-process | Independent scaling | Per-platform |
| **Testing** | Unit-testable | Integration-testable | Platform-dependent |
| **Security isolation** | Process-level | Network-level | Pluginsandbox-dependent |
| **Operational cost** | Lowest | Medium (run servers) | Medium (package pipeline) |
| **Learning curve** | Lowest | Medium | Highest |
| **Best for** | Monolithic agents, single framework | Multi-framework orgs, shared tools | Platform ecosystems, third-party tools |

---

## When to Use Each

### Use Function Calling When

1. **You have one framework** and no plans to change. Your LangGraph agent calls tools defined in the same repo. Simple, fast, no infra.

2. **Latency is critical** — tools run in-process, no network hop. Sub-millisecond tool invocation.

3. **The tools are simple** — wrapping a single API call, doing a calculation, querying a local database.

4. **You need testability** — function tools are trivially unit-testable with mocks. No server to spin up.

**Danger zone**: When you have more than one framework team. Each team duplicates the same tool logic.

### Use MCP When

1. **Multiple agent frameworks** need the same tools. Your LangGraph team and OpenAI SDK team both need CRM access. One MCP server, both framework adapters.

2. **Tools wrap shared infrastructure** — databases, LLM endpoints, internal APIs. You want connection pooling, caching, and rate limiting in one place.

3. **Tools change independently** from agents. The CRM team can update the MCP server without redeploying any agent.

4. **You need centralised auth and audit** — every tool call is logged with a service account identity.

5. **You're building an internal tool marketplace** — teams publish MCP servers for others to consume.

**Danger zone**: Over-engineering. If you have 2 agents and 1 API, function calling is simpler.

### Use Plugin Architecture When

1. **You're building a platform** — Claude Desktop, VS Code, ChatGPT. External developers need to contribute tools without access to your codebase.

2. **You need strong isolation** — plugins run in sandboxes, don't crash the host, can be disabled at runtime.

3. **Versioning and distribution** — you need semantic versioning, update channels, and a registry of tools.

**Danger zone**: You're not a platform. Internal teams don't need the overhead of packaging and distributing plugins.

---

## Migration Path: Function Calling → MCP

Most FTSE 100 organisations start with function calling and migrate to MCP as they grow:

```
Phase 1: Function Calling
  One agent, one framework, tools in codebase
  → "Our support agent works, but the billing team wants to build their own agent..."

Phase 2: MCP for Shared Tools
  Extract shared tools into MCP servers
  → "Both agents use the same billing MCP server now."

Phase 3: MCP Service Layer
  MCP servers per domain boundary, all frameworks connected
  → "Any team can build an agent using any framework."
```

---

## Interview Question: "When would you NOT use MCP?"

Strong answers show you understand the tradeoffs:

- **One-person prototype** — function calling is faster. Don't build infrastructure prematurely.
- **Real-time audio agent** — sub-10ms tool latency matters. MCP's network hop adds overhead.
- **Air-gapped compliance** — no network traffic between components allowed. MCP's SSE transport violates this; stdio may be acceptable.
- **Tools are proprietary/secret** — the MCP server would need to contain the logic. Function calling keeps it in the agent binary.

---

## Cost-Benefit Calculation

```python
def should_use_mcp(agent_teams: int, internal_apis: int, tool_avg_complexity: int) -> str:
    """Simple heuristic for MCP adoption."""
    if agent_teams >= 2 and internal_apis >= 3 and tool_avg_complexity >= 5:
        return "Strong MCP candidate"
    elif agent_teams == 1 and internal_apis <= 2:
        return "Start with function calling"
    else:
        return "Evaluate — may be premature"
```

The real cost of MCP is operational: you now run services, not just functions. The real benefit is decoupling: agent teams and API teams can move independently.

---

## Interview Takeaway

"I choose based on the team structure. For a single-team, single-framework agent, function calling is correct — it's simple, fast, and testable. When you have multiple agent teams or multiple frameworks, MCP pays for itself by eliminating duplicated integration work. Plugin architectures are for platform builders. The key is knowing where your organisation sits on this spectrum and choosing the minimum viable architecture that supports your growth."

**Next up:** *Failure Modes of MCP: Rate Limiting, Auth, Error Handling* — production concerns for your MCP deployment.

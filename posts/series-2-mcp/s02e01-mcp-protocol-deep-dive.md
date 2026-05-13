# MCP Protocol Deep Dive: How Host-Client-Server Communication Works

If you've used an AI coding assistant like Claude Code or Zed AI, you've already been an MCP *consumer*. But as a Lead AI Engineer building production agent systems, you need to understand the protocol from the inside out — because MCP is how your agents will talk to the world.

The Model Context Protocol (MCP) is an open standard (designed by Anthropic) that defines how AI applications discover and invoke external capabilities. Think of it as **USB-C for agent-tool communication**: a single, standardized interface that lets any agent framework talk to any tool server.

This post breaks down the protocol wire format, the lifecycle of a request, and the host-client-server architecture — everything you need to debug, design, and extend MCP integrations.

---

## The Three Roles

MCP defines exactly three roles in every interaction:

| Role | Responsibility | Examples |
|------|---------------|----------|
| **Host** | The application that *initiates* the connection. The user-facing runtime. | Claude Desktop, Zed AI, VS Code extensions, a LangGraph agent runner |
| **Client** | A protocol-level session manager within the host. Maintains one connection to one server. | `MCPClient` in Python SDK, JavaScript Client |
| **Server** | Exposes capabilities (tools, resources, prompts) to clients over a transport. | A weather API server, a GitHub integration server, a database query server |

The host can manage multiple clients, each connected to a different server. This 1:N relationship is the core scalability mechanism.

```
+------------------------------------+
|              HOST                  |
|  (Agent Runtime / Application)     |
|                                    |
|  +----------+  +----------+        |
|  | Client A |  | Client B |        |
|  +----+-----+  +----+-----+        |
|       |              |             |
+-------+--------------+-------------+
        |              |
        |   Transport  |   Transport
        |   (stdio)    |   (SSE)
        |              |
  +-----v-----+  +-----v-----+
  | Server A  |  | Server B  |
  | (Weather) |  | (GitHub)  |
  +-----------+  +-----------+
```

---

## The Protocol Lifecycle

Every MCP connection goes through four phases:

### 1. Transport Establishment

The client opens a transport channel to the server. Two transport types are standard:

- **stdio**: Client spawns the server as a subprocess, communicates over stdin/stdout. Simple, secure (no network exposure), ideal for local agents.
- **SSE** (Server-Sent Events): Client connects to an HTTP endpoint. The server pushes events; the client sends requests over HTTP POST. Suitable for remote/containerized servers.

Once the transport is established, the client and server speak a JSON-RPC 2.0 message protocol over this channel.

### 2. Protocol Initialization

The client sends an `initialize` request:

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "initialize",
  "params": {
    "protocolVersion": "2025-03-26",
    "capabilities": {
      "tools": {},
      "resources": {},
      "prompts": {}
    },
    "clientInfo": {
      "name": "my-agent",
      "version": "1.0.0"
    }
  }
}
```

The server responds with its own capabilities:

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {
    "protocolVersion": "2025-03-26",
    "capabilities": {
      "tools": {
        "listChanged": true
      },
      "resources": {
        "subscribe": true
      }
    },
    "serverInfo": {
      "name": "weather-server",
      "version": "0.1.0"
    }
  }
}
```

The client then sends an `initialized` notification to confirm both sides agree.

Protocol version negotiation is explicit: if versions mismatch, the client or server may reject the connection. This prevents silent breakage when the protocol evolves.

### 3. Capability Discovery

After initialization, the client discovers what the server offers by calling:

- `tools/list` — returns available tools (callable operations)
- `resources/list` — returns available resources (data that can be read)
- `prompts/list` — returns available prompt templates

These can also send `notifications` when the list changes (`notifications/tools/list_changed`), allowing the client to stay in sync without polling.

### 4. Operation

The client invokes capabilities:

- `tools/call` — execute a tool with parameters
- `resources/read` — read a resource's content
- `prompts/get` — render a prompt template with arguments

For long-running operations, the server can send `progress` notifications to keep the client informed.

---

## JSON-RPC 2.0: The Wire Format

Every message between client and server is a valid JSON-RPC 2.0 message. There are three types:

### Request (expects a response)

```json
{
  "jsonrpc": "2.0",
  "id": "req-001",
  "method": "tools/call",
  "params": {
    "name": "get_weather",
    "arguments": {
      "city": "London"
    }
  }
}
```

### Response (matches a request's `id`)

```json
{
  "jsonrpc": "2.0",
  "id": "req-001",
  "result": {
    "content": [
      {
        "type": "text",
        "text": "Current weather in London: 15 C, partly cloudy"
      }
    ],
    "isError": false
  }
}
```

### Notification (no response expected)

```json
{
  "jsonrpc": "2.0",
  "method": "notifications/tools/list_changed"
}
```

Notifications have no `id` — they are fire-and-forget.

---

## Error Handling on the Wire

Errors follow JSON-RPC 2.0 conventions:

```json
{
  "jsonrpc": "2.0",
  "id": "req-001",
  "error": {
    "code": -32603,
    "message": "Internal error",
    "data": {
      "details": "Connection to weather API timed out"
    }
  }
}
```

Standard JSON-RPC error codes:
| Code | Meaning |
|------|---------|
| `-32700` | Parse error |
| `-32600` | Invalid request |
| `-32601` | Method not found |
| `-32602` | Invalid params |
| `-32603` | Internal error |
| `-32000` to `-32099` | Server-specific errors |

MCP servers can also return tool-level errors via `isError: true` in the result (this is not a JSON-RPC error, but a tool-level failure).

---

## Capability Negotiation in Practice

The `capabilities` block in initialization is how both sides agree on what features are available. This enables incremental protocol evolution:

```json
{
  "capabilities": {
    "tools": {
      "listChanged": true
    },
    "resources": {
      "subscribe": true
    },
    "prompts": {
      "listChanged": true
    },
    "logging": {},
    "experimental": {
      "streaming": true
    }
  }
}
```

If the server doesn't support certain capabilities, it simply ignores the client's request for those features. The negotiation is additive — both sides advertise what they can do and the intersection is what gets used.

---

## Why This Matters for Production Agents

As a Lead AI Engineer at an FTSE 100 company, understanding the protocol at this level gives you three concrete advantages:

### 1. Debugging Without Tooling

When `tools/call` returns an error, you can inspect the raw JSON-RPC exchange. You don't need a GUI debugger — you can reason about the protocol.

### 2. Security Reviews

MCP exposes servers that can run arbitrary operations. Understanding the lifecycle lets you audit where security controls should sit:

- **Transport layer**: stdio is inherently sandboxed (child process). SSE needs TLS + auth.
- **Initialization**: capability negotiation can be used to restrict what a server claims to do vs what it's allowed to do.
- **Operation**: every `tools/call` is an auditable event.

### 3. Custom Transports

If stdio and SSE don't fit your architecture (e.g., you need a message queue transport), understanding the JSON-RPC layer lets you implement a custom transport without reimplementing the protocol.

---

## Common Pitfall: Confusing Client and Host

The most common mental model mistake is treating "client" and "host" as interchangeable. They are not:

- The **host** is the application that owns the user's context and session lifecycle.
- The **client** is a single-connection manager within the host.

A host can kill and recreate clients. A client connects to exactly one server. If you design your system with this distinction, you can gracefully handle server restarts, connection pooling, and multi-server orchestration.

---

## Interview Takeaway

When an interviewer asks "How does MCP work?", trace through the four-phase lifecycle: transport establishment, initialization with capability negotiation, discovery, and operation. Then explain how JSON-RPC 2.0 frames the messages. Finally, connect it to production reasoning: "At our FTSE 100, we use this to design MCP servers as a universal tool layer — one protocol, ten internal APIs, any agent framework." That's the Lead-level answer.

**Next up:** *Building Your First MCP Server with FastMCP* — where we turn this protocol knowledge into a working server.

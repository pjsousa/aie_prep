# Human-in-the-Loop with LangGraph Interrupts

In regulated industries — financial services, healthcare, insurance — an agent cannot act autonomously on every decision. Refunds above a threshold, account closures, sensitive data access, and escalations all require human approval before the agent proceeds.

LangGraph supports this through the **interrupt/resume** pattern. The graph pauses execution at a designated node, waits for external input (usually from a human), and resumes with that input merged into the state.

This is not a bolt-on. It is a first-class feature of the compiled graph, built on top of checkpointing. Every interrupt is a persisted checkpoint. Every resume is a state restore with injected data.

---

## The Interrupt/Resume Flow

```
Agent runs → reaches interrupt node → pauses
    │
    ├── Checkpointer saves state
    ├── Agent returns control to caller
    │
    ▼
External system (dashboard, Slack bot, email) collects human input
    │
    ▼
Human approves/rejects/modifies → update_state called
    │
    ▼
Graph.resume() continues from the paused node
    │
    ▼
Agent sees human input in state and proceeds
```

Key: the agent does not poll. The external system calls `update_state`, which triggers the graph to check for available state updates and resume execution.

---

## Defining an Interrupt Point

There are two ways to create interrupt points.

### 1. interrupt_before / interrupt_after (compile-time)

Declare interrupt points when compiling the graph:

```python
graph = builder.compile(
    checkpointer=checkpointer,
    interrupt_before=["human_approval"],  # pause BEFORE this node
)
```

```python
graph = builder.compile(
    checkpointer=checkpointer,
    interrupt_after=["tool_executor"],    # pause AFTER this node
)
```

`interrupt_before` means the target node has not executed yet — the human can see what the agent plans to do. `interrupt_after` means the node already ran — the human reviews the result.

### 2. NodeCommand.interrupt (runtime)

For dynamic interrupt points inside a node:

```python
from langgraph.types import interrupt

def approval_node(state: AgentState) -> dict:
    # Pause execution and surface this data to the human
    approval_data = {
        "ticket_id": state["ticket_id"],
        "action": "process_refund",
        "amount": state["refund_amount"],
        "customer": state["customer_name"],
        "reason": state["refund_reason"],
    }

    # This raises a special exception that pauses the graph
    human_response = interrupt(
        # First argument: data to show the human
        approval_data,
        # Optional: description for the UI
        description="Manager approval required for refund",
    )

    # human_response is whatever update_state receives
    if human_response.get("approved"):
        return {"refund_approved": True, "approved_by": human_response["approved_by"]}
    else:
        return {"refund_approved": False, "rejection_reason": human_response["reason"]}
```

The `interrupt()` function is the runtime primitive. It pauses execution, surfaces data, and waits for `update_state`. The return value is whatever the external system passes to `update_state`.

---

## The Full Workflow

### 1. Run the graph (it will pause)

```python
# Start the agent — it will pause at the interrupt
thread_config = {"configurable": {"thread_id": "TKT-67890"}}

async for event in graph.astream_events(
    {"messages": [("user", "I need a refund for order ORD-54321")]},
    config=thread_config,
    version="v1",
):
    # When the graph hits the interrupt, we get a special event
    if event["event"] == "on_chain_interrupt":
        approval_data = event["data"]
        print(f"Waiting for approval: {approval_data}")
        # In production: send approval_data to a dashboard/Slack/email
```

The graph pauses. The checkpointer persists the state. The external system now has a `thread_id` and the `approval_data`.

### 2. Collect human input

In a real system, this is a Slack button, a web dashboard, or an email reply. Something produces:

```python
human_decision = {
    "approved": True,
    "approved_by": "manager@company.com",
    "note": "Customer is VIP, approve the refund",
}
```

### 3. Resume the graph

```python
# Update the state with human input
await graph.aupdate_state(
    thread_config,
    {"human_feedback": human_decision},
    # The interrupt node's return value receives this
    as_node="approval_node",
)

# Resume execution
async for event in graph.astream_events(
    None,  # no new input — resume from paused state
    config=thread_config,
    version="v1",
):
    print(event)
```

The graph restores the checkpoint, injects the human decision into the `approval_node`'s return value, and continues execution.

---

## Design Patterns for Human-in-the-Loop

### Pattern 1: Pre-approval (interrupt_before)

Pause **before** the critical action. The human sees what the agent intends to do and approves or rejects it.

```
[Research] → [Draft Response] → [HUMAN APPROVAL] → [Send Email]
                                    │
                            ┌───────┴───────┐
                            │ Approved?      │
                            ├───────┬───────┤
                            │  Yes  │  No   │
                            └───┬───┴───┬───┘
                                │       │
                           [Send]  [Revise]
```

Implementation:

```python
graph = builder.compile(
    checkpointer=checkpointer,
    interrupt_before=["send_email"],
)

def approval_node(state):
    decision = state["human_feedback"]
    if decision["approved"]:
        return {"approved": True, "send": True}
    return {"approved": False, "revision_notes": decision.get("feedback")}
```

### Pattern 2: Post-approval (interrupt_after)

Pause **after** a sensitive action. The human reviews what the agent did.

```
[Execute Refund] → [HUMAN REVIEW] → [Log Audit]
```

### Pattern 3: Conditional interrupt

Only interrupt for high-risk actions:

```python
def risk_check_node(state: AgentState) -> dict:
    risk = assess_risk(state["ticket_id"], state["refund_amount"])
    if risk == "high":
        return {"needs_approval": True}
    return {"needs_approval": False}

def router(state: AgentState) -> str:
    if state.get("needs_approval"):
        return "human_approval"
    return "execute_action"
```

### Pattern 4: Timeout and fallback

An approval that never comes blocks the agent forever. Implement a timeout:

```python
async def approval_with_timeout(state):
    approval_data = {
        "ticket": state["ticket_id"],
        "action": state["proposed_action"],
        "timeout_minutes": 30,
    }

    try:
        response = await asyncio.wait_for(
            # This will resolve when update_state is called
            interrupt(approval_data),
            timeout=1800,  # 30 minutes
        )
        return {"approval_result": response}
    except asyncio.TimeoutError:
        # Fallback: auto-escalate or auto-deny
        return {
            "approval_result": {"approved": False, "reason": "timeout"},
            "escalated": True,
        }
```

---

## Production Considerations

### Notifications

When the graph interrupts, your system must notify the approver. The notification channel (Slack, email, dashboard) depends on the workflow urgency.

```python
# Example: Send Slack notification on interrupt
async def stream_with_notifications(graph, config):
    async for event in graph.astream_events(input, config, version="v1"):
        if event["event"] == "on_chain_interrupt":
            data = event["data"]
            await send_slack_notification(
                channel="#approvals",
                text=f"Approval needed: {data['action']} for ticket {data['ticket_id']}",
                metadata={"thread_id": config["configurable"]["thread_id"]},
            )
        yield event
```

### Multiple Approvers

For high-value actions, you may need multi-party approval. One approach: use multiple interrupt nodes in sequence:

```python
[Manager Approval] → [Compliance Approval] → [Execute]
```

Each interrupt waits for its specific approver. The thread config identifies which interrupt is active.

### Audit Trail

Every interrupt and resume is a checkpoint. This gives you a complete audit trail:

```python
async for state in graph.aget_state_history(thread_config):
    print(state.created_at, state.parent_id, state.values.get("human_feedback"))
```

Use this for compliance reporting: "Who approved what, when, and why."

---

## Common Mistakes

- **Not using a checkpointer.** Interrupts require checkpointing. Without one, the graph cannot persist the paused state.
- **Forgetting the as_node parameter.** When calling `update_state`, you must specify which node should receive the data via `as_node`. Otherwise, the update is applied to the root state but not picked up by the interrupt.
- **Handling the interrupt event incorrectly.** The `on_chain_interrupt` event appears in the stream. If you are not iterating the stream (e.g., using `ainvoke`), the interrupt will still work but you won't see the event — the call will hang waiting for input.
- **No timeout on interrupts.** A paused graph with no timeout can wait forever. Always implement a timeout for production human-in-the-loop.
- **Over-interrupting.** Every interrupt requires a human response. Too many interrupts frustrate operators and defeat the purpose of automation. Use conditional interrupts (only for high-risk actions).

---

## Interview Takeaway

Human-in-the-loop is table stakes for FTSE 100 compliance. A Lead AI Engineer should be able to implement the full pattern: define interrupt points (compile-time and runtime), collect approvals from an external system, resume execution with injected state, and maintain an audit trail. When asked "how does your agent handle a refund approval?", walk through the interrupt/resume flow step by step, including the notification mechanism and timeout fallback.

The interrupt pattern is also the foundation for agent debugging — you can pause at any node, inspect the state, and manually inject corrections.

---

*Next in series: Multi-Agent Supervision with LangGraph — building supervisor/worker topologies.*

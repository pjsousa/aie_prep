# Sales Development Crew: Multi-Agent Lead Research, Outreach, and Scheduling with CrewAI

**Series:** CrewAI — Multi-Agent Orchestration  
**Reading time:** ~15 min  
**Target:** Lead AI Engineer — FTSE 100 Hyper-automation

---

> **Showcase article — unifies concepts from all 8 posts in this series.**

A sales development team manually researching leads, writing outreach emails, and scheduling meetings is exactly the kind of repetitive but knowledge-intensive workflow that multi-agent systems excel at automating.

This article builds a complete **Sales Development Crew** with 3 agents, implements it in CrewAI with sequential and hierarchical processes, then re-implements the same workflow in LangGraph to compare approaches. By the end, you'll have a reusable decision framework for choosing between CrewAI and LangGraph for multi-agent systems.

## The Workflow

```
Lead Input --> Research --> Write Outreach --> Schedule Meeting
```

### Input

```
Lead: Alice Chen, CTO at Acme Corp
Company: Acme Corp (acme.com), Series B, 200 employees, B2B SaaS
```

### Desired Output

1. **Research Brief** — Company overview, funding, key people, recent news
2. **Outreach Email** — Personalized email to Alice Chen
3. **Scheduled Meeting** — Calendar invitation with proposed time slots

## Implementation 1: CrewAI Sequential

### Agents

```python
from crewai import Agent
from crewai_tools import SerperDevTool, ScrapeWebsiteTool
from langchain_openai import ChatOpenAI

search_tool = SerperDevTool()
scrape_tool = ScrapeWebsiteTool()

lead_researcher = Agent(
    role="Lead Researcher",
    goal="Research target companies and identify key decision-makers",
    backstory="""You are a senior research analyst with 15 years of experience
    in B2B intelligence gathering. You know how to separate signal from noise.
    You always produce structured, well-sourced research briefs.""",
    tools=[search_tool, scrape_tool],
    verbose=True,
    allow_delegation=False,
    llm=ChatOpenAI(model="gpt-4o", temperature=0.2),
)

outreach_writer = Agent(
    role="Outreach Writer",
    goal="Write personalized, compelling outreach emails",
    backstory="""You are a senior B2B copywriter who has written campaigns
    for Fortune 500 companies. You know how to grab attention, demonstrate
    value, and drive action.""",
    tools=[],
    verbose=True,
    allow_delegation=False,
    llm=ChatOpenAI(model="gpt-4o", temperature=0.7),
)

scheduler = Agent(
    role="Scheduler",
    goal="Create and send calendar invitations for prospect meetings",
    backstory="""You are an experienced executive assistant who manages
    calendars for C-suite executives. You know how to propose times that work
    and write clear invitation copy.""",
    tools=[],
    verbose=True,
    allow_delegation=False,
    llm=ChatOpenAI(model="gpt-4o", temperature=0.3),
)
```

### Tasks

```python
from crewai import Task

research_task = Task(
    description="""
    Research {lead_name} from {company_name} ({company_domain}).

    1. Find company overview (industry, size, funding, location)
    2. Identify the target person's role, responsibilities, and background
    3. Find recent news (last 6 months): product launches, funding, partnerships
    4. Identify potential pain points the company might be facing
    5. List existing technology stack (if detectable)

    Format as a structured research brief with clear sections.
    """,
    expected_output="""A comprehensive research brief with sections:
    1. Company Overview
    2. Target Person Profile
    3. Recent News and Developments
    4. Potential Pain Points
    5. Technology Stack""",
    agent=lead_researcher,
)

outreach_task = Task(
    description="""
    Using the research brief, craft a personalized outreach email to
    {lead_name} at {company_name}.

    Requirements:
    - Subject line that references a specific finding from the research
    - Opening that shows you've done your homework
    - Value proposition tailored to the company's situation
    - Clear call to action (suggest a 15-min call)
    - Professional, conversational tone
    - Maximum 150 words
    """,
    expected_output="""A complete email with:
    1. Subject line
    2. Personalized body (max 150 words)
    3. Professional signature""",
    agent=outreach_writer,
    context=[research_task],
)

scheduling_task = Task(
    description="""
    Based on the outreach email draft, create a follow-up scheduling proposal.

    1. Suggest 3 meeting time slots spread across the next 2 weeks
    2. Write a brief scheduling message referencing the email
    3. Include a proposed meeting agenda (15 min)
    """,
    expected_output="""A scheduling proposal with:
    1. 3 proposed time slots
    2. Meeting invitation text
    3. 15-min meeting agenda""",
    agent=scheduler,
    context=[outreach_task],
)
```

### Crew

```python
from crewai import Crew, Process

sales_crew = Crew(
    agents=[lead_researcher, outreach_writer, scheduler],
    tasks=[research_task, outreach_task, scheduling_task],
    process=Process.sequential,
    verbose=True,
)

result = sales_crew.kickoff(inputs={
    "lead_name": "Alice Chen",
    "company_name": "Acme Corp",
    "company_domain": "acme.com",
})

print("=== RESEARCH ===")
print(result.tasks_output[0].output)
print("\n=== EMAIL ===")
print(result.tasks_output[1].output)
print("\n=== SCHEDULE ===")
print(result.tasks_output[2].output)
```

### Execution Trace

```
[Lead Researcher]
  Step 1: Reasoning about the research needed
  Step 2: Calling SerperDevTool(query="Acme Corp funding 2024")
  Step 3: Calling SerperDevTool(query="Alice Chen CTO Acme Corp")
  Step 4: Calling ScrapeWebsiteTool(url="acme.com/about")
  Step 5: Writing the research brief
  --> Task complete

[Outreach Writer]
  Step 1: Reading the research brief (injected via context)
  Step 2: Writing email draft
  --> Task complete

[Scheduler]
  Step 1: Reading the email draft
  Step 2: Creating scheduling proposal
  --> Task complete
```

## Implementation 2: CrewAI Hierarchical

The same workflow with a manager agent overseeing the process:

```python
manager_agent = Agent(
    role="Sales Development Manager",
    goal="Oversee the entire lead outreach process and ensure quality",
    backstory="""You are a seasoned sales development leader who has built
    and managed SDR teams. You review every piece of outreach before it
    goes out and demand excellence.""",
    verbose=True,
    allow_delegation=True,
    llm=ChatOpenAI(model="gpt-4o", temperature=0.3),
)

hierarchical_crew = Crew(
    agents=[lead_researcher, outreach_writer, scheduler],
    tasks=[research_task, outreach_task, scheduling_task],
    process=Process.hierarchical,
    manager_agent=manager_agent,
    verbose=True,
)
```

With hierarchical process, the manager:

1. Reviews the research brief and may ask the researcher to dig deeper
2. Reviews the email draft and may request revisions
3. Reviews the scheduling proposal and may suggest better time slots
4. Approves the final output

This adds 3-5 extra LLM calls but produces higher-quality results.

## Reimplementation in LangGraph

To understand the tradeoffs, let's implement the same workflow in LangGraph.

```python
from typing import TypedDict, Literal, Annotated
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage
import operator

class SalesState(TypedDict):
    lead_name: str
    company_name: str
    company_domain: str
    research_brief: str
    email_draft: str
    schedule_proposal: str
    messages: Annotated[list, operator.add]
    errors: list[str]

llm = ChatOpenAI(model="gpt-4o")

def research_node(state: SalesState) -> SalesState:
    prompt = f"""Research {state['lead_name']} from {state['company_name']}
    ({state['company_domain']}). Provide a structured research brief with:
    Company Overview, Target Person Profile, Recent News, Potential Pain
    Points, Technology Stack."""
    response = llm.invoke([SystemMessage(content=prompt)])
    return {"research_brief": response.content, "messages": [response]}

def review_research_node(state: SalesState) -> SalesState:
    prompt = f"""Review this research brief for completeness:
    {state['research_brief']}
    Rate each section as COMPLETE or INCOMPLETE."""
    response = llm.invoke([SystemMessage(content=prompt)])
    return {"messages": [response]}

def write_node(state: SalesState) -> SalesState:
    prompt = f"""Using this research brief: {state['research_brief']}
    Write a personalized outreach email to {state['lead_name']}
    at {state['company_name']}. Requirements: personalized subject line,
    shows research, clear value prop, call to action, max 150 words."""
    response = llm.invoke([SystemMessage(content=prompt)])
    return {"email_draft": response.content, "messages": [response]}

def schedule_node(state: SalesState) -> SalesState:
    prompt = f"""Create a scheduling proposal for a meeting based on this
    email: {state['email_draft']}. Include: 3 proposed time slots, meeting
    invitation text, 15-min agenda."""
    response = llm.invoke([SystemMessage(content=prompt)])
    return {"schedule_proposal": response.content, "messages": [response]}

def research_router(state: SalesState) -> Literal["write", "review_research"]:
    if "INCOMPLETE" in state["messages"][-1].content:
        return "research"
    return "write"

builder = StateGraph(SalesState)
builder.add_node("research", research_node)
builder.add_node("review_research", review_research_node)
builder.add_node("write", write_node)
builder.add_node("schedule", schedule_node)

builder.set_entry_point("research")
builder.add_edge("research", "review_research")
builder.add_conditional_edges("review_research", research_router)
builder.add_edge("write", "schedule")
builder.add_edge("schedule", END)

graph = builder.compile(checkpointer=MemorySaver())

result = graph.invoke(
    {
        "lead_name": "Alice Chen",
        "company_name": "Acme Corp",
        "company_domain": "acme.com",
        "research_brief": "",
        "email_draft": "",
        "schedule_proposal": "",
        "messages": [],
        "errors": [],
    },
    config={"configurable": {"thread_id": "lead-001"}},
)

print(result["research_brief"])
print(result["email_draft"])
print(result["schedule_proposal"])
```

## Comparison: CrewAI vs LangGraph for This Use Case

| Dimension | CrewAI Implementation | LangGraph Implementation |
|-----------|----------------------|-------------------------|
| **Lines of code** | ~80 (agents + tasks + crew) | ~140 (state + nodes + edges) |
| **Development time** | ~30 minutes | ~1 hour |
| **Readability** | High — role/goal/backstory tells the story | Medium — must trace the graph |
| **Review loop** | Hierarchical mode adds review | Custom review node + conditional edge |
| **Error recovery** | Agent-level retry | Custom error edges per node |
| **State visibility** | Task outputs only | Full state at any point |
| **Testing** | Integration test via crew.kickoff() | Unit test individual nodes |
| **Flexibility** | Linear pipeline | Can add loops, branches easily |

## Decision Framework

### Use CrewAI when:

1. **Workflow is a linear pipeline** — Step A -> Step B -> Step C with clear handoffs
2. **Agents have distinct, non-overlapping roles** — Research, write, schedule — no shared responsibilities
3. **Team size is 2-5 agents** — CrewAI's abstraction works best at this scale
4. **Rapid prototyping is the goal** — Get from idea to working system in hours
5. **Stakeholders need to understand the system** — Role/goal/backstory is self-documenting

### Use LangGraph when:

1. **Workflow has conditional branches** — "If research finds X, then do Y, else Z"
2. **Workflow has loops or retry logic** — "Research incomplete? Research again"
3. **Fine-grained state control is needed** — Inspect or modify state between steps
4. **Complex error recovery** — "If tool A fails, try tool B, then escalate"
5. **Human-in-the-loop with interrupts** — Pause for approval, resume later

### For this Sales Development Crew:

The CrewAI sequential implementation is **the right choice** for 80% of use cases. The workflow is linear, roles are distinct, and the task abstraction maps perfectly.

The LangGraph implementation wins when you need:
- A research quality review loop with conditional retry
- The ability to pause mid-workflow for human approval of the email before scheduling
- Fine-grained token budget tracking per step

## Production Considerations

### Rate limiting and cost tracking

```python
class CostTrackingCrew:
    def __init__(self, agents, tasks, process, budget_tokens=10000):
        self.crew = Crew(agents=agents, tasks=tasks, process=process)
        self.budget_tokens = budget_tokens
        self.total_tokens = 0
    
    def kickoff(self, inputs):
        result = self.crew.kickoff(inputs=inputs)
        self.total_tokens += result.token_usage.total_tokens
        
        if self.total_tokens > self.budget_tokens:
            print(f"WARNING: Budget exceeded ({self.total_tokens})")
        
        return result
```

### Parallel lead processing

```python
import asyncio

async def process_lead_batch(leads: list[dict]):
    crews = [create_sales_crew(lead) for lead in leads]
    results = await asyncio.gather(*[c.kickoff_async() for c in crews])
    return results
```

### Compliance and audit trail

Every crew run produces a full audit trail via callbacks:

```python
def audit_callback(task_output):
    audit_entry = {
        "timestamp": time.time(),
        "agent": task_output.agent,
        "task": task_output.description[:100],
        "output_preview": task_output.output[:200],
        "tokens": task_output.token_usage.total_tokens if task_output.token_usage else 0,
        "tools_used": task_output.used_tools,
    }
    audit_log.append(audit_entry)

sales_crew = Crew(
    agents=[lead_researcher, outreach_writer, scheduler],
    tasks=[research_task, outreach_task, scheduling_task],
    process=Process.sequential,
    task_callback=audit_callback,
)
```

## Architecture Diagram

```
                         +------------------+
                         |  Input Variables |
                         |  (lead, company, |
                         |   domain)        |
                         +--------+---------+
                                  |
                                  v
                    +-----------------------------+
                    |       CrewAI Kickoff        |
                    |  Dependency Resolution      |
                    |  Variable Injection         |
                    +-----------------------------+
                                  |
             +--------------------+--------------------+
             |                                         |
             v                                         v
   +-------------------+                    +----------------------+
   | Sequential Crew   |                    | Hierarchical Crew    |
   |                   |                    |                      |
   | Lead Researcher   |                    | Sales Dev Manager    |
   |  -> research brief|                    |  delegates + reviews |
   |         |         |                    |  +----+----+----+    |
   |         v         |                    |  |    |    |    |    |
   | Outreach Writer   |                    |  v    v    v    v    |
   |  -> email draft   |                    | Res  Writ  Sched    |
   |         |         |                    |                  |
   |         v         |                    +----------------------+
   | Scheduler         |                              |
   |  -> meeting       |                              v
   |     proposal      |                    +----------------------+
   +-------------------+                    |   Final Output       |
             |                              |   (reviewed)         |
             v                              +----------------------+
   +-------------------+
   |   Final Output    |
   | (3 task outputs)  |
   +-------------------+
                                  |
                                  v
                    +-----------------------------+
                    |       CrewOutput Object      |
                    |  tasks_output[0]: research   |
                    |  tasks_output[1]: email      |
                    |  tasks_output[2]: schedule   |
                    |  token_usage: total tokens   |
                    +-----------------------------+
                                  |
                                  v
                    +-----------------------------+
                    |     Callback Observability   |
                    |  step_callback: per-step log |
                    |  task_callback: per-task     |
                    |  audit_callback: compliance  |
                    +-----------------------------+
```

## Extending the Crew

The base 3-agent crew can be extended with additional agents:

```python
compliance_reviewer = Agent(
    role="Compliance Reviewer",
    goal="Ensure all outbound communications meet regulatory standards",
    backstory="You are a compliance officer at a financial institution...",
    llm=ChatOpenAI(model="gpt-4o", temperature=0.1),
)

account_researcher = Agent(
    role="Account Researcher",
    goal="Find existing relationships and account history",
    backstory="You are a CRM specialist who can find any account record...",
    tools=[crm_tool],
)
```

Add them to the task chain:

```python
compliance_task = Task(
    description="Review the outreach email for compliance issues",
    expected_output="APPROVED or specific compliance concerns",
    agent=compliance_reviewer,
    context=[outreach_task],
)
```

## The Lead AI Engineer Takeaway

This showcase demonstrates the complete CrewAI development lifecycle:

1. **Define agents** with roles, goals, and backstories
2. **Define tasks** with descriptions, expected outputs, and context dependencies
3. **Choose a process** — sequential for simplicity, hierarchical for quality control
4. **Kick off** the crew with input variables
5. **Monitor** with callbacks and event emitters
6. **Compare** with LangGraph to validate the framework choice

The Sales Development Crew is a realistic, production-ready pattern that you can extend with additional agents (Compliance Reviewer, Account Researcher) or richer tools (CRM integration, email-sending API, calendar API).

When an interviewer asks "Walk me through a multi-agent system you've designed," this is the blueprint. Start with the workflow, define agents and tasks, choose the process, implement, and justify your framework choice against alternatives.

---

**End of Series 6: CrewAI — Multi-Agent Orchestration**
**Next Series:** *Agent Framework Tradeoff Synthesis*

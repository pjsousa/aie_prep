# Pydantic Structured Output in LangGraph

Free-text LLM responses are fine for chat bots. Production agents need typed, validated, schema-enforced outputs — a ticket object with required fields, a refund decision with an amount and reason code, a classification result with a fixed set of labels.

LangGraph's state schema is already Pydantic-compatible. But integrating structured output goes further: you tell the LLM to produce output conforming to a Pydantic model, validate it, and store the validated result in the graph state.

This post covers Pydantic integration at three levels: LLM output parsing, state schema validation, and production patterns for structured agent outputs.

---

## Why Structured Output Matters

- **Reliability.** The LLM cannot omit required fields or invent new ones.
- **Type safety.** Downstream systems (databases, APIs, UIs) receive data in the expected format.
- **Validation.** Pydantic catches malformed data before it reaches production pipelines.
- **Testing.** Structured outputs are assertable in unit tests.

---

## Level 1: LLM Output Parsing

The most basic level: tell the LLM to respond with JSON matching a Pydantic model, then parse the response.

```python
from pydantic import BaseModel, Field
from langchain_core.output_parsers import PydanticOutputParser

class TicketClassification(BaseModel):
    category: str = Field(description="The ticket category: billing, technical, account, general")
    priority: str = Field(description="Priority level: low, medium, high, critical")
    requires_escalation: bool = Field(description="Whether this ticket needs human escalation")
    confidence: float = Field(description="Confidence score for this classification", ge=0, le=1)

parser = PydanticOutputParser(pydantic_object=TicketClassification)

prompt = ChatPromptTemplate.from_messages([
    ("system", "Classify the support ticket. {format_instructions}"),
    ("human", "{ticket_text}"),
]).partial(format_instructions=parser.get_format_instructions())

chain = prompt | llm | parser
result = chain.invoke({"ticket_text": "I was charged twice for my subscription"})
# result is a TicketClassification instance
# result.category == "billing"
# result.priority == "high"
```

The `PydanticOutputParser` injects format instructions into the prompt and parses the LLM's JSON response into the Pydantic model.

---

## Level 2: with_structured_output (Modern Approach)

LangChain/LangGraph's modern approach uses `with_structured_output`, which leverages the LLM's native structured output mode (OpenAI JSON mode, Anthropic tool use, etc.) instead of prompt-based JSON parsing.

```python
from langchain_openai import ChatOpenAI

llm = ChatOpenAI(model="gpt-4o")

# Bind the schema directly to the LLM
structured_llm = llm.with_structured_output(TicketClassification)

# Invoke — returns a TicketClassification instance directly
result = structured_llm.invoke("I was charged twice for my subscription")
# result.category == "billing"
```

### How it works

`with_structured_output` translates the Pydantic model into the LLM's native schema format:
- **OpenAI**: registers the schema as a `tool` and forces `tool_choice` on that tool.
- **Anthropic**: uses `tool_use` with the schema.
- **Gemini**: uses `response_schema` / `function_call`.

The result is a validated Pydantic instance, not a raw JSON string. No prompt engineering required.

### Multiple output schemas

Use multiple structured outputs in the same agent:

```python
class CustomerInfo(BaseModel):
    name: str
    email: str
    account_age_days: int

class ActionPlan(BaseModel):
    actions: list[str]
    priority: str
    deadline: str

# Two different structured calls in different nodes
customer_llm = llm.with_structured_output(CustomerInfo)
plan_llm = llm.with_structured_output(ActionPlan)
```

---

## Level 3: Structured Output as Graph State

Incorporate validated structured data directly into the LangGraph state schema:

```python
from typing import TypedDict, Annotated
from langgraph.graph import StateGraph, START, END
import operator

# ── Pydantic Models for Agent Outputs ──

class TicketInfo(BaseModel):
    ticket_id: str
    customer_id: str
    category: str
    description: str
    created_at: str

class ResolutionPlan(BaseModel):
    steps: list[str]
    estimated_time: str
    requires_human: bool

class FinalResponse(BaseModel):
    summary: str
    action_taken: str
    ticket_status: str  # "resolved", "escalated", "pending"

# ── LangGraph State Schema ──

class AgentState(TypedDict):
    messages: Annotated[List[BaseMessage], operator.add]
    ticket: TicketInfo | None          # validated Pydantic model
    resolution: ResolutionPlan | None  # validated Pydantic model
    response: FinalResponse | None     # validated Pydantic model

# ── Nodes ──

async def classify_ticket(state: AgentState) -> dict:
    structured_llm = llm.with_structured_output(TicketInfo)
    ticket = structured_llm.invoke(state["messages"])
    return {"ticket": ticket}

async def create_resolution(state: AgentState) -> dict:
    structured_llm = llm.with_structured_output(ResolutionPlan)
    plan = structured_llm.invoke([
        {"role": "system", "content": "Create a resolution plan for this ticket."},
        {"role": "user", "content": f"Ticket: {state['ticket'].model_dump_json()}"},
    ])
    return {"resolution": plan}

async def generate_response(state: AgentState) -> dict:
    structured_llm = llm.with_structured_output(FinalResponse)
    response = structured_llm.invoke([
        {"role": "system", "content": "Generate the final response."},
        {"role": "user", "content": f"Ticket: {state['ticket'].model_dump_json()}\nPlan: {state['resolution'].model_dump_json()}"},
    ])
    return {"response": response}

# ── Build Graph ──

builder = StateGraph(AgentState)
builder.add_node("classify", classify_ticket)
builder.add_node("plan", create_resolution)
builder.add_node("respond", generate_response)

builder.add_edge(START, "classify")
builder.add_edge("classify", "plan")
builder.add_edge("plan", "respond")
builder.add_edge("respond", END)

graph = builder.compile(checkpointer=MemorySaver())
```

### State serialization for Pydantic models

Pydantic models in state must be serialisable for checkpointing. LangGraph handles `BaseModel` instances correctly as long as they implement `.model_dump()` (Pydantic v2) or `.dict()` (Pydantic v1).

```python
# Custom serializer for non-standard types
class CustomState(TypedDict):
    ticket: TicketInfo

    class Config:
        arbitrary_types_allowed = True
```

---

## Level 4: Union Outputs and Fallback Schemas

Sometimes the output could be one of several types. Use discriminated unions:

```python
from typing import Union
from pydantic import Field
from typing import Literal

class BillingQuery(BaseModel):
    type: Literal["billing"] = "billing"
    invoice_id: str | None = None
    issue: str

class TechQuery(BaseModel):
    type: Literal["technical"] = "technical"
    error_code: str | None = None
    system: str

class GeneralQuery(BaseModel):
    type: Literal["general"] = "general"
    topic: str

QueryType = Union[BillingQuery, TechQuery, GeneralQuery]

# LangChain supports discriminated unions via with_structured_output
structured_llm = llm.with_structured_output(QueryType)
result = structured_llm.invoke("My internet is down")
# isinstance(result, TechQuery) == True
# result.error_code == "NET-001" (if extracted)
```

---

## Validation and Retry

Sometimes the LLM produces output that fails Pydantic validation. Add a validation node with retry:

```python
async def validate_and_retry(state: AgentState) -> dict:
    try:
        # Attempt to parse the classification
        ticket = TicketInfo.model_validate(state["raw_classification"])
        return {"ticket": ticket, "validation_errors": None}
    except ValidationError as e:
        # Retry with error feedback
        retry_prompt = f"""
The previous classification was invalid.
Errors: {e.errors()}
Please re-classify the ticket following the schema strictly.
Ticket text: {state["messages"][-1].content}
"""
        fixed = llm.with_structured_output(TicketInfo).invoke(retry_prompt)
        return {"ticket": fixed, "validation_errors": 1}
```

For production, limit retries:

```python
def router_after_validation(state: AgentState) -> str:
    if state.get("validation_errors", 0) >= 3:
        return "human_fallback"  # escalate
    if state.get("ticket"):
        return "next_step"
    return "retry_classify"
```

---

## Production Patterns

### 1. Schema versioning

Pydantic models change over time. Version your state schemas:

```python
class TicketInfoV1(BaseModel):
    ticket_id: str
    category: str

class TicketInfoV2(BaseModel):
    ticket_id: str
    category: str
    subcategory: str
    priority: int
```

Store the schema version in state to handle migration:

```python
class AgentState(TypedDict):
    schema_version: int
    ticket: TicketInfoV1 | TicketInfoV2 | None
```

### 2. Partially structured output

For long-form responses with structured fields, split the output:

```python
class EmailDraft(BaseModel):
    subject: str = Field(description="Email subject line")
    body_preview: str = Field(description="First 200 chars of the email body")
    priority: str
    attachments: list[str]

# Full body is returned as unstructured text alongside the structured preview
def draft_email_node(state: AgentState) -> dict:
    structured_llm = llm.with_structured_output(EmailDraft)
    schema = structured_llm.invoke(state["messages"])
    full_body = llm.invoke(f"Write the full email body for: {schema.subject}")
    return {
        "email_draft": schema,
        "email_full_body": full_body.content,
    }
```

### 3. Nesting and complex schemas

```python
class Address(BaseModel):
    street: str
    city: str
    postcode: str
    country: str

class CustomerRecord(BaseModel):
    customer_id: str
    name: str
    email: str
    address: Address
    preferences: dict[str, str]
    tags: list[str]
```

Deeply nested schemas work with `with_structured_output` as long as the LLM supports the complexity.

---

## Common Mistakes

- **Using PydanticWithoutValidation shorthand.** This skips validation. For production, always use full Pydantic models.
- **Forgetting that state must be serialisable.** If a Pydantic model has non-serialisable fields (e.g., `datetime` without a serializer), checkpointing fails. Use `model_dump(mode="json")` to ensure JSON compatibility.
- **Over-specifying the schema.** Too many required fields with complex constraints increase the chance of LLM failure. Keep schemas as simple as possible while meeting the validation requirements.
- **Not handling validation failures.** The LLM will occasionally produce invalid output. Always have a retry or fallback mechanism.
- **Mixing Pydantic v1 and v2.** LangChain uses Pydantic v2 by default. If you use `BaseModel` from Pydantic v1, serialization may break.

---

## Interview Takeaway

Pydantic structured output is how production agents produce reliable, typed data. A Lead AI Engineer should demonstrate knowledge of three levels: prompt-based JSON parsing (`PydanticOutputParser`), native structured output (`with_structured_output`), and schema-validated graph state with retry logic. When asked "how do you ensure an agent produces valid output?", the answer should include schema enforcement, validation nodes, and fallback strategies.

Structured output is not optional. Every agent that writes to a database, triggers a workflow, or feeds a downstream system must produce validated, typed data.

---

*Next in series: Streaming Tokens from LangGraph Agents — real-time output for responsive UX.*

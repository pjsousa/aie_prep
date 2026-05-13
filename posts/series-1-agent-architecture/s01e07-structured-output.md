# Structured Output: Making LLMs Behave with Typed Schemas

**Series:** Agent Architecture & Design Patterns  
**Reading time:** ~5 min  
**Target:** Lead AI Engineer — FTSE 100 Hyper-automation

---

An LLM that returns free text is a suggestion engine. An LLM that returns typed, validated JSON is a system component. The difference is **structured output** — and it's the single most important technique for integrating LLMs into production software.

Production agents don't have the luxury of parsing human language and hoping for the best. They need guaranteed schemas: tool calls with typed arguments, classification results with enum values, extraction results with validated fields. Every major LLM provider now supports structured output natively, and understanding how to use it — and when to build your own layer on top — is table stakes for a Lead AI Engineer.

## The Problem: LLMs Lie About Types

Without structured output, you're at the mercy of the model's mood:

```
User: Extract the invoice details from this email.

Model: {
  "invoice_number": "INV-001",
  "amount": "one thousand two hundred thirty four dollars and fifty six cents",  // string! not number!
  "date": "yesterday",                                                          // not a date!
  "line_items": null                                                             // missing required field!
}
```

The LLM *can* output JSON, but it doesn't *guarantee* JSON. Without enforcement, you get type mismatches, missing fields, invented fields, and free-text-embedded-in-JSON.

## Solution 1: Native Structured Output (OpenAI)

OpenAI's `response_format` parameter with a Pydantic model guarantees the output matches your schema:

```python
from pydantic import BaseModel, Field
from openai import OpenAI

class Invoice(BaseModel):
    invoice_number: str = Field(description="Format: INV-XXXXX")
    amount_cents: int = Field(description="Total amount in cents")
    date: str = Field(description="ISO 8601 date")
    vendor_name: str
    line_items: list[LineItem]
    is_valid: bool

class LineItem(BaseModel):
    description: str
    quantity: int = Field(gt=0)
    unit_price_cents: int = Field(gt=0)

client = OpenAI()
response = client.beta.chat.completions.parse(
    model="gpt-4o",
    messages=[...],
    response_format=Invoice,
)

invoice = response.choices[0].message.parsed  # Already a Pydantic model
```

**Key properties:**
- The model is *constrained* to output JSON matching the schema
- Nested models, enums, unions, and optional fields all work
- The response is *parsed and validated* before you receive it
- If the model produces invalid output, the API retries internally

### How It Works Internally

OpenAI's structured output uses a technique called **constrained decoding with grammar-based sampling**. The model's token probabilities are filtered so that only tokens that produce valid JSON according to your schema are allowed. This is fundamentally different from "prompt it to output JSON" — it physically cannot output invalid JSON for the given schema.

```
Without structured output:
  Token probability: {" → { → "amount": " → one → thousand → ...  (any text allowed)

With structured output:
  Token probability: {" → { → "amount": " → 1 → 2 → 3 → 4 → ...  (only digits allowed for int field)
```

## Solution 2: Pydantic + JSON Mode

Before structured output was available, the standard approach was Pydantic validation with retries:

```python
from pydantic import BaseModel, ValidationError
from openai import OpenAI
import json

class SearchQuery(BaseModel):
    keywords: list[str]
    max_results: int = Field(default=5, ge=1, le=100)
    sort_by: str = Field(default="relevance", pattern="^(relevance|date|rating)$")

def extract_search_params(user_input: str, max_retries: int = 3) -> SearchQuery:
    for attempt in range(max_retries):
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "system", "content": (
                    "Extract search parameters from the user's query. "
                    "Respond with a JSON object matching this schema: "
                    f"{SearchQuery.model_json_schema()}"
                )},
                {"role": "user", "content": user_input}
            ],
            response_format={"type": "json_object"}
        )

        try:
            data = json.loads(response.choices[0].message.content)
            return SearchQuery.model_validate(data)
        except (json.JSONDecodeError, ValidationError) as e:
            if attempt == max_retries - 1:
                raise
            continue  # retry
```

**Pros:** Works with any model (even open-source), gives you control over retry logic, no vendor lock-in.  
**Cons:** Higher latency due to retries, no guarantee on a single pass, more complex error handling.

## Solution 3: Tool Calling as Structured Output

Every tool call is itself a structured output — the model outputs a typed JSON object matching the function schema. You can abuse this for general structured extraction:

```python
response = client.chat.completions.create(
    model="gpt-4o",
    messages=[...],
    tools=[{
        "type": "function",
        "function": {
            "name": "extract_invoice",
            "description": "Extract invoice data from email text",
            "parameters": Invoice.model_json_schema()
        }
    }],
    tool_choice={"type": "function", "function": {"name": "extract_invoice"}}
)

# Parse from tool call arguments
tool_call = response.choices[0].message.tool_calls[0]
invoice = Invoice.model_validate_json(tool_call.function.arguments)
```

This was the pre-`response_format` approach and still works. The advantage: you can also include *real* tools alongside the extraction tool, letting the model decide whether to extract or do something else.

## When Each Approach Wins

| Approach | When to Use | Why |
|----------|-------------|-----|
| Native structured output (`parse`) | OpenAI-only stack, need hard guarantees | Built-in retry, constrained decoding, no extra code |
| Pydantic + JSON mode + retries | Multi-provider, need fallbacks | Works with Anthropic, open-source models |
| Tool call as structured output | Hybrid scenarios (extract + act) | Single response can both extract and trigger actions |
| Raw prompt engineering | Quick prototypes | Zero setup, but unreliable |

## Production Patterns

### 1. Retry with Feedback

When validation fails, give the model feedback on *why*:

```python
async def structured_with_feedback(schema: type[BaseModel], prompt: str) -> BaseModel:
    messages = [{"role": "user", "content": prompt}]

    for attempt in range(3):
        response = await llm.chat(
            messages=messages,
            response_format=schema
        )

        try:
            return schema.model_validate(response.choices[0].message.parsed)
        except ValidationError as e:
            messages.append({
                "role": "user",
                "content": f"Validation error: {e}. Fix the response."
            })

    raise MaxRetriesError(f"Failed after 3 attempts for schema {schema.__name__}")
```

### 2. Partial Output Streaming

For long structured outputs, stream the validated chunks:

```python
async def stream_structured(schema: type[BaseModel], prompt: str):
    stream = await llm.chat.stream(
        messages=[...],
        response_format=schema
    )

    buffer = ""
    async for chunk in stream:
        if chunk.type == "content.delta":
            buffer += chunk.delta
            # Try to parse partial JSON
            try:
                partial = schema.model_validate_json(buffer, strict=False)
                yield partial
            except ValidationError:
                pass  # incomplete JSON, wait for more
```

### 3. Union Types for Flexible Routing

Use discriminated unions for multi-scenario extraction:

```python
from typing import Union
from pydantic import BaseModel, Field

class BillingQuery(BaseModel):
    type: str = "billing"
    invoice_id: str
    action: str = Field(pattern="^(status|pay|dispute)$")

class TechSupportQuery(BaseModel):
    type: str = "tech_support"
    error_code: str
    system: str

class AccountQuery(BaseModel):
    type: str = "account"
    account_id: str
    request_type: str = Field(pattern="^(upgrade|downgrade|cancel|info)$")

IncomingQuery = Union[BillingQuery, TechSupportQuery, AccountQuery]
```

The model will output exactly one variant, and you can pattern-match on it.

### 4. Validation Beyond Types

Pydantic validators enforce business rules, not just types:

```python
from pydantic import BaseModel, field_validator

class RefundRequest(BaseModel):
    amount_cents: int
    reason: str

    @field_validator("amount_cents")
    @classmethod
    def no_refunds_over_10000(cls, v: int) -> int:
        if v > 100_00:  # $100
            raise ValueError("Refunds over $100 require human approval")
        return v

    @field_validator("reason")
    @classmethod
    def reason_not_empty(cls, v: str) -> str:
        if len(v.strip()) < 10:
            raise ValueError("Reason must be at least 10 characters")
        return v
```

This catches policy violations *at the LLM output stage* — before the refund is processed.

## The Interview Takeaway

Structured output is a cornerstone of production agent design:

> *"Production agents cannot consume free text. Every agent output must conform to a typed schema. I use Pydantic models for schema definition, OpenAI's structured output for constrained generation, and validation with retries as a fallback. The key insight is that structured output isn't just about parsing — it's about constraining the model's output space so it physically cannot produce invalid results. This turns the LLM from a text generator into a reliable system component with typed contracts."*

Be ready to sketch the three approaches (native, tool-call-based, retry-based) and explain the tradeoffs. A Lead-level answer shows you've implemented all three and know which to use when.

---

**Next in series:** *Input/Output Guardrails: Protecting Your Agent from Itself*

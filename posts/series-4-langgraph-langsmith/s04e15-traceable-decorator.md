# The traceable Decorator: Instrumenting Any Python Function

LangGraph auto-traces nodes and LLM calls. But what about everything else in your system? The RAG retrieval pipeline, the database query, the business logic function, the API client, the custom embedding service, the legacy Java service wrapper?

LangSmith's `@traceable` decorator instruments **any** Python function with tracing. Not just LangChain components — any function. This is how you build end-to-end observability across your entire agent system, including code that has never heard of LangGraph.

---

## Basic Usage

Add `@traceable` to any function:

```python
from langsmith import traceable

@traceable
def get_customer_data(customer_id: str) -> dict:
    """Fetch customer data from the CRM system."""
    response = requests.get(f"https://crm.company.com/api/customers/{customer_id}")
    response.raise_for_status()
    return response.json()

@traceable
def calculate_risk_score(customer: dict, amount: float) -> float:
    """Calculate fraud/risk score for a transaction."""
    # Complex business logic
    score = 0.0
    if customer.get("tier") == "premium":
        score += 0.1
    if amount > 10000:
        score += 0.5
    # ... more rules
    return min(score, 1.0)

@traceable
def send_notification(user_id: str, message: str) -> bool:
    """Send a push notification via the notification service."""
    return notification_client.send(user_id, message)
```

Every call to these functions now appears in LangSmith as a trace span with:
- Function name and module
- Input arguments (with sensitive data redaction)
- Return value
- Duration
- Error state

---

## The Trace Tree

When traced functions call other traced functions, LangSmith builds a tree:

```python
@traceable
def process_refund(ticket_id: str, amount: float) -> dict:
    # This call is a child span
    customer = get_customer_data(ticket_id.split("-")[0])

    # This call is another child span
    risk = calculate_risk_score(customer, amount)

    if risk > 0.7:
        return {"status": "flagged", "reason": "high_risk"}

    result = refund_api.process(ticket_id, amount)

    # This call is another child span
    send_notification(customer["user_id"], f"Refund of ${amount} processed")

    return {"status": "completed", "refund_id": result["id"]}

result = process_refund("TKT-12345", 250.00)
```

In LangSmith, the trace looks like:

```
process_refund (324ms)
├── get_customer_data (45ms)
├── calculate_risk_score (2ms)
└── send_notification (120ms)
```

This works across async boundaries, modules, and even separate services (if you pass the run context).

---

## Customising Traces

### Name and metadata

```python
@traceable(
    name="crm.customer_lookup",           # custom name for the trace
    run_type="tool",                       # "chain", "tool", "llm", "retriever"
    metadata={"service": "crm", "version": "v2"},
    tags=["read-only", "cacheable"],
)
def get_customer_data(customer_id: str) -> dict:
    ...
```

### Redacting sensitive inputs/outputs

```python
@traceable(
    process_inputs=lambda inputs: {
        k: ("***REDACTED***" if k in ("password", "ssn", "token") else v)
        for k, v in inputs.items()
    },
    process_outputs=lambda outputs: {
        k: ("***REDACTED***" if k in ("credit_card", "cvv") else v)
        for k, v in outputs.items()
    },
)
def process_payment(customer_id: str, credit_card: str, amount: float) -> dict:
    ...
```

Never log raw PII or credentials. The `process_inputs` lambda is guaranteed to run before the trace is sent.

---

## Async Support

`@traceable` works with async functions:

```python
@traceable
async def async_get_customer_data(customer_id: str) -> dict:
    async with httpx.AsyncClient() as client:
        response = await client.get(f"https://crm.company.com/api/customers/{customer_id}")
        return response.json()

@traceable
async def async_process_refund(ticket_id: str, amount: float) -> dict:
    customer = await async_get_customer_data(ticket_id)
    risk = calculate_risk_score(customer, amount)  # sync call inside async
    ...
```

The trace correctly tracks the async context, even when mixing sync and async.

---

## Generator Functions

Trace generators — useful for streaming RAG results:

```python
@traceable
def search_documents(query: str, top_k: int = 5):
    """Generator that yields documents one by one."""
    results = vector_store.similarity_search(query, k=top_k)
    for doc in results:
        yield doc.page_content

# In LangSmith, each yield appears as a child span
for chunk in search_documents("refund policy"):
    print(chunk)
```

---

## Context Passing Across Service Boundaries

When tracing spans across different services or processes, pass the trace context:

```python
from langsmith.run_helpers import get_current_run_tree

@traceable
async def process_ticket_internal(ticket_id: str) -> dict:
    # Get the current trace context
    current_run = get_current_run_tree()

    # Pass context to a sub-process or external service
    response = await http_client.post(
        "https://ml-service.company.com/classify",
        json={"ticket_id": ticket_id},
        headers={
            "X-Langsmith-Run-Id": current_run.trace_id,
            # The downstream service can use this to attach spans
        },
    )
    return response.json()
```

The downstream service (if also instrumented with LangSmith) can attach its spans as children of the parent run.

---

## Integrating with Non-Python Services

For services written in Java, C#, or Go, create spans via the LangSmith REST API:

```python
@traceable
def call_java_classification_service(text: str) -> dict:
    # Create a child span for the external call
    span_id = str(uuid4())

    # Push span start to LangSmith
    client.create_run(
        name="java_classifier",
        run_type="chain",
        inputs={"text": text[:200]},
        parent_run_id=get_current_run_tree().id,
    )

    # Call the Java service
    result = java_grpc_client.classify(ClassifyRequest(text=text))

    # Push span end to LangSmith
    client.update_run(
        run_id=span_id,
        outputs={"classification": result.category},
        end_time=datetime.utcnow(),
    )

    return {"category": result.category}
```

---

## Tracing in Production

### Sampling

For high-throughput systems, trace sampling:

```python
import random

def should_trace(sample_rate: float = 0.1) -> bool:
    return random.random() < sample_rate

@traceable(
    metadata={"sampled": True},
    # Only trace when condition is met
)
def expensive_function(data: dict):
    ...

# Conditional invocation
if should_trace():
    result = expensive_function(input_data)
else:
    result = expensive_function.__wrapped__(input_data)  # skip tracing
```

### Async batch processing

For background tasks:

```python
@traceable
async def nightly_batch_process():
    """Traced at the top level. Each sub-call is a child."""
    tickets = await fetch_open_tickets()
    for ticket in tickets:
        await process_single_ticket(ticket)  # each is a child span

# In the background worker
asyncio.create_task(nightly_batch_process())
```

---

## Practical Example: Full RAG Pipeline with traceable

```python
from langsmith import traceable

@traceable(run_type="retriever")
def retrieve_documents(query: str, top_k: int = 3) -> list[dict]:
    """Retrieve relevant documents from the vector store."""
    embeddings = embedding_service.embed(query)
    results = vector_store.query(embeddings, top_k=top_k)
    return [{"title": r["title"], "content": r["content"][:500]} for r in results]

@traceable(run_type="chain")
def build_context(documents: list[dict]) -> str:
    """Build a context string from retrieved documents."""
    return "\n\n".join(f"Source: {d['title']}\n{d['content']}" for d in documents)

@traceable(run_type="llm")
def generate_answer(context: str, question: str) -> str:
    """Generate an answer using the LLM."""
    prompt = f"""Context: {context}
Question: {question}
Answer based on the context above."""
    return llm.invoke(prompt)

@traceable
def rag_pipeline(question: str) -> dict:
    docs = retrieve_documents(question)
    context = build_context(docs)
    answer = generate_answer(context, question)
    return {"answer": answer, "sources": [d["title"] for d in docs]}
```

In LangSmith, you get:

```
rag_pipeline (2.1s)
├── retrieve_documents (0.8s)
│   ├── embedding_service.embed (0.3s)
│   └── vector_store.query (0.5s)
├── build_context (0.001s)
└── generate_answer (1.3s)
    └── LLM call (gpt-4o, tokens: 356)
```

---

## @traceable vs @tool

| Aspect | @traceable | @tool |
|--------|------------|-------|
| Purpose | Observability | Tool definition |
| Used by | Any Python function | Tool-using agents |
| Appears in traces | Yes | Yes (if called via ToolNode) |
| LLM can call | No (unless also a tool) | Yes |
| Input validation | No (raw) | Yes (Pydantic schema) |
| Ideal for | Business logic, data access, RAG | Agent tools |

Use both together:

```python
@tool
@traceable(name="crm_lookup")
def get_customer_tool(customer_id: str) -> dict:
    """Get customer data from CRM. Input: customer ID string."""
    return get_customer_data(customer_id)

@traceable  # traced but not a tool
def get_customer_data(customer_id: str) -> dict:
    response = requests.get(f"https://crm.company.com/api/customers/{customer_id}")
    return response.json()
```

---

## Common Mistakes

- **Tracing inside hot loops.** If a function is called 10,000 times in a loop, each call creates a span. Use sampling or trace only the outer function.
- **Not redacting sensitive data.** API keys, passwords, credit card numbers in trace inputs — redact them with `process_inputs`.
- **Forgetting async context.** Mixing sync and async with `@traceable` works, but ensure you `await` the traced async function. Unawaited coroutines do not produce traces.
- **Trace explosion with generators.** Generator functions produce a span per yield. For long generators, consider batching yields.
- **Not adding run_type.** Without `run_type`, traces default to "chain". Set it to "tool", "retriever", or "llm" for proper visualisation in LangSmith.

---

## Interview Takeaway

`@traceable` extends observability beyond LangGraph to every function in your system. A Lead AI Engineer should use it to instrument the full agent pipeline — RAG retrieval, business logic, database queries, API clients, and legacy service wrappers. When asked "how do you get end-to-end observability?", the answer should include `@traceable` for non-LangGraph code, context passing across service boundaries, and redaction patterns for PII.

Tracing everything is the enabler for everything else: debugging, evaluation, feedback, and A/B testing.

---

*Next in series: Prompt Versioning with LangSmith Hub — managing prompts across environments.*

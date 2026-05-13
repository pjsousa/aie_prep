# Prompt Versioning with LangSmith Hub

A prompt is code. It should be versioned, reviewed, tested, and deployed — just like any other software artifact. Yet most teams store prompts in string literals scattered across source files, changed by editing code and redeploying the entire service.

LangSmith Hub (formerly LangChain Hub) provides centralised **prompt management**: versioned, tagged, environment-specific prompts that are fetched at runtime. Change a prompt without redeploying the graph.

---

## Why Prompt Versioning

- **No redeployment.** Change a prompt in the Hub → the agent picks it up on the next invocation.
- **History.** Every prompt change is tracked. Roll back to any previous version.
- **A/B testing.** Run two prompt versions side by side (see the previous post).
- **Environment separation.** "dev-v3", "staging-v2", "prod-v1" — different prompts per environment.
- **Review workflow.** Prompts can be reviewed and approved before promoting to production.

---

## The Hub Concept

LangSmith Hub stores prompts as named, versioned objects:

```
hub/
├── prompts/
│   ├── customer-support-supervisor/
│   │   ├── v1: "You are a supervisor..."
│   │   ├── v2: "You are a supervisor with emphasis on compliance..."
│   │   └── latest: v2
│   ├── billing-specialist/
│   │   ├── v1: "Handle billing inquiries..."
│   │   └── latest: v1
│   └── refund-approval/
│       ├── v1: "Review refund requests..."
│       └── latest: v1
```

Each version has:
- The prompt template (with variables)
- Metadata (author, commit message, tags)
- Associated LangSmith run traces showing prompt usage

---

## Pushing Prompts to the Hub

### From code

```python
from langchain import hub
from langchain_core.prompts import ChatPromptTemplate

# Create a prompt
prompt = ChatPromptTemplate.from_messages([
    ("system", """You are a customer support supervisor for {company_name}.
Your role: {role_description}

Available specialists: {specialists}

Rules:
1. Always start by classifying the issue.
2. Route to the appropriate specialist.
3. If the issue spans multiple domains, coordinate between specialists.
4. Never make promises about refunds or SLA times.
5. Include required disclaimer: "{disclaimer_text}"
"""),
    ("placeholder", "{messages}"),
])

# Push to Hub
hub.push(
    "customer-support-supervisor",
    prompt,
    # Metadata
    description="Supervisor prompt for customer support agent",
    tags=["production", "supervisor", "v2"],
    commit_message="Add compliance rules and disclaimer requirement",
)
```

### From the LangSmith UI

Open Hub → Create Prompt → Paste template → Save version. The UI supports:
- Template variables (e.g., `{company_name}`)
- Version history with diffs
- Tags and metadata

---

## Pulling Prompts at Runtime

### By version

```python
# Latest version
prompt = hub.pull("customer-support-supervisor")

# Specific version
prompt = hub.pull("customer-support-supervisor", version="v1")

# Version hash (from the Hub UI)
prompt = hub.pull("customer-support-supervisor", version="4f8a2b1c")
```

### In the graph

```python
from langgraph.prebuilt import create_react_agent

SUPERVISOR_PROMPT = hub.pull("customer-support-supervisor", version=os.getenv("PROMPT_VERSION", "latest"))

supervisor = create_react_agent(
    model=ChatOpenAI(model="gpt-4o"),
    tools=[billing_tool, tech_support_tool],
    prompt=SUPERVISOR_PROMPT.invoke({
        "company_name": "ACME Corp",
        "role_description": "Route customer issues to the right specialist team",
        "specialists": "billing, tech_support, account_management",
        "disclaimer_text": "This is an automated response from ACME Corp support.",
    }),
)
```

### Environment-based version selection

```python
import os

PROMPT_VERSIONS = {
    "development": "customer-support-supervisor:dev-latest",
    "staging": "customer-support-supervisor:staging-v3",
    "production": "customer-support-supervisor:prod-v5",
}

env = os.getenv("DEPLOY_ENV", "development")
prompt_ref = PROMPT_VERSIONS[env]
prompt = hub.pull(prompt_ref)
```

---

## Version Tagging Strategy

### Use tags for environment stages

```python
hub.push(
    "customer-support-supervisor",
    prompt_v2,
    tags=["dev"],
    commit_message="Initial dev version",
)

hub.push(
    "customer-support-supervisor",
    prompt_v2,
    tags=["staging"],
    commit_message="Promoted to staging after review",
)

hub.push(
    "customer-support-supervisor",
    prompt_v2,
    tags=["production"],
    commit_message="Promoted to production after A/B test",
)
```

### Use tags for experiment tracking

```python
hub.push(
    "customer-support-supervisor",
    prompt_experiment,
    tags=["experiment:concise-vs-verbose", "ab-test-20240501"],
)
```

---

## Prompt Testing with Hub and Eval

Combine Hub versioning with evaluation datasets to test prompt changes:

```python
def evaluate_prompt_version(prompt_version: str):
    prompt = hub.pull("customer-support-supervisor", version=prompt_version)

    def agent_fn(inputs):
        filled_prompt = prompt.invoke({
            "company_name": "ACME Corp",
            "role_description": "Support supervisor",
            "specialists": "billing, tech_support",
            "disclaimer_text": "Automated response.",
            "messages": inputs["messages"],
        })
        result = llm.invoke(filled_prompt)
        return {"response": result.content}

    results = evaluate(
        agent_fn,
        data="supervisor-eval-dataset",
        evaluators=[compliance_evaluator, routing_accuracy_evaluator],
        experiment_prefix=f"prompt-{prompt_version}",
    )
    return results.summary()

# Test all candidate versions
for version in ["v1", "v2", "v3"]:
    summary = evaluate_prompt_version(version)
    print(f"{version}: compliance={summary['compliance']['mean']:.2%}")
```

---

## Prompt Diffs

The Hub shows diffs between prompt versions:

```python
# Get version history
history = hub.list_versions("customer-support-supervisor")
for h in history:
    print(f"{h['version']}: {h['commit_message']} (by {h['author']})")
```

The UI shows side-by-side diffs of prompt templates, making code reviews possible for prompt changes.

---

## Production Workflow

### 1. Development

```python
# In dev environment
prompt = ChatPromptTemplate.from_messages([...])
hub.push("customer-support-supervisor", prompt, tags=["dev"])
```

### 2. Review

```python
# Reviewer pulls the prompt
dev_prompt = hub.pull("customer-support-supervisor", tags=["dev"])
# Review in LangSmith UI → approve → promote to staging
hub.promote("customer-support-supervisor", from_tag="dev", to_tag="staging")
```

### 3. Staging eval

```python
# CI runs evaluation on staging prompt
staging_prompt = hub.pull("customer-support-supervisor", tags=["staging"])
results = run_evaluation(staging_prompt)
assert results["compliance"]["mean"] > 0.95
```

### 4. Production rollout

```python
# Manual approval to promote to production
hub.promote("customer-support-supervisor", from_tag="staging", to_tag="production")
```

### 5. Rollback

```python
# If issues detected, roll back to previous production version
hub.promote("customer-support-supervisor", from_tag="production-v4", to_tag="production")
# or in app:
prompt = hub.pull("customer-support-supervisor", version="prod-v4")
```

---

## Prompt Templates with Pydantic Validation

Validate that prompt variables are provided correctly:

```python
from pydantic import BaseModel, Field
from langchain_core.prompts import ChatPromptTemplate

class SupervisorPromptInput(BaseModel):
    company_name: str = Field(min_length=1, max_length=100)
    role_description: str
    specialists: str
    disclaimer_text: str = Field(default="This is an automated response.")
    tone: str = Field(default="professional", pattern="^(professional|friendly|urgent)$")

prompt = ChatPromptTemplate.from_messages([
    ("system", PromptTemplate(
        template="""You are a {tone} support supervisor for {company_name}. ...""",
        input_variables=["company_name", "role_description", "specialists", "disclaimer_text", "tone"],
    )),
    ("placeholder", "{messages}"),
])

# Validate input schema
prompt = prompt.with_input_schema(SupervisorPromptInput)
hub.push("customer-support-supervisor", prompt, tags=["production"])
```

---

## Common Mistakes

- **Hardcoding prompt values.** Template variables should come from environment config, not be baked into the prompt string stored in the Hub.
- **Not versioning prompts for different agents.** Each agent (supervisor, billing, tech) should have its own prompt in the Hub, not one monolithic prompt.
- **Changing production prompts without eval.** Every prompt change should pass evaluation before reaching production. Use tags to gate promotion.
- **Storing secrets in prompts.** Prompts are not encrypted. API keys, passwords, or internal URLs do not belong in Hub prompts.
- **Ignoring prompt drift.** Over time, prompts accumulate changes that shift behaviour. Review the full prompt periodically, not just the diffs.

---

## Interview Takeaway

Prompt versioning with LangSmith Hub treats prompts as deployable artifacts. A Lead AI Engineer should set up a promotion pipeline (dev → staging → production), test each version against an evaluation dataset, and ensure prompts are fetched at runtime rather than hardcoded. When asked "how do you manage prompt changes across environments?", the answer should describe the Hub workflow: push with tags, pull by environment, evaluate before promoting, and rollback with a tag change.

Prompts are the most frequently changed part of an agent system. Manage them with the same rigour as code.

---

*Next in series: Customer Support Ticket Agent — complete LangGraph + LangSmith production system showcase.*

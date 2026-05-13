# Agent Memory Patterns: Buffer, Summarization, RAG

**Series:** Agent Architecture & Design Patterns  
**Reading time:** ~5 min  
**Target:** Lead AI Engineer — FTSE 100 Hyper-automation

---

A toy agent forgets everything after each turn. A production agent remembers. But "memory" in an agent system isn't a single thing — it's a spectrum of strategies, each with different tradeoffs between fidelity, cost, latency, and context window usage.

The three fundamental patterns are **buffer memory** (keep recent turns), **summarization memory** (compress older context), and **RAG memory** (retrieve relevant context on demand). A production agent typically uses all three.

## The Problem: Context Windows Are Finite

GPT-4o has a 128K token context window. Claude 3.5 Sonnet has 200K. That sounds like a lot — until your agent has been running for 50 turns, with tool results, retrieved documents, and user messages accumulating in every cycle.

| Turn | Messages | Approx. Tokens |
|------|----------|---------------|
| 1 | User + system + response | 2,000 |
| 5 | History + 5 tool calls | 8,000 |
| 20 | Full conversation | 30,000 |
| 50 | Full conversation + docs | 80,000+ |

At 80K tokens, you're paying $0.50+ per LLM call (GPT-4o), latency is degrading, and the model's recall of early context is unreliable. Memory management isn't optional — it's a cost and quality imperative.

---

## Pattern 1: Buffer Memory (Sliding Window)

The simplest approach: keep the most recent N turns, discard everything older.

```python
from collections import deque

class BufferMemory:
    def __init__(self, max_turns: int = 10):
        self.messages = deque(maxlen=max_turns * 2)  # *2 for user+assistant pairs

    def add_message(self, msg: dict):
        self.messages.append(msg)

    def get_context(self) -> list[dict]:
        return list(self.messages)

    def trim_to(self, max_tokens: int) -> list[dict]:
        """Drop oldest messages until under token budget."""
        merged = list(self.messages)
        while count_tokens(merged) > max_tokens and len(merged) > 2:
            merged.pop(0)  # drop oldest
        return merged
```

**Pros:** Trivial to implement, zero latency, predictable token usage.  
**Cons:** Forgets everything outside the window. A customer mentioning their account number in turn 3 won't be remembered in turn 15.

**When to use:** Short sessions (<10 turns), simple Q&A agents, as a fallback when other memory systems fail.

---

## Pattern 2: Summarization Memory (Compression)

Instead of dropping old messages, summarize them into a compressed representation.

```python
class SummarizationMemory:
    def __init__(self, llm, max_turns_before_summary: int = 8):
        self.llm = llm
        self.max_turns = max_turns_before_summary
        self.recent = []       # Full fidelity (sliding window)
        self.summary = ""      # Compressed history

    async def add_and_compress(self, user_msg: dict, assistant_msg: dict):
        self.recent.append(user_msg)
        self.recent.append(assistant_msg)

        if len(self.recent) >= self.max_turns * 2:
            await self._summarize()

    async def _summarize(self):
        conversation_text = format_messages(self.recent)
        new_summary = await self.llm.invoke(
            f"Summarize this conversation, preserving: user identity, key facts, "
            f"decisions made, unresolved issues. Previous summary: {self.summary}\n\n"
            f"New conversation:\n{conversation_text}"
        )
        self.summary = new_summary
        self.recent.clear()

    def get_context(self) -> str:
        if self.summary:
            return f"[Previous conversation summary]: {self.summary}\n\n" + \
                   format_messages(self.recent[-4:])  # only last 2 turns fully
        return format_messages(self.recent)
```

**Pros:** Preserves key information indefinitely. Much more token-efficient than keeping raw history.  
**Cons:** Lossy compression — details are inevitably lost. Summarization adds latency and cost. Summary quality degrades over many summarization cycles (summarizing a summary).

**When to use:** Medium-length sessions (10-50 turns), customer support conversations, task-oriented agents that track state across turns.

---

## Pattern 3: RAG Memory (Retrieval-Augmented)

Store message embeddings in a vector database. Retrieve only the most relevant messages for each new turn.

```python
from openai import OpenAI
import numpy as np

class RAGMemory:
    def __init__(self, embedding_model: str = "text-embedding-3-small"):
        self.client = OpenAI()
        self.embedding_model = embedding_model
        self.vectors: list[tuple[str, list[float]]] = []  # (content, embedding)

    async def store(self, content: str):
        embedding = (await self.client.embeddings.create(
            model=self.embedding_model,
            input=content
        )).data[0].embedding
        self.vectors.append((content, embedding))

    async def retrieve(self, query: str, top_k: int = 5) -> list[str]:
        query_emb = (await self.client.embeddings.create(
            model=self.embedding_model,
            input=query
        )).data[0].embedding

        similarities = [
            (content, cosine_similarity(query_emb, vec))
            for content, vec in self.vectors
        ]
        similarities.sort(key=lambda x: x[1], reverse=True)
        return [content for content, _ in similarities[:top_k]]

    async def get_context(self, query: str) -> str:
        relevant = await self.retrieve(query)
        return "\n\n".join(f"[Previous context]: {r}" for r in relevant)
```

**Pros:** Retrieves *specific* relevant information, even from hundreds of turns ago. Scalable to arbitrarily long sessions. Embedding models are cheap and fast.  
**Cons:** Requires vector infrastructure (can use in-memory for small scale). Retrieval quality depends on embedding quality. May miss relevant context if the embedding doesn't capture the right semantics.

**When to use:** Long sessions (50+ turns), knowledge-intensive tasks, systems where specific facts from early conversation matter later.

---

## The Hybrid Pattern (Production Default)

A production agent doesn't pick one memory pattern — it composes all three:

```
Memory Layer ┌─────────────────────────────────────────────┐
             │  SYSTEM PROMPT (static)                     │
             ├─────────────────────────────────────────────┤
             │  SUMMARIZED HISTORY (compressed)            │
             │  "User is Jane from Acme Corp, enterprise   │
             │   plan. Issue: billing discrepancy on       │
             │   invoice #INV-4421."                       │
             ├─────────────────────────────────────────────┤
             │  RAG CONTEXT (retrieved)                    │
             │  "User mentioned ticket #TK-1001 on turn 3" │
             │  "User's account was flagged for review"    │
             ├─────────────────────────────────────────────┤
             │  RECENT BUFFER (last 3 turns, full fidelity)│
             │  Turn 12: user asks about refund policy     │
             │  Turn 13: agent explained 30-day window     │
             │  Turn 14: user asks to proceed              │
             └─────────────────────────────────────────────┘
```

```python
class HybridMemory:
    def __init__(self, llm):
        self.buffer = BufferMemory(max_turns=6)       # last 3 exchanges
        self.summarizer = SummarizationMemory(llm, max_turns_before_summary=10)
        self.rag = RAGMemory()

    async def add_turn(self, user_msg: dict, assistant_msg: dict):
        await self.summarizer.add_and_compress(user_msg, assistant_msg)
        await self.rag.store(format_turn(user_msg, assistant_msg))
        self.buffer.add_message(user_msg)
        self.buffer.add_message(assistant_msg)

    async def build_prompt(self, user_query: str) -> list[dict]:
        system = "You are a customer support agent..."
        summary = self.summarizer.get_context()
        rag_context = await self.rag.get_context(user_query)
        recent = self.buffer.get_context()

        return [
            {"role": "system", "content": system},
            {"role": "system", "content": f"Session summary: {summary}"},
            {"role": "system", "content": f"Relevant history: {rag_context}"},
            *recent,
            {"role": "user", "content": user_query}
        ]
```

## Memory Tradeoff Matrix

| Pattern | Fidelity | Token Cost | Latency | Scalability | Complexity |
|---------|----------|------------|---------|-------------|------------|
| Buffer | Recent only | Low | None | Perfect | Trivial |
| Summarization | Compressed | Medium | Medium (per summary) | Good | Low |
| RAG | Retrieved | Low + embedding cost | Low | Perfect | Medium |
| Hybrid | Best effort | Medium | Low-Medium | Good | High |

## The Interview Takeaway

Memory is what separates demo agents from production agents. A Lead should articulate the three patterns and their composition:

> *"No single memory strategy works for production. I use a hybrid: a sliding buffer for the last 3 turns so the model has full-fidelity recent context, summarization to compress everything before that into a session summary, and RAG to retrieve specific facts from any point in the conversation. The buffer handles immediacy, the summary provides narrative continuity, and RAG provides recall. This keeps context windows manageable — typically under 10K tokens for a 50-turn conversation — while maintaining high information density."*

The follow-up is always about cost: RAG embedding calls are cheap ($0.0001 per query), summarization is expensive (a full LLM call every 10 turns), and buffer is free. Your hybrid strategy should acknowledge these economics.

---

**Next in series:** *Structured Output: Making LLMs Behave with Typed Schemas*

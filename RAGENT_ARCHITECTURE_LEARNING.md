# RAGent Engineering Instructor — Component 1: Overall Architecture

## Learning Goal

Understand RAGent as a complete system before studying individual algorithms.

By the end of this component, you should be able to explain:

1. The purpose of RAGent.
2. The difference between document ingestion and question answering.
3. Which components perform retrieval and which components generate text.
4. How the Flutter, FastAPI, agent, RAG graph and storage layers connect.
5. How `thread_id` isolates each chat.
6. Why RAGent uses two separate LangGraphs.

## 1. Purpose

RAGent is a document-grounded conversational system.

Its purpose is to answer questions about **private documents uploaded to a specific chat**, instead of relying only on a language model’s training data.

The system has two main workflows:

1. **Upload and index a document**
2. **Ask a question and retrieve evidence**

These workflows meet in the RAG evidence and agent layers.

---

# 2. Conceptual Architecture

```mermaid
flowchart LR
    User["User"]
    Flutter["Flutter frontend"]
    FastAPI["FastAPI backend"]
    Agent["LangGraph chat agent"]
    Tools["Agent tools"]
    RAG["RAG service"]
    Ingest["Ingestion pipeline"]
    Vector["ChromaDB"]
    BM25["BM25 index"]
    SQLite["SQLite"]
    Groq["Groq models"]
    Tavily["Tavily"]

    User --> Flutter
    Flutter -->|HTTP / SSE| FastAPI
    FastAPI --> Agent
    Agent --> Tools
    Tools --> RAG
    RAG --> Ingest
    RAG --> Vector
    RAG --> BM25
    RAG --> SQLite
    Agent --> Groq
    Tools --> Tavily
```

## Responsibility of each layer

| Layer | Responsibility | Does not own |
|---|---|---|
| Flutter | Rendering and user interaction | Document indexing logic |
| FastAPI | HTTP, uploads, streaming, chat orchestration | RAG algorithms |
| Agent | Choosing tools and generating the final response | Vector and BM25 algorithms |
| RAG service | Public document operations | HTTP concerns |
| RAG graph | Retrieval transformations and routing | Tool-selection decisions |
| Storage | Persisting text, vectors and metadata | User interface concerns |

---

# 3. Actual Repository Structure

The most important backend modules are:

- [app.py](/D:/vs%20code/RAGent/src/ragent/app.py) — FastAPI HTTP API and SSE streaming.
- [agent.py](/D:/vs%20code/RAGent/src/ragent/agent.py) — Groq chat agent.
- [tool.py](/D:/vs%20code/RAGent/src/ragent/tool.py) — Calculator, memory, document search and web search.
- [database.py](/D:/vs%20code/RAGent/src/ragent/database.py) — Conversations, messages and document metadata.
- [rag/service.py](/D:/vs%20code/RAGent/src/ragent/rag/service.py) — Public RAG facade.
- [rag/graph/builder.py](/D:/vs%20code/RAGent/src/ragent/rag/graph/builder.py) — RAG LangGraph.
- [rag/graph/nodes.py](/D:/vs%20code/RAGent/src/ragent/rag/graph/nodes.py) — RAG graph operations.
- [rag/ingestion/pipeline.py](/D:/vs%20code/RAGent/src/ragent/rag/ingestion/pipeline.py) — Document preparation.
- [rag/storage/](/D:/vs%20code/RAGent/src/ragent/rag/storage/) — SQLite, ChromaDB and BM25 access.
- [frontend/lib/](/D:/vs%20code/RAGent/frontend/lib/) — Flutter UI and API client.

## Separation in the source

The separation is visible in imports:

- [app.py](/D:/vs%20code/RAGent/src/ragent/app.py) imports `agent.py`, `database.py`, and the public `rag` package.
- [tool.py](/D:/vs%20code/RAGent/src/ragent/tool.py) imports `database.py` and `retrieve_from_rag`.
- [rag/service.py](/D:/vs%20code/RAGent/src/ragent/rag/service.py) imports ingestion, graph and storage modules.
- RAG modules do not know about FastAPI or Flutter.

This separation makes the system easier to test and rebuild independently:

```text
HTTP -> agent -> tool -> RAG -> storage
```

Each arrow represents a specific boundary, not a circular dependency.

---

# 4. Workflow A: Document Upload

```mermaid
flowchart LR
    Flutter["Flutter"]
    API["POST /upload"]
    Save["Save file"]
    Service["add_document_to_rag"]
    Prepare["prepare"]
    Extract["Extract text"]
    Parents["Create parents"]
    Children["Create child chunks"]
    Embed["Generate embeddings"]
    Chroma["Store vectors"]
    SQLite["Store text and metadata"]

    Flutter --> API
    API --> Save
    Save --> Service
    Service --> Prepare
    Prepare --> Extract
    Extract --> Parents
    Parents --> Children
    Children --> Embed
    Embed --> Chroma
    Embed --> SQLite
```

The actual sequence is implemented in [app.py](/D:/vs%20code/RAGent/src/ragent/app.py):

```text
upload_document
  -> _ingest_upload
  -> add_document_to_rag
  -> pipeline.prepare
  -> vector_store.upsert
  -> docstore.activate
```

## Important data transformation

```text
PDF/TXT file
  -> pages
  -> parent sections
  -> child chunks
  -> embeddings
  -> searchable records
```

A 10-page PDF might become:

- 8 parent sections
- 45 child chunks
- 45 vectors in ChromaDB
- 45 chunk rows in SQLite
- 45 entries in the temporary BM25 index

## Inputs and outputs

| Stage | Input | Output |
|---|---|---|
| HTTP upload | Multipart file plus `thread_id` | Bytes and chat ID |
| File ingestion | Stored file path | `Prepared` object |
| Page loading | PDF or TXT | `Page` objects |
| Parent creation | Pages | `ParentChunk` objects |
| Child chunking | Parent sections | `ChildChunk` objects |
| Embedding | Child text | Numeric vectors |
| Storage | Prepared parents, children and vectors | Searchable records |

---

# 5. Workflow B: Asking a Question

```mermaid
flowchart LR
    Flutter["Flutter"]
    API["POST /chat/stream"]
    Agent["Chat agent"]
    Groq["Groq chat model"]
    Tool["search_documents"]
    RAG["RAG LangGraph"]
    Evidence["Evidence pack"]
    Stream["SSE text tokens"]

    Flutter --> API
    API --> Agent
    Agent --> Groq
    Groq -->|"tool call"| Tool
    Tool --> RAG
    RAG --> Evidence
    Evidence --> Agent
    Agent --> Groq
    Groq --> Stream
    Stream --> Flutter
```

The key entry is [chat_stream](/D:/vs%20code/RAGent/src/ragent/app.py):

```python
answer = ""
for chunk, metadata in agent.stream(...):
    if should_stream_chunk(chunk, metadata):
        token = extract_text_from_chunk(chunk)
```

This means the frontend receives only text generated by the chatbot node.

It does not receive:

- RAG graph progress
- Query rewriting
- Retrieval scores
- Tool-call JSON
- Intermediate utility-model results

## What the frontend actually receives

The backend emits server-sent events:

```text
data: {"token":"The "}

data: {"token":"leave policy "}

data: {"done":true}
```

The implementation accumulates the tokens and saves the complete answer to SQLite.

---

# 6. Thread-Based Isolation

Every chat has a `thread_id`, generated by Flutter:

```dart
activeThreadId = _uuid.v4();
```

That ID controls:

- Documents
- SQLite chat messages
- Document chunks
- BM25 indexes
- LangGraph checkpoints
- Saved memories
- ChromaDB retrieval filters

For example, Chroma searches always include `thread_id`:

```python
thread_id
```

This means a search in Chat A cannot return a vector indexed under Chat B.

## Example

```text
Chat 111:
  policy.pdf
  salary.pdf

Chat 222:
  employee_handbook.pdf
```

A query from Chat 111 uses the filter:

```python
{"thread_id": "111"}
```

A query from Chat 222 uses:

```python
{"thread_id": "222"}
```

---

# 7. The Two LangGraph Systems

RAGent uses **two separate LangGraph graphs**.

## 7.1 Chat agent graph

Implemented in [agent.py](/D:/vs%20code/RAGent/src/ragent/agent.py).

```mermaid
flowchart LR
    Start["START"] --> Chatbot["chatbot"]
    Chatbot -->|tool call| Tools["ToolNode"]
    Chatbot -->|text| End["END"]
    Tools --> Chatbot
```

Its job is conversation and tool selection.

It decides whether to:

- Answer normally.
- Use the calculator.
- Save or recall memory.
- Search uploaded documents.
- Search the web.

## 7.2 RAG retrieval graph

Implemented in [rag/graph/builder.py](/D:/vs%20code/RAGent/src/ragent/rag/graph/builder.py).

```mermaid
flowchart LR
    Understand["Understand"]
    Rewrite["Rewrite"]
    Decompose["Decompose"]
    Retrieve["Retrieve"]
    Fuse["Fuse"]
    Rerank["Rerank"]
    Check["Check evidence"]
    Expand["Expand"]
    Compress["Compress"]

    Understand --> Rewrite
    Rewrite --> Decompose
    Decompose --> Retrieve
    Retrieve --> Fuse
    Fuse --> Rerank
    Rerank --> Check
    Check --> Expand
    Expand --> Compress
```

Its job is retrieving and refining document evidence.

The chat agent calls this RAG graph internally through `search_documents`.

## Important distinction

| Graph | Main decision |
|---|---|
| Chat graph | Should I answer directly or call a tool? |
| RAG graph | How should I find and refine document evidence? |

---

# 8. Complete Request Path

For a document question, the complete call sequence is:

```text
ChatScreen
  -> ChatApiService.streamChat
  -> POST /chat/stream
  -> run_chat
  -> LangGraph agent
  -> chatbot node
  -> Groq model
  -> search_documents
  -> retrieve_from_rag
  -> builder.run_graph
  -> RAG nodes
  -> EvidencePack.render
  -> chatbot node
  -> Groq model
  -> SSE token streaming
  -> Flutter UI
```

## Practical example

The user asks:

```text
How many leave days are listed?
```

The likely sequence is:

```text
Flutter sends chat request
  -> FastAPI saves the user message
  -> Agent asks Groq what to do
  -> Groq calls search_documents
  -> RAG graph analyzes and retrieves the question
  -> EvidencePack is returned
  -> Agent asks Groq for the final answer
  -> Groq returns a source-grounded response as SSE tokens
```

---

# 9. Core Implementation Idea

RAGent is not simply:

```text
Question -> LLM -> Answer
```

The actual conceptual flow is:

```text
Question
  -> routing and transformation
  -> candidate retrieval
  -> ranked evidence
  -> evidence validation
  -> context expansion
  -> context compression
  -> source-grounded answer
```

## Language model responsibilities

The language model is responsible for:

- Choosing whether to call tools.
- Producing utility-model structured decisions.
- Writing the final prose.

It is not responsible for directly searching the database or implementing retrieval algorithms.

## Code-level responsibilities

| Responsibility | Implementation |
|---|---|
| HTTP request handling | `app.py` |
| Tool selection | `agent.py` plus Groq tool binding |
| Tool execution | `tool.py` |
| Document indexing | `rag/ingestion/` |
| Vector storage | `rag/storage/vector_store.py` |
| Keyword retrieval | `rag/storage/bm25_index.py` |
| RAG routing | `rag/graph/builder.py` |
| RAG transformations | `rag/graph/nodes.py` |
| Answer evidence | `rag/models.py` |

---

# 10. Debugging View

Useful logs include:

```text
llm call model=<model> tool_calls=1
retrieval mode=hybrid
rerank <count> candidates
rag path: understand_query(...) > retrieve_documents(...) > ...
```

These indicate that:

- The agent reached a tool.
- The RAG retrieval pipeline ran.
- Reranking processed candidates.
- The RAG graph followed a specific node path.

---

# 11. Current Architectural Limitations

- No authentication or authorization.
- No OCR for scanned PDFs.
- The RAG graph has no LangGraph checkpointer.
- Groq is used for chat and utility operations.
- Agent history is not trimmed.
- No direct source citation objects are attached to each answer token.
- README and guide references to Gemini do not match the current source.

These are implementation facts, not assumptions.

---

# 12. Understanding Check

Which component chooses tools and which component retrieves and ranks document evidence?

A. The RAG LangGraph chooses tools and the chat agent ranks evidence.

B. The chat agent chooses tools and the RAG LangGraph retrieves and ranks evidence.

C. FastAPI chooses tools and SQLite ranks evidence.

**Write B if you believe that is correct.**

Also answer:

1. What is the purpose of `thread_id`?
2. Where are embeddings stored?
3. Which graph manages tool selection?
4. Where does the RAG graph execute?

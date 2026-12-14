# RAGent guide

A FastAPI chat agent (LangGraph + Gemini) that answers from documents you upload.
This project merges the Phase 0 code and the single-file Phase 1-5 code into the
structure from the implementation plan.

**Read this first.** The code was tested only against hand-written stand-ins for
ChromaDB, LangGraph, LangChain, FastAPI and the models, because the build
environment could not install them. Section 4 is how you confirm it on the real
libraries. Do not treat it as verified until those steps pass.

---

## 1. Structure

```
ragent/
├── app.py              HTTP API
├── agent.py            chat agent (LangGraph + SQLite checkpointer)
├── tool.py             calculator, memory, document search, web search
├── database.py         one SQLite database: chats, memory, document store tables
├── config.py           every path, size, model name and feature flag
├── rag/
│   ├── service.py      the only door into rag/ (add, search, delete, reindex)
│   ├── embeddings.py  tokens.py  llm.py  models.py  prompts.py
│   ├── ingestion/      loaders, parents, chunker, contextualizer, metadata, pipeline
│   ├── storage/        vector_store (Chroma), docstore (SQLite), bm25_index
│   ├── retrieval/      vector, keyword, filters, fusion, mmr, hybrid,
│   │                   rerank, expand, compress, evidence
│   ├── query/          analyzer, rewrite, decompose, multi_query, hyde
│   └── graph/          state, nodes, builder

```

`app.py` and `tool.py` import only from `rag` (which re-exports `service.py`).
`eval/` and `scripts/` also use a few inner modules for maintenance.

---

## 2. Install

Run setup commands from the repository root.

```powershell
uv sync --group dev
if (!(Test-Path src\ragent\.env)) { Copy-Item .env.example src\ragent\.env }
# Add GOOGLE_API_KEY to src\ragent\.env; TAVILY_API_KEY enables web search.
```

The first upload or question downloads the embedding model and the reranker.
See the repository [README](../../README.md) for run commands.

---

## 3. Upgrading your existing project

1. Stop the server. **Back up the whole project folder.**
2. Optional but recommended: run the Phase 0 evaluation first and keep
   `eval/results.md`. This version no longer contains the old chunker, so that
   baseline cannot be measured afterwards.
3. In your existing folder, delete the old code so nothing stale is left:
   ```powershell
   Remove-Item -Recurse rag, tests
   ```
4. Copy the new files into the same folder. Keep your `data/`, `uploads/`,
   `chroma_db/` and `.env`.
5. Migrate:
   ```powershell
   python scripts/reindex.py --dry-run
   python scripts/reindex.py
   ```
   Old documents are **not searchable until this has run**. It keeps existing
   document IDs, adds the new database columns, and removes the old vector
   collection once every document has migrated.

`rag/embeddings.py` was not in the Phase 0 zip, so it is newly written here
(MiniLM through `langchain-huggingface`, normalised vectors).

If you ran the single-file `ragent_rag.py` script, upload those files again. Its
tables are not read, and its command line (`ingest`, `ask`, `list`) is replaced
by the API and the scripts.

---

## 4. Verify (in this order)

| Step | Command | Expect |
| --- | --- | --- |
| Tests | `uv run --project . --directory src/ragent pytest -q` | all tests pass |
| Models | `uv run --project . --directory src/ragent python scripts/check_gemini.py` | `OK` for the models you use |
| Eval questions | `uv run --project . --directory src/ragent python eval/run_eval.py --validate` | `all OK` |
| Evaluation | `uv run --project . --directory src/ragent python eval/run_eval.py --ablation` | one row per technique |
| Server | `uv run --project . --directory src/ragent python app.py` | `http://127.0.0.1:8080/health` returns ok |

For the evaluation, copy your two PDFs into `eval/docs/` as
`Self_concept_paper_article.pdf` and `SQE_Assignment_#_1.pdf`.

Manual check: upload a PDF, ask about it, and look in the log for
`llm call ... tool_calls=1`, `retrieval mode=hybrid`, `rag path: ...` and an answer
that names the file and page.

If a test fails on the real libraries, send the full output. Version differences
in LangGraph or ChromaDB are the most likely cause.

---

## 5. API

| Route | Input | Result |
| --- | --- | --- |
| `GET /health` | | `{"status": "ok"}` |
| `POST /chat/stream` | JSON `message`, `thread_id`, `model` | SSE: `token`, `error`, `done` |
| `POST /upload` | form `file`, `thread_id`, optional `document_type`, `department` | `success`, `message`, `document_id`, `chunks`, `replaced` |
| `GET /documents` | optional `?thread_id=` | `{"documents": [...]}` |
| `DELETE /documents/{id}` | optional `?thread_id=` | `{"success": true}` or 404 |
| `GET /conversations` | | list |
| `GET /history/{thread_id}` | | messages |
| `PATCH /conversations/{thread_id}` | JSON `title` | success or 404 |
| `DELETE /conversations/{thread_id}` | | removes messages, memory, documents and agent history |

Changes your frontend could notice:

- `GET /documents` no longer returns `file_path` or `content_hash`.
- An unreadable or empty file now returns 400 (was 500).
- The server binds to `127.0.0.1` without auto-reload. Set `HOST=0.0.0.0` to expose it.
- Model `gemini-3.1-pro` is now `gemini-3.1-pro-preview`, and `gemini-3.7-flash`
  is replaced by `gemini-3.6-flash`. An unknown name falls back to the default.

---

## 6. Data flow

**Upload**
`POST /upload` → save to `uploads/` → `add_document_to_rag` → `documents` row
(`processing`) → load pages → parent sections → semantic children → context line →
metadata → embeddings → Chroma → one SQLite transaction that stores parents and
chunks, marks the document `ready` and retires the one it replaces → delete the
old vectors and file.

**Question**
`POST /chat/stream` → agent → `search_documents(query)` (thread ID and history come
from LangGraph, not from the model) → RAG graph:

```
understand_query → [rewrite_query] → [decompose_query] → retrieve_documents
  → fuse_results → rerank_documents → check_evidence
       weak, first time → multi_query → retrieve_documents (once)
       some support     → expand_context → compress_context → evidence
       none             → UNABLE_TO_ANSWER
```

Gemini in the agent writes the answer. `generate_answer` runs only in standalone
mode (`answer_from_rag`).

**Concurrency**

- Requests for the same chat run one at a time; different chats run in parallel.
- Uploads, deletes and reindex run one at a time; searches are never blocked by them.
- A disconnecting browser does not lose the answer: it is still saved.
- These locks live in one process. Run a **single** server process (no `--workers`),
  and stop it before running `reindex.py`.

---

## 7. Settings

Set in `.env` or edit `config.py`.

| Setting | Default | Note |
| --- | --- | --- |
| `UTILITY_MODEL` | `gemini-3.5-flash-lite` | router, rewrite, decompose, paraphrase |
| `CONTEXTUAL_RETRIEVAL` | false | one LLM call per chunk at upload |
| `QUERY_INTELLIGENCE` | true | Phase 3 |
| `ENABLE_RERANK` | true | Phase 4; costs CPU time |
| `RETRIEVAL_MODE` | hybrid | `vector` or `bm25` to compare |

`MIN_SCORE`, `SUPPORT_SCORE`, `WEAK_SIMILARITY` and `WEAK_COVERAGE` are **guesses**.
Tune them with the evaluation: if answerable questions are refused, lower
`MIN_SCORE`; if unanswerable ones get answers, raise it.

Run `reindex.py` after changing chunk sizes or the embedding model.

---

## 8. Problems fixed during the merge

- Two configs, two sets of document tables and two copies of the document routes are now one.
- `POST /upload` and the search tool used the Phase 0 pipeline only; Phases 1-5 were not connected.
- The calculator used `eval`, which could be escaped to run code. It now parses arithmetic only.
- Phase 1-5 code could delete files outside `uploads/`.
- Its reindex gave every document a new ID and wiped all vectors first.
- Its evaluation could not score list-valued sources or "any page" questions.
- One of its tests called `compress.compress` on a function and would have failed.
- An existing Phase 0 database would have lacked the new columns.
- The router's and rewriter's tokens are kept out of the chat stream.
- Deleting a chat left the agent's saved history behind.
- A tool call interrupted mid-run could leave a chat permanently failing.
- The starter evaluation set had no ambiguous (follow-up) questions; five were added.

---

## 9. Known limits

- **No authentication.** Anyone who can reach the server can read and delete every chat.
- Scanned PDFs are not supported (no OCR).
- Heading detection is a heuristic. `pip install pymupdf4llm` may improve it.
- Agent history grows without trimming.
- Answer groundedness is still a manual spot check, as in the plan.

"""HTTP API. Run with: python app.py"""

import os

import certifi

os.environ["SSL_CERT_FILE"] = certifi.where()
os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()

import config  # loads .env

config.setup_logging()

import json
import logging
import queue
import threading
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage

from agent import delete_thread_history, get_agent
from database import (
    create_or_update_conversation, delete_conversation, get_chat_history, init_db,
    list_conversation, rename_conversation, save_chat_messages,
)
from rag import (
    SUPPORTED_EXTENSIONS, add_document_to_rag, cleanup_interrupted_uploads,
    delete_document, delete_thread_documents, list_thread_documents, needs_reindex,
)

logger = logging.getLogger(__name__)

# One lock per chat: two requests for the same chat never interleave their
# messages, and a chat cannot be deleted while it is still being written to.
_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
_locks_guard = threading.Lock()


def chat_lock(thread_id: str) -> threading.Lock:
    with _locks_guard:
        return _locks[thread_id]


@asynccontextmanager
async def lifespan(_app):
    init_db()
    removed = cleanup_interrupted_uploads()
    if removed:
        logger.warning("Removed %d half-finished document(s)", removed)
    old = needs_reindex()
    if old:
        logger.warning("%d document(s) are not searchable until you run: "
                       "python scripts/reindex.py", len(old))
    yield


app = FastAPI(lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
init_db()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/conversations")
def conversations():
    items = list_conversation()
    return {
        "conversations": [
            {
                "thread_id": item.thread_id,
                "title": item.title,
                "created_at": item.created_at.isoformat(),
                "updated_at": item.updated_at.isoformat(),
            }
            for item in items
        ]
    }


@app.get("/history/{thread_id}")
def history(thread_id: str):
    messages = get_chat_history(thread_id)
    return {
        "messages": [
            {"role": msg.role, "content": msg.content}
            for msg in messages
        ]
    }


@app.post("/upload")
async def upload_document(
    file: UploadFile = File(...),
    thread_id: str = Form(...),
    document_type: str = Form(""),
    department: str = Form(""),
):
    filename = Path((file.filename or "uploaded_file").replace("\\", "/")).name
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        return JSONResponse(
            {"success": False, "message": "Unsupported file type. Upload a PDF or TXT file."},
            status_code=400,
        )
    if not thread_id.strip():
        return JSONResponse({"success": False, "message": "thread_id is required."}, status_code=400)

    max_bytes = config.MAX_UPLOAD_BYTES
    chunks = bytearray()
    while len(chunks) <= max_bytes:
        block = await file.read(64 * 1024)
        if not block:
            break
        chunks.extend(block)

    if len(chunks) > max_bytes:
        max_mb = max_bytes / (1024 * 1024)
        label = f"{max_mb:g}"
        return JSONResponse(
            {"success": False, "message": f"File too large (max {label} MB)."},
            status_code=400,
        )

    stem = Path(filename).stem.replace(" ", "_")[:100] or "file"
    safe_name = stem + suffix
    return await run_in_threadpool(
        _ingest_upload, bytes(chunks), safe_name, thread_id, document_type.strip(), department.strip()
    )


def _ingest_upload(content: bytes, safe_name: str, thread_id: str,
                   document_type: str, department: str):
    """Runs in a worker thread: embedding is slow."""
    file_path = config.UPLOADS_DIR / f"{uuid.uuid4()}_{safe_name}"
    with chat_lock(thread_id):
        try:
            file_path.write_bytes(content)
            result = add_document_to_rag(str(file_path), thread_id, safe_name,
                                         document_type, department)
        except Exception as e:
            file_path.unlink(missing_ok=True)      # do not pretend it was uploaded
            logger.exception("Upload failed for %s", safe_name)
            status = 400 if isinstance(e, ValueError) else 500
            return JSONResponse({"success": False, "message": str(e)}, status_code=status)

        create_or_update_conversation(thread_id, None)
        save_chat_messages(thread_id, "system", f"Uploaded document: {safe_name}")

    message = f"Uploaded {safe_name} and created {result['chunks']} chunks."
    if result["replaced"]:
        message += " It replaced an earlier copy in this chat."
    return {"success": True, "message": message, "document_id": result["document_id"],
            "chunks": result["chunks"], "replaced": result["replaced"]}


@app.get("/documents")
def documents(thread_id: str | None = None):
    """List uploaded documents. Pass ?thread_id=... for one chat, or omit for all."""
    return {"documents": list_thread_documents(thread_id)}


@app.delete("/documents/{document_id}")
def remove_document(document_id: str, thread_id: str | None = None):
    """With ?thread_id=..., only a document of that chat can be deleted."""
    try:
        found = delete_document(document_id, thread_id)
    except Exception as e:
        logger.exception("Could not delete document %s", document_id)
        return JSONResponse({"success": False, "message": str(e)}, status_code=500)
    if not found:
        return JSONResponse({"error": "Document not found."}, status_code=404)
    return {"success": True}


@app.patch("/conversations/{thread_id}")
async def rename(thread_id: str, request: Request):
    try:
        data = await request.json()
        title = str(data.get("title") or "").strip()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body."}, status_code=400)
    if not title:
        return JSONResponse({"error": "Title is required."}, status_code=400)
    if not rename_conversation(thread_id, title):
        return JSONResponse({"error": "Conversation not found."}, status_code=404)
    return {"success": True}


@app.delete("/conversations/{thread_id}")
def delete(thread_id: str):
    with chat_lock(thread_id):
        found = delete_conversation(thread_id)
        # A cleanup problem must not block deleting the chat, but it must be visible.
        for cleanup in (delete_thread_documents, delete_thread_history):
            try:
                cleanup(thread_id)
            except Exception:
                logger.exception("%s failed for chat %s", cleanup.__name__, thread_id)
    if not found:
        return JSONResponse({"error": "Conversation not found."}, status_code=404)
    return {"success": True}


def sse_data(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def should_stream_chunk(chunk, metadata) -> bool:
    # Only the agent's own reply. The RAG graph runs inside the tool node and has
    # its own LLM calls, whose tokens must never reach the user.
    if (metadata or {}).get("langgraph_node") != "chatbot":
        return False

    # Block tool messages
    if isinstance(chunk, ToolMessage):
        return False

    # Allow only AI-generated text messages
    if not isinstance(chunk, (AIMessage, AIMessageChunk)):
        return False

    # Block valid or invalid tool calls (tool calls)
    if getattr(chunk, "tool_calls", None) or getattr(chunk, "invalid_tool_calls", None):
        return False

    # Safely check additional_kwargs for raw tool calls
    additional_kwargs = getattr(chunk, "additional_kwargs", {}) or {}
    if additional_kwargs.get("tool_calls"):
        return False

    return True


def extract_text_from_chunk(chunk) -> str:
    content = getattr(chunk, "content", "")
    if not content:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if isinstance(item.get("text"), str):
                    parts.append(item["text"])

        return "".join(parts)

    return ""


def run_chat(agent, thread_id: str, user_message: str, events: queue.Queue) -> None:
    """Runs one agent turn in its own thread, so the answer is saved and the chat
    lock released even if the browser disconnects."""
    try:
        with chat_lock(thread_id):
            create_or_update_conversation(thread_id, user_message)
            save_chat_messages(thread_id, "user", user_message)
            answer = ""
            inputs = {"messages": [HumanMessage(content=user_message)]}
            run_config = {"configurable": {"thread_id": thread_id}}
            for chunk, metadata in agent.stream(inputs, config=run_config, stream_mode="messages"):
                if not should_stream_chunk(chunk, metadata):
                    continue
                token = extract_text_from_chunk(chunk)
                if token:
                    answer += token
                    events.put({"token": token})
            if answer.strip():
                save_chat_messages(thread_id, "assistant", answer)
    except Exception as e:
        logger.exception("Chat failed for %s", thread_id)
        events.put({"error": str(e)})
    finally:
        events.put({"done": True})


@app.post("/chat/stream")
async def chat_stream(request: Request):
    try:
        data = await request.json()
        user_message = data.get("message", "")
        thread_id = str(data.get("thread_id") or "default")
        selected_model = data.get("model")
    except Exception:
        return JSONResponse({"error": "Invalid JSON body."}, status_code=400)
    if not isinstance(user_message, str) or not user_message.strip():
        return JSONResponse({"error": "Message is required."}, status_code=400)
    if selected_model is not None and not isinstance(selected_model, str):
        return JSONResponse({"error": "model must be a string."}, status_code=400)

    agent = await run_in_threadpool(get_agent, selected_model)

    def event_generator():
        events: queue.Queue = queue.Queue()
        threading.Thread(target=run_chat, args=(agent, thread_id, user_message, events),
                         daemon=True).start()
        while True:
            event = events.get()
            yield sse_data(event)
            if event.get("done"):
                return

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive",
                 "X-Accel-Buffering": "no"},
    )


if __name__ == "__main__":
    uvicorn.run(app, host=config.HOST, port=config.PORT)

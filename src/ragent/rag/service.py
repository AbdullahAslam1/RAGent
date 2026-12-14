"""The single door into the RAG system.

app.py and tool.py import only from here (through rag/__init__.py).
"""

import hashlib
import logging
import threading
import uuid
from pathlib import Path

import config
from database import init_db
from rag.graph import builder, nodes
from rag.ingestion import pipeline
from rag.models import NO_DOCUMENTS, EvidencePack, Filters
from rag.storage import bm25_index, docstore, vector_store

log = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = config.SUPPORTED_EXTENSIONS
PUBLIC_KEYS = ("document_id", "thread_id", "filename", "file_type", "document_type",
               "department", "chunk_count", "status", "uploaded_at")

# One upload, delete or reindex at a time. Searches never take this lock.
_write_lock = threading.RLock()


# --------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------
def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _to_stored_path(path: str | Path) -> str:
    """Relative to the project folder when possible, always with forward slashes."""
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(config.BASE_DIR).as_posix()
    except ValueError:
        return resolved.as_posix()


def _from_stored_path(stored: str) -> Path:
    path = Path(stored.replace("\\", "/"))
    return path if path.is_absolute() else config.BASE_DIR / path


def _remove_upload_file(stored: str) -> None:
    """Delete a saved upload only if it is inside uploads/ and nothing else uses it."""
    path = _from_stored_path(stored).resolve()
    if config.UPLOADS_DIR not in path.parents:
        return                                   # protects eval/docs and your originals
    if any(_from_stored_path(d["file_path"]).resolve() == path for d in docstore.find()):
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        log.warning("Could not delete file %s", path, exc_info=True)


# --------------------------------------------------------------------------
# Adding
# --------------------------------------------------------------------------
def add_document_to_rag(file_path: str | Path, thread_id: str,
                        original_filename: str | None = None,
                        document_type: str = "", department: str = "") -> dict:
    """Index a file, replacing an earlier copy (same name or content) in the SAME chat.

    The old version stays searchable until the new one is completely stored.
    """
    if not thread_id:
        raise ValueError("thread_id is required")
    path = Path(file_path).resolve()
    filename = original_filename or path.name
    with _write_lock:
        digest = _file_hash(path)
        old = [d for d in docstore.find(thread_id)
               if d["filename"] == filename or (digest and d["content_hash"] == digest)]
        doc = {
            "document_id": f"doc_{uuid.uuid4().hex}", "thread_id": thread_id,
            "filename": filename, "file_type": path.suffix.lower().lstrip("."),
            "content_hash": digest, "file_path": _to_stored_path(path),
            "document_type": document_type, "department": department,
        }
        docstore.add(doc)
        try:
            prepared = pipeline.prepare(doc, path)
            vector_store.upsert(prepared.children, prepared.vectors, prepared.metadatas)
            docstore.activate(doc["document_id"], prepared.parents, prepared.children,
                              replaced_ids=[d["document_id"] for d in old])
        except Exception:
            _discard(doc["document_id"])
            raise
        replaced = 0
        for previous in old:
            try:
                _remove(previous)
                replaced += 1
            except Exception:
                log.warning("New version stored, but %s could not be removed",
                            previous["document_id"], exc_info=True)
    return {"document_id": doc["document_id"], "filename": filename,
            "chunks": len(prepared.children), "replaced": replaced}


def _discard(document_id: str) -> None:
    """Throw away a half-written document without hiding the original error."""
    try:
        vector_store.delete(document_id)
    except Exception:
        log.warning("Cleanup of vectors for %s failed", document_id, exc_info=True)
    docstore.delete(document_id)


# --------------------------------------------------------------------------
# Listing and deleting
# --------------------------------------------------------------------------
def list_thread_documents(thread_id: str | None = None) -> list[dict]:
    return [{k: d[k] for k in PUBLIC_KEYS} for d in docstore.find(thread_id)
            if d["status"] != "replaced"]


def _remove(doc: dict) -> None:
    """Remove one document everywhere: vectors, rows, saved file."""
    vector_store.delete(doc["document_id"])
    vector_store.delete_legacy({"document_id": doc["document_id"]})
    if doc["status"] in ("legacy", "missing_file"):      # old chunks have no document_id
        vector_store.delete_legacy({"$and": [{"thread_id": doc["thread_id"]},
                                             {"source_file": doc["filename"]}]})
    docstore.delete(doc["document_id"])
    bm25_index.forget(doc["thread_id"])
    _remove_upload_file(doc["file_path"])


def delete_document(document_id: str, thread_id: str | None = None) -> bool:
    """False if it does not exist (or belongs to another chat, when thread_id is given)."""
    with _write_lock:
        doc = docstore.get(document_id)
        if not doc or (thread_id is not None and doc["thread_id"] != thread_id):
            return False
        _remove(doc)
        return True


def delete_thread_documents(thread_id: str) -> None:
    with _write_lock:
        for doc in docstore.find(thread_id):
            try:
                _remove(doc)
            except Exception:
                log.warning("Could not fully remove %s", doc["document_id"], exc_info=True)
        vector_store.delete_legacy({"thread_id": thread_id})


def cleanup_interrupted_uploads() -> int:
    """Call once at server start: drop documents left behind by a crash."""
    with _write_lock:
        stale = [d for d in docstore.find() if d["status"] in ("processing", "replaced")]
        for doc in stale:
            _remove(doc)
        return len(stale)


# --------------------------------------------------------------------------
# Retrieval
# --------------------------------------------------------------------------
def get_evidence(query: str, thread_id: str, k: int | None = None,
                 history: list[str] | None = None, **filters) -> EvidencePack:
    """history: earlier turns such as "user: ...".
    filters: document_id, document_type, department, page_min, page_max."""
    if not docstore.signature(thread_id):
        return _empty_pack(query)                 # nothing to search: spend no LLM calls
    return nodes.build_pack(builder.run_graph(query, thread_id, k, history, Filters(**filters)))


def _empty_pack(query: str) -> EvidencePack:
    trace = {"strategy": "none", "reason": "no documents", "ran": [], "queries": [query],
             "context_chars": 0, "steps": []}
    return EvidencePack([], "none", None, [query], [], trace)


def retrieve_from_rag(query: str, thread_id: str, history: list[str] | None = None) -> str:
    """What the agent's search tool returns to Gemini. Never raises."""
    try:
        if not docstore.signature(thread_id):
            if docstore.find(thread_id):
                return ("Document search failed: this chat's documents are not indexed yet. "
                        "The administrator must run scripts/reindex.py.")
            return NO_DOCUMENTS
        return get_evidence(query, thread_id, history=history).render()
    except Exception as exc:
        log.exception("Document search failed")
        return f"Document search failed: {exc}"


def answer_from_rag(query: str, thread_id: str,
                    history: list[str] | None = None) -> tuple[str, EvidencePack]:
    """Standalone mode (evaluation): the graph writes the answer itself."""
    if not docstore.signature(thread_id):
        return nodes.REFUSAL, _empty_pack(query)
    state = builder.run_graph(query, thread_id, history=history, mode="standalone")
    return state["answer"], nodes.build_pack(state)


# --------------------------------------------------------------------------
# Migration and reindex
# --------------------------------------------------------------------------
def needs_reindex() -> list[dict]:
    """Documents that exist but have no searchable chunks in the current layout."""
    old_rows = [d for d in docstore.find()
                if d["status"] in ("legacy", "failed") or (d["status"] == "ready" and not d["indexed_at"])]
    known = {_from_stored_path(d["file_path"]).resolve() for d in docstore.find()}
    untracked = {}
    for meta in vector_store.legacy_metadatas():
        raw = meta.get("file_path") or meta.get("source") or ""
        thread_id = meta.get("thread_id")
        if meta.get("document_id") or not raw or not thread_id:
            continue
        path = _from_stored_path(raw).resolve()
        if path not in known:
            untracked[(thread_id, path)] = {
                "thread_id": thread_id, "file_path": _to_stored_path(path),
                "filename": meta.get("source_file") or path.name}
    return old_rows + list(untracked.values())


def _backfill() -> int:
    """Give chunks from before document IDs a documents row."""
    created = 0
    for item in needs_reindex():
        if "document_id" in item:
            continue
        path = _from_stored_path(item["file_path"])
        document_id = f"doc_{uuid.uuid4().hex}"
        docstore.add({
            "document_id": document_id, "thread_id": item["thread_id"],
            "filename": item["filename"], "file_type": path.suffix.lower().lstrip("."),
            "content_hash": _file_hash(path) if path.exists() else "",
            "file_path": item["file_path"], "document_type": "", "department": ""},
                     status="legacy")
        created += 1
    return created


def reindex_all() -> dict:
    """Rebuild every document from its original file, keeping its document_id.

    Each document is fully prepared before anything of it is overwritten, so a file
    that cannot be read or embedded keeps its old data. Stop the server and back up first.
    """
    with _write_lock:
        init_db()
        _backfill()
        docs = [d for d in docstore.find() if d["status"] not in ("processing", "replaced")]
        summary = {"total": len(docs), "indexed": 0, "failed": 0, "missing_file": 0}
        for doc in docs:
            path = _from_stored_path(doc["file_path"])
            if not path.exists():
                log.warning("Skipped %s: file not found at %s", doc["filename"], path)
                if doc["status"] != "ready" or not doc["indexed_at"]:
                    docstore.set_status(doc["document_id"], "missing_file")
                summary["missing_file"] += 1
                continue
            try:
                digest = _file_hash(path)
                file_type = path.suffix.lower().lstrip(".")     # empty in Phase 0 rows
                prepared = pipeline.prepare(
                    {**doc, "content_hash": digest, "file_type": file_type}, path)
                stale = set(vector_store.ids_for(doc["document_id"]))
                vector_store.upsert(prepared.children, prepared.vectors, prepared.metadatas)
                vector_store.delete_ids(sorted(stale - {c.chunk_id for c in prepared.children}))
                docstore.activate(doc["document_id"], prepared.parents, prepared.children,
                                  content_hash=digest, file_type=file_type)
                summary["indexed"] += 1
            except Exception:
                log.exception("Reindex failed for %s (run again to retry)", doc["filename"])
                summary["failed"] += 1
        if not summary["failed"] and not summary["missing_file"]:
            vector_store.drop_legacy()            # everything has been migrated
        return summary

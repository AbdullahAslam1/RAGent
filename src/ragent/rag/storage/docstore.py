"""SQLite document store: documents, parent sections and child chunks.

A document is searchable only while its status is "ready". That single rule keeps
half-written and replaced documents out of both retrievers.
"""

from database import connect, now


def add(doc: dict, status: str = "processing") -> None:
    keys = ("document_id", "thread_id", "filename", "file_type", "content_hash",
            "file_path", "document_type", "department")
    with connect() as db:
        db.execute(f"INSERT INTO documents({','.join(keys)},chunk_count,status,uploaded_at) "
                   f"VALUES({','.join('?' * len(keys))},0,?,?)",
                   [doc[k] for k in keys] + [status, now()])


def _write_chunks(db, document_id: str, parents, children) -> None:
    db.execute("DELETE FROM parents WHERE document_id=?", (document_id,))   # chunks cascade
    db.executemany("INSERT INTO parents VALUES(?,?,?,?,?,?)", [
        (p.parent_id, document_id, p.section_title, p.text, p.page_start, p.page_end)
        for p in parents])
    db.executemany("INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?,?)", [
        (c.chunk_id, c.parent_id, document_id, c.text, c.context, c.embed_text,
         c.page_start, c.page_end, c.chunk_index) for c in children])


def activate(document_id: str, parents, children, replaced_ids=(), **fields) -> None:
    """In ONE transaction: store the chunks, make the document ready and retire the
    documents it replaces. A search sees the old version or the new one, never both."""
    fields = {**fields, "status": "ready", "chunk_count": len(children), "indexed_at": now()}
    with connect() as db:
        _write_chunks(db, document_id, parents, children)
        db.execute(f"UPDATE documents SET {','.join(k + '=?' for k in fields)} WHERE document_id=?",
                   [*fields.values(), document_id])
        for old in replaced_ids:
            db.execute("UPDATE documents SET status='replaced' WHERE document_id=?", (old,))


def set_status(document_id: str, status: str) -> None:
    with connect() as db:
        db.execute("UPDATE documents SET status=? WHERE document_id=?", (status, document_id))


def delete(document_id: str) -> None:
    with connect() as db:
        db.execute("DELETE FROM parents WHERE document_id=?", (document_id,))
        db.execute("DELETE FROM documents WHERE document_id=?", (document_id,))


def get(document_id: str) -> dict | None:
    with connect() as db:
        row = db.execute("SELECT * FROM documents WHERE document_id=?", (document_id,)).fetchone()
    return dict(row) if row else None


def find(thread_id: str | None = None) -> list[dict]:
    with connect() as db:
        if thread_id is None:
            rows = db.execute("SELECT * FROM documents ORDER BY uploaded_at, id").fetchall()
        else:
            rows = db.execute("SELECT * FROM documents WHERE thread_id=? ORDER BY uploaded_at, id",
                              (thread_id,)).fetchall()
    return [dict(r) for r in rows]


def get_chunk(chunk_id: str) -> dict | None:
    """Chunk -> parent -> document, for ready documents only."""
    with connect() as db:
        row = db.execute(
            "SELECT c.*, p.text AS parent_text, p.section_title, d.thread_id, d.filename "
            "FROM chunks c JOIN parents p USING(parent_id) "
            "JOIN documents d ON d.document_id = c.document_id "
            "WHERE c.chunk_id=? AND d.status='ready'", (chunk_id,)).fetchone()
    return dict(row) if row else None


def get_parent(parent_id: str) -> dict | None:
    with connect() as db:
        row = db.execute(
            "SELECT p.*, d.filename FROM parents p JOIN documents d USING(document_id) "
            "WHERE p.parent_id=? AND d.status='ready'", (parent_id,)).fetchone()
    return dict(row) if row else None


def thread_chunks(thread_id: str) -> list[dict]:
    """Every searchable chunk of one chat: the BM25 corpus."""
    with connect() as db:
        rows = db.execute(
            "SELECT c.chunk_id, c.embed_text, c.page_start, c.page_end, d.document_id, "
            "d.document_type, d.department FROM chunks c "
            "JOIN documents d ON d.document_id = c.document_id "
            "WHERE d.thread_id=? AND d.status='ready' ORDER BY c.chunk_id", (thread_id,)).fetchall()
    return [dict(r) for r in rows]


def signature(thread_id: str) -> tuple:
    """Changes whenever the searchable content of a chat changes."""
    with connect() as db:
        rows = db.execute("SELECT document_id, indexed_at FROM documents "
                          "WHERE thread_id=? AND status='ready' ORDER BY document_id",
                          (thread_id,)).fetchall()
    return tuple((r["document_id"], r["indexed_at"]) for r in rows)


def get_context(key: str) -> str | None:
    with connect() as db:
        row = db.execute("SELECT context FROM context_cache WHERE key=?", (key,)).fetchone()
    return row["context"] if row else None


def put_context(key: str, context: str) -> None:
    with connect() as db:
        db.execute("INSERT OR REPLACE INTO context_cache VALUES(?,?)", (key, context))

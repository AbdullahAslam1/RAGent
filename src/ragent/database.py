"""The one SQLite database: chats, long-term memory and the document store.

Tables and column formats match what the earlier SQLAlchemy code created, so an
existing data/chatbot_memory.db keeps working. New columns are added by init_db().
Every call opens its own connection, so it is safe to use from any thread.
"""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversation(
  id INTEGER PRIMARY KEY, thread_id TEXT NOT NULL UNIQUE, title TEXT NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chat_messages(
  id INTEGER PRIMARY KEY, thread_id TEXT NOT NULL, role TEXT NOT NULL,
  content TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS long_term_memory(
  id INTEGER PRIMARY KEY, thread_id TEXT NOT NULL, memory TEXT NOT NULL,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents(
  id INTEGER PRIMARY KEY, document_id TEXT NOT NULL UNIQUE, thread_id TEXT NOT NULL,
  filename TEXT NOT NULL, content_hash TEXT NOT NULL, file_path TEXT NOT NULL,
  chunk_count INTEGER NOT NULL, status TEXT NOT NULL, uploaded_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS parents(
  parent_id TEXT PRIMARY KEY, document_id TEXT NOT NULL, section_title TEXT NOT NULL,
  text TEXT NOT NULL, page_start INTEGER NOT NULL, page_end INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS chunks(
  chunk_id TEXT PRIMARY KEY, parent_id TEXT NOT NULL REFERENCES parents ON DELETE CASCADE,
  document_id TEXT NOT NULL, text TEXT NOT NULL, context TEXT NOT NULL,
  embed_text TEXT NOT NULL, page_start INTEGER NOT NULL, page_end INTEGER NOT NULL,
  chunk_index INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS context_cache(key TEXT PRIMARY KEY, context TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_messages_thread ON chat_messages(thread_id);
CREATE INDEX IF NOT EXISTS ix_documents_thread ON documents(thread_id);
CREATE INDEX IF NOT EXISTS ix_parents_document ON parents(document_id);
CREATE INDEX IF NOT EXISTS ix_chunks_document ON chunks(document_id);
"""

# Columns added after Phase 0 (ALTER TABLE keeps existing rows).
NEW_DOCUMENT_COLUMNS = {"file_type": "TEXT NOT NULL DEFAULT ''",
                        "document_type": "TEXT NOT NULL DEFAULT ''",
                        "department": "TEXT NOT NULL DEFAULT ''",
                        "indexed_at": "TEXT NOT NULL DEFAULT ''"}


def now() -> str:
    """UTC, in the text format SQLAlchemy used for DateTime columns."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


@contextmanager
def connect():
    """One transaction: commits on success, rolls back on error, always closes."""
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        with conn:
            yield conn
    finally:
        conn.close()


def init_db() -> None:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as db:
        db.execute("PRAGMA journal_mode = WAL")        # readers do not block the writer
    with connect() as db:
        db.executescript(SCHEMA)
        have = {row["name"] for row in db.execute("PRAGMA table_info(documents)")}
        for column, definition in NEW_DOCUMENT_COLUMNS.items():
            if column not in have:
                db.execute(f"ALTER TABLE documents ADD COLUMN {column} {definition}")


def _touch(db, thread_id: str) -> None:
    db.execute("UPDATE conversation SET updated_at=? WHERE thread_id=?", (now(), thread_id))


def _record(row, dates=()) -> SimpleNamespace:
    data = dict(row)
    for key in dates:
        data[key] = datetime.fromisoformat(data[key])
    return SimpleNamespace(**data)


# --------------------------------------------------------------------------
# Conversations and messages
# --------------------------------------------------------------------------
def create_or_update_conversation(thread_id: str, first_message: str | None = None) -> None:
    text = (first_message or "").strip()
    title = (text[:40] + "..." if len(text) > 40 else text) or "New Chat"
    stamp = now()
    with connect() as db:
        db.execute("INSERT INTO conversation(thread_id,title,created_at,updated_at) "
                   "VALUES(?,?,?,?) ON CONFLICT(thread_id) DO UPDATE SET updated_at=excluded.updated_at",
                   (thread_id, title, stamp, stamp))


def save_chat_messages(thread_id: str, role: str, content: str) -> None:
    with connect() as db:
        db.execute("INSERT INTO chat_messages(thread_id,role,content,created_at) VALUES(?,?,?,?)",
                   (thread_id, role, content, now()))
        _touch(db, thread_id)


def get_chat_history(thread_id: str) -> list:
    with connect() as db:
        rows = db.execute("SELECT * FROM chat_messages WHERE thread_id=? ORDER BY created_at, id",
                          (thread_id,)).fetchall()
    return [_record(r, ("created_at",)) for r in rows]


def list_conversation() -> list:
    with connect() as db:
        rows = db.execute("SELECT * FROM conversation ORDER BY updated_at DESC, id DESC").fetchall()
    return [_record(r, ("created_at", "updated_at")) for r in rows]


def rename_conversation(thread_id: str, title: str) -> bool:
    with connect() as db:
        cursor = db.execute("UPDATE conversation SET title=?, updated_at=? WHERE thread_id=?",
                            (title.strip()[:80], now(), thread_id))
        return cursor.rowcount > 0


def delete_conversation(thread_id: str) -> bool:
    with connect() as db:
        db.execute("DELETE FROM chat_messages WHERE thread_id=?", (thread_id,))
        db.execute("DELETE FROM long_term_memory WHERE thread_id=?", (thread_id,))
        return db.execute("DELETE FROM conversation WHERE thread_id=?", (thread_id,)).rowcount > 0

def delete_documents_for_thread(thread_id: str) -> int:
    """Delete chunks, parents, and document rows belonging to a thread_id."""
    with connect() as db:
        doc_ids = [
            r["document_id"]
            for r in db.execute("SELECT document_id FROM documents WHERE thread_id=?", (thread_id,))
        ]
        if not doc_ids:
            return 0
        placeholders = ",".join("?" for _ in doc_ids)
        db.execute(f"DELETE FROM chunks WHERE document_id IN ({placeholders})", doc_ids)
        db.execute(f"DELETE FROM parents WHERE document_id IN ({placeholders})", doc_ids)
        cur = db.execute("DELETE FROM documents WHERE thread_id=?", (thread_id,))
        return cur.rowcount


# --------------------------------------------------------------------------
# Long-term memory
# --------------------------------------------------------------------------
def save_memory(thread_id: str, memory: str) -> str:
    with connect() as db:
        db.execute("INSERT INTO long_term_memory(thread_id,memory,created_at) VALUES(?,?,?)",
                   (thread_id, memory, now()))
    return "Memory saved successfully"


def search_memory(thread_id: str, query: str | None = None) -> str:
    """Memories sharing a word with the query; if none do, the most recent ones."""
    with connect() as db:
        memories = [r["memory"] for r in db.execute(
            "SELECT memory FROM long_term_memory WHERE thread_id=? "
            "ORDER BY created_at DESC, id DESC LIMIT 200", (thread_id,))]
    if not memories:
        return "No saved memory found"
    words = {w for w in (query or "").lower().split() if len(w) > 2}
    matching = [m for m in memories if words & set(m.lower().split())]
    return "\n".join(f"- {m}" for m in (matching or memories)[:20])

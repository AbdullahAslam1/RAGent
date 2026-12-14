"""Metadata filters, applied identically to vector and keyword search."""

from rag.models import Filters

EXACT = ("document_id", "document_type", "department")


def chroma_where(thread_id: str, f: Filters) -> dict:
    parts = [{"thread_id": thread_id}]
    parts += [{key: getattr(f, key)} for key in EXACT if getattr(f, key)]
    if f.page_min is not None:                 # page ranges match on overlap
        parts.append({"page_end": {"$gte": f.page_min}})
    if f.page_max is not None:
        parts.append({"page": {"$lte": f.page_max}})
    return parts[0] if len(parts) == 1 else {"$and": parts}


def matches(row: dict, f: Filters) -> bool:
    """Same rules for a document store row (used by BM25)."""
    if any(getattr(f, k) and row[k] != getattr(f, k) for k in EXACT):
        return False
    if f.page_min is not None and row["page_end"] < f.page_min:
        return False
    return f.page_max is None or row["page_start"] <= f.page_max

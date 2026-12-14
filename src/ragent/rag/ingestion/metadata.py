"""The one place chunk metadata is built (flat scalars only, as Chroma requires)."""

import config
from rag.models import ChildChunk, ParentChunk

REQUIRED = ("document_id", "chunk_id", "parent_id", "thread_id", "source",
            "file_type", "page", "page_end", "chunk_index", "content_hash",
            "embedding_model", "pipeline_version")


def validate(meta: dict) -> dict:
    missing = [k for k in REQUIRED if meta.get(k) is None or meta.get(k) == ""]
    if missing:
        raise ValueError(f"Chunk metadata is missing: {', '.join(missing)}")
    bad = [k for k, v in meta.items() if not isinstance(v, (str, int, float, bool))]
    if bad:
        raise ValueError(f"Chroma metadata must be flat scalars: {', '.join(bad)}")
    return meta


def build_metadata(doc: dict, parent: ParentChunk, child: ChildChunk) -> dict:
    return validate({
        "document_id": doc["document_id"], "chunk_id": child.chunk_id,
        "parent_id": child.parent_id, "thread_id": doc["thread_id"],
        "source": doc["filename"], "file_type": doc["file_type"],
        "document_type": doc.get("document_type") or "",
        "department": doc.get("department") or "",
        "page": child.page_start, "page_end": child.page_end,
        "section_title": parent.section_title, "chunk_index": child.chunk_index,
        "content_hash": doc["content_hash"],
        "embedding_model": config.EMBEDDING_MODEL_NAME,
        "pipeline_version": config.PIPELINE_VERSION,
    })

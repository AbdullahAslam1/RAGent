"""Is the evidence strong enough, and how confident are we?"""

import numpy as np

import config
from rag import embeddings
from rag.storage import bm25_index, vector_store


def is_weak(question: str, chunks: list[dict]) -> bool:
    """Weak only if BOTH meaning similarity and word overlap are low."""
    if not chunks:
        return True
    if "rerank_score" in chunks[0]:
        return max(c["rerank_score"] for c in chunks) < config.MIN_SCORE
    terms = set(bm25_index.tokenize(question))
    found = set().union(*(bm25_index.tokenize(c["embed_text"]) for c in chunks))
    coverage = len(terms & found) / len(terms) if terms else 0.0
    if coverage >= config.WEAK_COVERAGE:
        return False
    q = np.asarray(embeddings.embed_query(question), dtype=float)
    vectors = vector_store.get_vectors([c["chunk_id"] for c in chunks]).values()
    best = max((float(q @ np.asarray(v) / (np.linalg.norm(q) * np.linalg.norm(v) + 1e-12))
                for v in vectors), default=0.0)
    return best < config.WEAK_SIMILARITY


def confidence(chunks: list[dict]) -> tuple[str, float | None]:
    """From the top score and the number of independent supporting parents."""
    if not chunks:
        return "none", None
    if "rerank_score" not in chunks[0]:
        return "unscored", None
    top = max(c["rerank_score"] for c in chunks)
    parents = {c["parent_id"] for c in chunks if c["rerank_score"] >= config.SUPPORT_SCORE}
    strong = len(parents) >= 2 or (top >= 0.8 and parents)
    return ("high" if strong else "low"), top

"""Vector + BM25, merged with RRF."""

import logging
import time

import config
from rag.models import Filters
from rag.storage import docstore, vector_store

from . import keyword, mmr, vector
from .fusion import rrf

log = logging.getLogger(__name__)


def search(query: str, thread_id: str, k: int, filters: Filters,
           vector_query: str | None = None,
           use_mmr: bool = True) -> list[dict]:
    if config.RETRIEVAL_MODE not in ("hybrid", "vector", "bm25"):
        raise ValueError(f"Unknown RETRIEVAL_MODE: {config.RETRIEVAL_MODE}")
    start = time.perf_counter()
    lists = []
    if config.RETRIEVAL_MODE != "bm25":
        lists.append(vector.search(vector_query or query, thread_id, filters))
    if config.RETRIEVAL_MODE != "vector":
        lists.append(keyword.search(query, thread_id, filters))

    chunks = []
    for candidate in rrf(lists):
        chunk = docstore.get_chunk(candidate.chunk_id)     # ready documents only
        if chunk and chunk["thread_id"] == thread_id:
            chunks.append({**chunk, "score": candidate.score})

    top = chunks[:k]
    used_mmr = use_mmr and mmr.mmr_needed(query, top)
    if used_mmr:
        pool = chunks[:max(config.MMR_POOL, k)]
        top = mmr.mmr_select(pool, vector_store.get_vectors([c["chunk_id"] for c in pool]), k)
    log.info("retrieval mode=%s lists=%s mmr=%s %.0fms", config.RETRIEVAL_MODE,
             [len(x) for x in lists], used_mmr, (time.perf_counter() - start) * 1000)
    return top

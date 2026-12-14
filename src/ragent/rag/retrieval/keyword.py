"""Keyword (BM25) search over one chat's chunks."""

import config
from rag.models import Candidate, Filters
from rag.storage import bm25_index

from .filters import matches


def search(query: str, thread_id: str, filters: Filters) -> list[Candidate]:
    index = bm25_index.get_index(thread_id)
    terms = list(dict.fromkeys(bm25_index.tokenize(query)))
    scored = [(index.score(terms, i), row["chunk_id"])
              for i, row in enumerate(index.rows) if matches(row, filters)]
    scored = sorted((s for s in scored if s[0] > 0), key=lambda s: (-s[0], s[1]))
    return [Candidate(chunk_id, rank, score)
            for rank, (score, chunk_id) in enumerate(scored[:config.CANDIDATES], 1)]

"""Semantic (vector) search over one chat's chunks."""

from rag import embeddings
from rag.models import Candidate, Filters
from rag.storage import vector_store

import config

from .filters import chroma_where


def search(query: str, thread_id: str, filters: Filters) -> list[Candidate]:
    hits = vector_store.search(embeddings.embed_query(query),
                               chroma_where(thread_id, filters), config.CANDIDATES)
    return [Candidate(i, rank, score) for rank, (i, score) in enumerate(hits, 1)]

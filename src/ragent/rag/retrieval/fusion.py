"""Reciprocal rank fusion and de-duplication (used by Phase 2 and Phase 4)."""

import config
from rag.models import Candidate


def dedupe(candidates: list[Candidate]) -> list[Candidate]:
    """Keep the best-ranked copy of each chunk."""
    best: dict[str, Candidate] = {}
    for c in sorted(candidates, key=lambda c: c.rank):
        best.setdefault(c.chunk_id, c)
    return list(best.values())


def rrf(ranked_lists: list[list[Candidate]], k: int | None = None) -> list[Candidate]:
    k = config.RRF_K if k is None else k
    scores: dict[str, float] = {}
    for ranked in ranked_lists:
        for c in dedupe(ranked):
            scores[c.chunk_id] = scores.get(c.chunk_id, 0.0) + 1 / (k + c.rank)
    ordered = sorted(scores.items(), key=lambda item: -item[1])
    return [Candidate(i, rank, s) for rank, (i, s) in enumerate(ordered, 1)]

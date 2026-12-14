"""Maximal marginal relevance: diversity, only when it is useful."""

import re
from collections import Counter

import numpy as np

import config


BROAD = re.compile(r"\b(summar\w*|overview|main|key (points|findings|ideas)|overall|compare)\b", re.I)


def mmr_needed(query: str, top: list[dict]) -> bool:
    """Broad question, or one parent filling more than half of the results."""
    if not config.MMR_ENABLED or len(top) < 2:
        return False
    crowded = Counter(c["parent_id"] for c in top).most_common(1)[0][1] > len(top) / 2
    return crowded or bool(BROAD.search(query))


def mmr_select(chunks: list[dict], vectors: dict, k: int) -> list[dict]:
    """Maximal marginal relevance over the fused results (each has a 'score')."""
    pool = [c for c in chunks if c["chunk_id"] in vectors]
    if not pool:
        return chunks[:k]
    low, high = min(c["score"] for c in pool), max(c["score"] for c in pool)
    relevance = {c["chunk_id"]: (c["score"] - low) / ((high - low) or 1) for c in pool}
    unit = {}
    for c in pool:
        v = np.asarray(vectors[c["chunk_id"]], dtype=float)
        unit[c["chunk_id"]] = v / (np.linalg.norm(v) + 1e-12)
    picked: list[dict] = []

    def value(c):
        overlap = max((float(unit[c["chunk_id"]] @ unit[p["chunk_id"]]) for p in picked),
                      default=0.0)
        return (config.MMR_LAMBDA * relevance[c["chunk_id"]]
                - (1 - config.MMR_LAMBDA) * overlap)

    while pool and len(picked) < k:
        best = max(pool, key=value)
        picked.append(best)
        pool.remove(best)
    return picked

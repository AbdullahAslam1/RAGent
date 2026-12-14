"""Per-chat keyword (BM25) index, built from the document store and cached.

The cache is keyed by the chat's document signature, so an upload, delete or
reindex made by any thread (or another process) is picked up on the next search.
"""

import math
import re
import threading
from collections import Counter

import config
from rag.storage import docstore


TOKEN = re.compile(r"[^\W_]+(?:[-./][^\W_]+)*")
STOPWORDS = frozenset(
    "a an and are as at be by do does for from how in is it of on or that the this "
    "to was what when where which who why with".split())


def tokenize(text: str) -> list[str]:
    """Lowercase words and numbers. Codes like HR-204 are kept whole and in parts."""
    tokens = []
    for match in TOKEN.findall(text.lower()):
        parts = re.split(r"[-./]", match)
        tokens += [match] + (parts if len(parts) > 1 else [])
    return [t for t in tokens if t not in STOPWORDS]


class BM25Index:
    def __init__(self, rows: list[dict]):
        self.rows = rows
        self.counts = [Counter(tokenize(r["embed_text"])) for r in rows]
        self.lengths = [sum(c.values()) for c in self.counts]
        self.average = (sum(self.lengths) / len(rows)) if rows else 0
        df = Counter(term for c in self.counts for term in c)
        n = len(rows)
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def score(self, terms: list[str], i: int) -> float:
        k1, b = config.BM25_K1, config.BM25_B
        norm = k1 * (1 - b + b * self.lengths[i] / (self.average or 1))
        return sum(self.idf[t] * tf * (k1 + 1) / (tf + norm)
                   for t in terms if (tf := self.counts[i].get(t)))


_cache: dict[str, tuple[tuple, BM25Index]] = {}
_lock = threading.Lock()


def get_index(thread_id: str) -> BM25Index:
    with _lock:
        current = docstore.signature(thread_id)
        cached = _cache.get(thread_id)
        if not cached or cached[0] != current:
            _cache[thread_id] = (current, BM25Index(docstore.thread_chunks(thread_id)))
        return _cache[thread_id][1]


def forget(thread_id: str) -> None:
    with _lock:
        _cache.pop(thread_id, None)

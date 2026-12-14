"""Cross-encoder reranking (a local model on CPU)."""

import logging
import threading
import time
from functools import lru_cache

import config

log = logging.getLogger(__name__)
_lock = threading.Lock()          # one inference at a time: tokenizers are not re-entrant


@lru_cache(maxsize=1)
def _rerank_model(name: str):
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    return AutoTokenizer.from_pretrained(name), AutoModelForSequenceClassification.from_pretrained(name).eval()


def score(question: str, texts: list[str]) -> list[float]:
    """Relevance in 0..1 for each text (sigmoid of the cross-encoder logit)."""
    with _lock:
        return _score(question, texts)


def _score(question: str, texts: list[str]) -> list[float]:
    import torch
    tokenizer, model = _rerank_model(config.RERANK_MODEL)
    out: list[float] = []
    for i in range(0, len(texts), 16):
        batch = texts[i:i + 16]
        inputs = tokenizer([question] * len(batch), batch, padding=True, truncation=True,
                           max_length=512, return_tensors="pt")
        with torch.no_grad():
            out += torch.sigmoid(model(**inputs).logits[:, 0]).tolist()
    return out


def rerank(question: str, chunks: list[dict]) -> list[dict]:
    if not chunks:
        return []
    start = time.perf_counter()
    scores = score(question, [c["embed_text"] for c in chunks])
    log.info("rerank %d candidates %.0fms", len(chunks), (time.perf_counter() - start) * 1000)
    ranked = [{**c, "rerank_score": s, "score": s} for c, s in zip(chunks, scores)]
    return sorted(ranked, key=lambda c: -c["rerank_score"])

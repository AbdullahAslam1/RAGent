"""The graph's nodes. Each returns (state update, counts for the trace)."""

import functools
import time
from itertools import zip_longest

import config
from rag import llm, prompts
from rag.models import Candidate, EvidencePack
from rag.query import analyzer, decompose, hyde, rewrite
from rag.query import multi_query as multi
from rag.retrieval import compress as compressor
from rag.retrieval import evidence, hybrid, mmr
from rag.retrieval import expand as expander
from rag.retrieval import rerank as reranker
from rag.retrieval.fusion import rrf
from rag.storage import vector_store

REFUSAL = "I can't answer this from the uploaded documents."


def traced(fn):
    @functools.wraps(fn)
    def wrapper(state):
        start = time.perf_counter()
        update, counts = fn(state)
        step = {"node": fn.__name__, "ms": round((time.perf_counter() - start) * 1000), **counts}
        return {**update, "trace": [step]}
    return wrapper


@traced
def understand_query(state):
    base = {"query": state["question"], "needs_rewrite": False, "needs_decompose": False,
            "strategy": "off", "reason": "disabled"}
    if config.QUERY_INTELLIGENCE:
        d = analyzer.analyze(state["question"], state["history"])
        base.update(needs_rewrite=d.rewrite, needs_decompose=d.decompose,
                    strategy=d.strategy, reason=d.reason)
    return base, {}


@traced
def rewrite_query(state):
    query = rewrite.rewrite(state["query"], state["history"])
    changed = query != state["query"]
    # The standalone question may turn out to have several parts.
    split = state["needs_decompose"] or (changed and analyzer.analyze(query).decompose)
    return {"query": query, "needs_decompose": split,
            "ran": ["rewrite"] if changed else []}, {"changed": changed}


@traced
def decompose_query(state):
    queries = decompose.decompose(state["query"])
    return {"queries": queries, "ran": ["decompose"] if len(queries) > 1 else []}, {
        "parts": len(queries)}


def _new_part(question):
    return {"question": question, "searches": [question], "lists": [], "candidates": [],
            "chunks": [], "supported": False, "pending": True}


def _each_pending(state, step):
    return [step(p) if p["pending"] else p for p in state["parts"]]


@traced
def retrieve_documents(state):
    parts = state.get("parts") or [_new_part(q) for q in state.get("queries") or [state["query"]]]
    n = max(state["k"], config.RERANK_CANDIDATES) if config.ENABLE_RERANK else state["k"]
    ran, found = [], 0

    def step(part):
        nonlocal found
        lists = list(part["lists"])
        for text in part["searches"]:
            passage = None
            if config.ENABLE_HYDE and not state.get("retried"):
                passage = hyde.hypothetical(text)
                if passage:
                    ran.append("hyde")
            hits = hybrid.search(text, state["thread_id"], n, state["filters"],
                                 vector_query=passage, use_mmr=not config.ENABLE_RERANK)
            found += len(hits)
            lists.append(hits)
        return {**part, "lists": lists}

    parts = _each_pending({"parts": parts}, step)
    return {"parts": parts, "ran": ran}, {"candidates": found}


@traced
def fuse_results(state):
    def step(part):
        lists = part["lists"]
        if len(lists) == 1:
            return {**part, "candidates": lists[0]}
        by_id = {c["chunk_id"]: c for items in lists for c in items}
        fused = rrf([[Candidate(c["chunk_id"], i, 0) for i, c in enumerate(items, 1)]
                     for items in lists])
        return {**part, "candidates": [{**by_id[f.chunk_id], "score": f.score} for f in fused]}
    parts = _each_pending(state, step)
    return {"parts": parts}, {"candidates": sum(len(p["candidates"]) for p in parts)}


@traced
def rerank_documents(state):
    k = state["k"]

    def step(part):
        if not config.ENABLE_RERANK:
            return {**part, "chunks": part["candidates"][:k]}
        question = part["question"]
        ranked = reranker.rerank(question, part["candidates"][:max(k, config.RERANK_CANDIDATES)])
        top = ranked[:k]
        if mmr.mmr_needed(question, top):
            pool = ranked[:max(config.MMR_POOL, k)]
            top = mmr.mmr_select(pool, vector_store.get_vectors([c["chunk_id"] for c in pool]), k)
        return {**part, "chunks": top}
    parts = _each_pending(state, step)
    return {"parts": parts}, {"kept": sum(len(p["chunks"]) for p in parts)}


@traced
def check_evidence(state):
    def step(part):
        return {**part, "pending": False,
                "supported": not evidence.is_weak(part["question"], part["chunks"])}
    parts = _each_pending(state, step)
    return {"parts": parts}, {"supported": sum(p["supported"] for p in parts), "of": len(parts)}


@traced
def multi_query(state):
    """One retry, only for the unsupported parts."""
    parts, added = [], 0
    for part in state["parts"]:
        variants = [] if part["supported"] else multi.paraphrase(part["question"])
        added += len(variants)
        parts.append({**part, "searches": variants, "pending": True} if variants else part)
    return {"parts": parts, "retried": True,
            "ran": ["multi_query"] if added else []}, {"variants": added}


@traced
def expand_context(state):
    strong = [(p["question"], [c for c in p["chunks"]
                               if c.get("rerank_score", 1.0) >= config.MIN_SCORE])
              for p in state["parts"] if p["supported"]]
    blocks = expander.expand(strong)
    return {"blocks": blocks}, {"blocks": len(blocks)}


@traced
def compress_context(state):
    blocks = state["blocks"]
    compressor.compress(blocks)
    return {"blocks": blocks}, {"chars": sum(len(b.text) for b in blocks)}


def build_pack(state) -> EvidencePack:
    parts = state["parts"]
    merged = {}
    for row in zip_longest(*[p["chunks"] for p in parts]):
        for chunk in row:
            if chunk:
                merged.setdefault(chunk["chunk_id"], chunk)
    chunks = list(merged.values())[:max(state["k"], 2 * len(parts) if len(parts) > 1 else 0)]
    supported = [c for p in parts if p["supported"] for c in p["chunks"]]
    unsupported = [p["question"] for p in parts if not p["supported"]]
    level, score = evidence.confidence(supported)
    blocks = state.get("blocks", [])
    if blocks and unsupported:
        level = "partial"
    trace = {"strategy": state["strategy"], "reason": state["reason"],
             "ran": state.get("ran", []), "queries": [p["question"] for p in parts],
             "context_chars": sum(len(b.text) for b in blocks), "steps": state.get("trace", [])}
    return EvidencePack(blocks, level if blocks else "none", score, unsupported, chunks, trace)


@traced
def generate_answer(state):
    pack = build_pack(state)
    if not pack.blocks:
        return {"answer": REFUSAL}, {"refused": True}
    out = llm.ask(llm.Answer, prompts.ANSWER_PROMPT.format(sources=pack.render(),
                  question=state["question"]), model=config.UTILITY_MODEL)
    answer = out.answer if out else "No answer: check UTILITY_MODEL and the logs."
    return {"answer": answer}, {"refused": False}

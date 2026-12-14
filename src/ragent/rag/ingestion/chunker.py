"""Semantic child chunks inside one parent: split where the topic shifts."""

import re
from itertools import groupby

import numpy as np
from langchain_text_splitters import RecursiveCharacterTextSplitter

import config
from rag import tokens
from rag.models import ChildChunk, ParentChunk


SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")


def _sentences(parent: ParentChunk) -> list[tuple[int, str]]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=config.CHILD_MAX_TOKENS, chunk_overlap=0, length_function=tokens.count_tokens)
    out = []
    for page, group in groupby(parent.segments, key=lambda s: s[0]):
        text = " ".join(line for _, line in group)
        for sentence in SENTENCE_END.split(text):
            if not sentence.strip():
                continue
            if tokens.count_tokens(sentence) > config.CHILD_MAX_TOKENS:
                out += [(page, piece) for piece in splitter.split_text(sentence)]
            else:
                out.append((page, sentence.strip()))
    return out


def _distances(texts: list[str], embed) -> np.ndarray:
    """Cosine distance between each sentence and the next one."""
    v = np.asarray(embed(texts), dtype=float)
    v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-12
    return 1 - (v[:-1] * v[1:]).sum(axis=1)


def chunk_parent(parent: ParentChunk, embed) -> list[ChildChunk]:
    sentences = _sentences(parent)
    if not sentences:
        return []
    groups = [[sentences[0]]]
    if len(sentences) > 1:
        dist = _distances([s for _, s in sentences], embed)
        threshold = np.percentile(dist, config.BREAKPOINT_PERCENTILE)
        for sentence, d in zip(sentences[1:], dist):
            current = " ".join(s for _, s in groups[-1])
            size = tokens.count_tokens(current)
            too_big = tokens.count_tokens(f"{current} {sentence[1]}") > config.CHILD_MAX_TOKENS
            topic_shift = d > threshold and size >= config.CHILD_MIN_TOKENS
            if too_big or topic_shift:
                groups.append([sentence])
            else:
                groups[-1].append(sentence)

    # Merge a tiny final chunk into the previous one when it fits.
    if len(groups) > 1:
        last = " ".join(s for _, s in groups[-1])
        joined = " ".join(s for _, s in groups[-2] + groups[-1])
        if (tokens.count_tokens(last) < config.CHILD_MIN_TOKENS
                and tokens.count_tokens(joined) <= config.CHILD_MAX_TOKENS):
            tail = groups.pop()
            groups[-1] += tail

    return [ChildChunk(
        chunk_id=f"{parent.parent_id}_c{i:03d}", parent_id=parent.parent_id,
        text=" ".join(s for _, s in g), page_start=g[0][0], page_end=g[-1][0],
        chunk_index=i) for i, g in enumerate(groups)]

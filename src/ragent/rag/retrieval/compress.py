"""Keep only the sentences that answer the question (extractive by default)."""

import re

import config
from rag import llm, prompts
from rag.models import EvidenceBlock

from . import rerank


# Sentence ends, plus line breaks that start a bullet or numbered item.
SPLIT = re.compile(r"(?<=[.!?])\s+|\n(?=\s*(?:[-•*]|\d+[.)])\s)")


def _extract(questions: list[str], text: str) -> str:
    sentences = [s.strip().replace("\n", " ") for s in SPLIT.split(text) if s.strip()]
    if len(sentences) <= config.COMPRESS_TOP_SENTENCES:
        return text
    keep: set[int] = set()
    for question in questions:                 # every sub-question keeps its matches
        scores = rerank.score(question, sentences)
        best = sorted(range(len(sentences)), key=lambda i: -scores[i])
        for i in best[:config.COMPRESS_TOP_SENTENCES]:
            keep.update(j for j in (i - 1, i, i + 1) if 0 <= j < len(sentences))
    out, previous = [], -1
    for i in sorted(keep):
        if i != previous + 1:
            out.append("…")
        out.append(sentences[i])
        previous = i
    if previous != len(sentences) - 1:
        out.append("…")
    return " ".join(out)


def _verbatim(extract: str, passage: str) -> bool:
    """Accept LLM compression only if every sentence really is in the passage."""
    source = " ".join(passage.split())
    found = [" ".join(s.split()) for s in SPLIT.split(extract) if s.strip()]
    return bool(found) and all(s in source for s in found)


def compress(blocks: list[EvidenceBlock]) -> None:
    if config.COMPRESSION == "off":
        return
    for block in blocks:
        if len(block.text) < config.COMPRESS_MIN_CHARS:
            continue
        if config.COMPRESSION == "llm":
            out = llm.ask(llm.Passage, prompts.COMPRESS_PROMPT.format(
                question=" / ".join(block.questions), passage=block.text))
            if out and _verbatim(out.passage, block.text):
                block.text = out.passage.strip()
                continue
        block.text = _extract(block.questions, block.text)

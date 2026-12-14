"""Contextual retrieval: one line per child saying where it sits in the document."""

import hashlib
import logging

import config
from rag import llm, prompts, tokens
from rag.models import ChildChunk, ParentChunk
from rag.storage import docstore

log = logging.getLogger(__name__)


def _fit(context: str, text: str) -> str:
    """Trim the context line so context + text is not truncated by the embedding model."""
    words = context.split()
    while words and tokens.count_tokens(" ".join(words) + "\n" + text) > config.EMBED_MAX_TOKENS:
        words.pop()
    return " ".join(words)


def _context_lines(parent: ParentChunk, children: list[ChildChunk], filename: str) -> list[str]:
    model = config.UTILITY_MODEL
    requests = [prompts.CONTEXT_PROMPT.format(filename=filename, title=parent.section_title,
                                              parent=parent.text, chunk=c.text) for c in children]
    keys = [hashlib.sha256(f"{model}\n{r}".encode()).hexdigest() for r in requests]
    values = [docstore.get_context(k) for k in keys]
    missing = [i for i, value in enumerate(values) if value is None]
    if missing:
        try:
            replies = llm.chat_model(model).batch(
                [requests[i] for i in missing],
                config={"max_concurrency": config.CONTEXT_CONCURRENCY, "tags": ["nostream"]},
                return_exceptions=True)
        except Exception as exc:
            replies = [exc] * len(missing)
        for i, reply in zip(missing, replies):
            if isinstance(reply, Exception):
                log.warning("Context line failed for %s: %s", children[i].chunk_id, reply)
                continue
            values[i] = llm.text_of(reply)
            docstore.put_context(keys[i], values[i])
    return [v or "" for v in values]


def contextualize(parent: ParentChunk, children: list[ChildChunk], filename: str) -> None:
    """Set context and embed_text on every child. Failures fall back to the plain text."""
    lines = [""] * len(children)
    if config.CONTEXTUAL_RETRIEVAL and children:
        lines = _context_lines(parent, children, filename)
    for child, line in zip(children, lines):
        child.context = _fit(line, child.text)
        child.embed_text = f"{child.context}\n{child.text}" if child.context else child.text

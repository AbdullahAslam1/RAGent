"""Split a multi-part question into sub-questions."""

import config
from rag import llm, prompts


def decompose(question: str) -> list[str]:
    out = llm.ask(llm.Queries, prompts.DECOMPOSE_PROMPT.format(
        n=config.MAX_SUB_QUESTIONS, question=question))
    parts = [p.strip() for p in out.queries if p.strip()] if out else []
    return parts[:config.MAX_SUB_QUESTIONS] or [question]

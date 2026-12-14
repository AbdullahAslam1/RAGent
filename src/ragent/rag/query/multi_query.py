"""Paraphrases for a retry when the first pass finds weak evidence."""

import config
from rag import llm, prompts


def paraphrase(question: str) -> list[str]:
    out = llm.ask(llm.Queries, prompts.MULTI_QUERY_PROMPT.format(
        n=config.MULTI_QUERY_COUNT, question=question))
    found = [p.strip() for p in out.queries if p.strip()] if out else []
    return found[:config.MULTI_QUERY_COUNT]

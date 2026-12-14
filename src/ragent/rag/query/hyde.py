"""Experiment (off by default): search with a hypothetical answer passage."""

from rag import llm, prompts


def hypothetical(question: str) -> str | None:
    out = llm.ask(llm.Passage, prompts.HYDE_PROMPT.format(question=question))
    return (out and out.passage.strip()) or None

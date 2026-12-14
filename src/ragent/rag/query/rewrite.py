"""Turn a follow-up question into a standalone one."""

from rag import llm, prompts


def rewrite(question: str, history: str) -> str:
    out = llm.ask(llm.Question, prompts.REWRITE_PROMPT.format(history=history, question=question))
    return (out and out.question.strip()) or question

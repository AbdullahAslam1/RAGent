"""Routing: which query techniques does this question need?"""

import re
from dataclasses import dataclass

from rag import llm, prompts


REFERENCE = re.compile(
    r"\b(it|its|they|them|their|those|these|he|she|his|her)\b"
    r"|^(that|this)\b(?! (document|paper|file|report|policy))"
    r"|\b(that|this)( one)?\s*\?*$"
    r"|^(and|what about|how about)\b", re.I)
MULTI = re.compile(
    r"\?.+\?|\b(compare|comparison|versus|vs\.?|difference between|as well as|and also)\b"
    r"|\band (what|how|when|where|why|who|which)\b", re.I | re.S)


@dataclass(frozen=True)
class Decision:
    rewrite: bool
    decompose: bool
    reason: str

    @property
    def strategy(self) -> str:
        names = [n for n, on in (("rewrite", self.rewrite), ("decompose", self.decompose)) if on]
        return "+".join(names) or "simple"


def analyze(question: str, history: str = "") -> Decision:
    q = question.strip()
    words = len(q.split())
    reference = bool(history) and bool(REFERENCE.search(q))
    multi = bool(MULTI.search(q))
    unsure = (not multi and re.search(r"\band\b", q, re.I)) or (
        bool(history) and not reference and words <= 3)
    if unsure:
        route = llm.ask(llm.Route, prompts.ROUTE_PROMPT.format(history=history, question=q))
        if route:
            return Decision(reference or (bool(history) and route.ambiguous),
                            multi or route.multi_part, "classifier")
    reasons = [r for r, on in (("refers to earlier turns", reference),
                               ("several questions", multi)) if on]
    return Decision(reference, multi, ", ".join(reasons) or "self-contained")

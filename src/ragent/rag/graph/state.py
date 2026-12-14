"""State carried through the RAG graph."""

import operator
from typing import Annotated, TypedDict

from rag.models import EvidenceBlock, Filters


class Part(TypedDict):
    question: str
    searches: list[str]          # strings to retrieve with
    lists: list[list[dict]]      # one candidate list per search
    candidates: list[dict]       # after fusion
    chunks: list[dict]           # after reranking
    supported: bool
    pending: bool                # still to be (re)processed


class RagState(TypedDict, total=False):
    question: str
    thread_id: str
    history: str
    k: int
    filters: Filters
    mode: str                    # "tool" or "standalone"
    query: str
    queries: list[str]
    needs_rewrite: bool
    needs_decompose: bool
    strategy: str
    reason: str
    parts: list[Part]
    retried: bool
    blocks: list[EvidenceBlock]
    answer: str
    ran: Annotated[list[str], operator.add]
    trace: Annotated[list[dict], operator.add]

"""Data objects passed between the RAG layers."""

from dataclasses import dataclass


@dataclass
class Page:
    number: int
    text: str


@dataclass
class ParentChunk:
    parent_id: str
    section_title: str
    segments: list[tuple[int, str]]      # (page number, line)

    @property
    def text(self) -> str:
        return "\n".join(line for _, line in self.segments)

    @property
    def page_start(self) -> int:
        return self.segments[0][0]

    @property
    def page_end(self) -> int:
        return self.segments[-1][0]


@dataclass
class ChildChunk:
    chunk_id: str
    parent_id: str
    text: str
    page_start: int
    page_end: int
    chunk_index: int                     # position inside the parent
    context: str = ""
    embed_text: str = ""


@dataclass(frozen=True)
class Candidate:
    chunk_id: str
    rank: int
    score: float


@dataclass(frozen=True)
class Filters:
    """Optional filters, applied identically to vector and keyword search."""
    document_id: str | None = None
    document_type: str | None = None
    department: str | None = None
    page_min: int | None = None
    page_max: int | None = None


@dataclass
class EvidenceBlock:
    parent_id: str
    filename: str
    section_title: str
    page_start: int
    page_end: int
    text: str
    questions: list[str]                 # the (sub-)questions this supports


NO_DOCUMENTS = "NO_DOCUMENTS: nothing has been uploaded in this chat. Tell the user to upload a file."


@dataclass
class EvidencePack:
    blocks: list[EvidenceBlock]
    confidence: str                      # high | low | partial | unscored | none
    score: float | None
    unsupported: list[str]
    chunks: list[dict]                   # ranked chunks, for evaluation
    trace: dict

    def render(self) -> str:
        """The text the agent's search tool returns to Gemini."""
        if not self.blocks:
            return ("UNABLE_TO_ANSWER: the uploaded documents do not contain enough support. "
                    "Tell the user this. Do not fill the gap from web search or your own knowledge.")
        out = []
        for n, b in enumerate(self.blocks, 1):
            pages = str(b.page_start) if b.page_start == b.page_end else f"{b.page_start}-{b.page_end}"
            section = f", {b.section_title}" if b.section_title else ""
            out.append(f"[Source {n}: {b.filename}, page {pages}{section}]\n{b.text}")
        out.append(f"Confidence: {self.confidence}")
        if self.unsupported:
            out.append("Not found in the documents (say so, do not guess): "
                       + "; ".join(self.unsupported))
        return "\n\n".join(out)

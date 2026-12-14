"""Replace selected children with their parent sections, within a size budget."""

import config
from rag.models import EvidenceBlock
from rag.storage import docstore


def expand(parts: list[tuple[str, list[dict]]]) -> list[EvidenceBlock]:
    """parts: (question, ranked children). Parts take turns; children of one parent merge."""
    blocks: dict[str, EvidenceBlock] = {}
    used = 0
    depth = max((len(chunks) for _, chunks in parts), default=0)
    for rank in range(depth):
        for question, chunks in parts:
            if rank >= len(chunks):
                continue
            child = chunks[rank]
            key = child["parent_id"] if config.ENABLE_EXPAND else child["chunk_id"]
            if key in blocks:
                if question not in blocks[key].questions:
                    blocks[key].questions.append(question)
                continue
            if len(blocks) >= config.MAX_PARENTS and config.ENABLE_EXPAND:
                continue
            source = docstore.get_parent(child["parent_id"]) if config.ENABLE_EXPAND else child
            if not source:
                continue
            room = config.MAX_CONTEXT_CHARS - used
            text = source["text"]
            if len(text) > room:
                if blocks:
                    continue
                text = text[:room]
            used += len(text)
            blocks[key] = EvidenceBlock(
                child["parent_id"], source["filename"], source["section_title"] or "",
                source["page_start"], source["page_end"], text, [question])
    return list(blocks.values())

"""One parent chunk per detected section."""

import re

import config
from rag.models import Page, ParentChunk


HEADING = re.compile(
    r"^(#{1,4}\s+\S.*"                                  # markdown heading
    r"|\d+(\.\d+)*\.?\s+[A-Z][^.!?]{2,70}"              # 2.1 Leave Policy
    r"|[A-Z][A-Z0-9 &/\-]{4,60})$"                      # ALL CAPS TITLE
)


def _clean_title(line: str) -> str:
    return line.lstrip("#").strip().strip("*_ ")


def _split_long(line: str, limit: int) -> list[str]:
    pieces = []
    while len(line) > limit:
        cut = line.rfind(" ", 0, limit)
        cut = cut if cut > 0 else limit
        pieces.append(line[:cut])
        line = line[cut:].strip()
    return pieces + [line]


def build_parents(pages: list[Page], document_id: str) -> list[ParentChunk]:
    """One parent per section. Without headings this groups text up to the size cap."""
    groups: list[tuple[str, list]] = []
    title, segments, size = "", [], 0

    def flush():
        nonlocal segments, size
        if segments:
            groups.append((title, segments))
        segments, size = [], 0

    for page in pages:
        for raw in page.text.splitlines():
            line = raw.strip()
            if not line:
                continue
            if HEADING.match(line):
                if size >= config.PARENT_MIN_CHARS:   # tiny sections merge forward
                    flush()
                title = _clean_title(line)
            for piece in _split_long(line, config.PARENT_MAX_CHARS):
                if size + len(piece) > config.PARENT_MAX_CHARS:
                    flush()
                segments.append((page.number, piece))
                size += len(piece) + 1
    flush()
    return [ParentChunk(f"{document_id}_p{i:03d}", t, s) for i, (t, s) in enumerate(groups)]

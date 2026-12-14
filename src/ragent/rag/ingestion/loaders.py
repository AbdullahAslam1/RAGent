"""PDF / TXT file to page text."""

import logging
from pathlib import Path

import pymupdf

import config
from rag.models import Page


log = logging.getLogger(__name__)


def _pdf_pages(path: Path) -> list[Page]:
    if config.USE_MARKDOWN:
        try:
            import pymupdf4llm
            parts = pymupdf4llm.to_markdown(str(path), page_chunks=True)
            return [Page(i, p["text"]) for i, p in enumerate(parts, 1)]
        except ImportError:
            log.warning("pymupdf4llm not installed; falling back to plain text extraction")
        except Exception:
            log.warning("Markdown extraction failed, using plain text", exc_info=True)
    with pymupdf.open(str(path)) as doc:
        return [Page(i, page.get_text("text")) for i, page in enumerate(doc, 1)]


def load_pages(path: str | Path) -> list[Page]:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        pages = _pdf_pages(path)
    elif suffix == ".txt":
        pages = [Page(1, path.read_text(encoding="utf-8-sig", errors="replace"))]
    else:
        raise ValueError(f"Unsupported file type '{suffix}'. Only .pdf and .txt are supported.")
    if not any(p.text.strip() for p in pages):
        raise ValueError("No text could be extracted (a scanned PDF would need OCR).")
    return pages
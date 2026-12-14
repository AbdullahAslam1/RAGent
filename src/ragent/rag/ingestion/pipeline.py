"""Runs the ingestion steps in order. Nothing is stored here: the caller stores
the result, so a failure halfway leaves the database untouched."""

import logging
import time
from dataclasses import dataclass

from rag import embeddings
from rag.models import ChildChunk, ParentChunk

from .chunker import chunk_parent
from .contextualizer import contextualize
from .loaders import load_pages
from .metadata import build_metadata
from .parents import build_parents

log = logging.getLogger(__name__)


@dataclass
class Prepared:
    parents: list[ParentChunk]
    children: list[ChildChunk]
    vectors: list[list[float]]
    metadatas: list[dict]


def prepare(doc: dict, path) -> Prepared:
    """load -> parents -> children -> context -> metadata -> vectors."""
    start = time.perf_counter()
    parents = build_parents(load_pages(path), doc["document_id"])
    children, metadatas = [], []
    for number, parent in enumerate(parents, 1):
        kids = chunk_parent(parent, embeddings.embed_documents)
        contextualize(parent, kids, doc["filename"])
        children += kids
        metadatas += [build_metadata(doc, parent, c) for c in kids]
        log.info("%s: section %d/%d", doc["filename"], number, len(parents))
    if not children:
        raise ValueError("No text could be extracted from this file.")
    vectors = embeddings.embed_documents([c.embed_text for c in children])
    log.info("prepared %s: %d chunks in %.1fs", doc["filename"], len(children),
             time.perf_counter() - start)
    return Prepared(parents, children, vectors, metadatas)

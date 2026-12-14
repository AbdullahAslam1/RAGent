"""Chroma: one vector per child chunk. Vectors are computed by rag.embeddings."""

import threading

import chromadb

import config

_lock = threading.Lock()
_clients: dict[str, object] = {}


def _client():
    path = str(config.CHROMA_DIR)
    with _lock:
        if path not in _clients:
            _clients[path] = chromadb.PersistentClient(path=path)
        return _clients[path]


def _collection():
    return _client().get_or_create_collection(
        config.COLLECTION_NAME, metadata={"hnsw:space": "cosine"}, embedding_function=None)


def upsert(children, vectors, metadatas) -> None:
    for i in range(0, len(children), 100):
        batch = children[i:i + 100]
        _collection().upsert(ids=[c.chunk_id for c in batch], embeddings=vectors[i:i + 100],
                             documents=[c.text for c in batch], metadatas=metadatas[i:i + 100])


def search(vector: list[float], where: dict, n: int) -> list[tuple[str, float]]:
    """(chunk_id, cosine similarity), best first."""
    result = _collection().query(query_embeddings=[vector], n_results=n, where=where)
    return [(i, 1 - d) for i, d in zip(result["ids"][0], result["distances"][0])]


def get_vectors(ids: list[str]) -> dict:
    if not ids:
        return {}
    result = _collection().get(ids=ids, include=["embeddings"])
    return dict(zip(result["ids"], result["embeddings"]))


def ids_for(document_id: str) -> list[str]:
    return _collection().get(where={"document_id": document_id}, include=[])["ids"]


def all_ids() -> list[str]:
    return _collection().get(include=[])["ids"]


def delete(document_id: str) -> None:
    _collection().delete(where={"document_id": document_id})


def delete_ids(ids: list[str]) -> None:
    if ids:
        _collection().delete(ids=ids)


def reset() -> None:
    _collection()
    _client().delete_collection(config.COLLECTION_NAME)


# --------------------------------------------------------------------------
# The collection used before Phase 1 (read once, to migrate old uploads)
# --------------------------------------------------------------------------
def _legacy():
    try:
        return _client().get_collection(config.LEGACY_COLLECTION_NAME,
                                        embedding_function=None)
    except Exception:                      # the collection does not exist
        return None


def legacy_metadatas() -> list[dict]:
    collection = _legacy()
    return (collection.get(include=["metadatas"])["metadatas"] or []) if collection else []


def delete_legacy(where: dict) -> None:
    collection = _legacy()
    if collection:
        collection.delete(where=where)


def drop_legacy() -> None:
    if _legacy() is not None:
        _client().delete_collection(config.LEGACY_COLLECTION_NAME)

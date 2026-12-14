"""The embedding model (MiniLM, 384 dimensions), loaded once and shared.

Used by the semantic chunker, the vector store and the weak-evidence check.
"""

import threading

import config

_lock = threading.RLock()      # model loading and tokenizers are not safe to share unguarded
_model = None


class EmbeddingManager:
    def __init__(self, model_name: str, device: str = "cpu"):
        from langchain_huggingface import HuggingFaceEmbeddings
        self._model = HuggingFaceEmbeddings(
            model_name=model_name, model_kwargs={"device": device},
            encode_kwargs={"normalize_embeddings": True})

    def get_embedding_model(self):
        return self._model


def _get():
    global _model
    with _lock:
        if _model is None:
            _model = EmbeddingManager(config.EMBEDDING_MODEL_NAME,
                                      config.EMBEDDING_DEVICE).get_embedding_model()
        return _model


def embed_documents(texts: list[str]) -> list[list[float]]:
    model = _get()
    with _lock:
        return model.embed_documents(list(texts))


def embed_query(text: str) -> list[float]:
    model = _get()
    with _lock:
        return model.embed_query(text)

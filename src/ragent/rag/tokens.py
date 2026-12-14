"""Token counting with the embedding model's own tokenizer."""

import threading
from functools import lru_cache

import config

_lock = threading.Lock()


@lru_cache(maxsize=1)
def _tokenizer():
    from transformers import AutoTokenizer
    return AutoTokenizer.from_pretrained(config.EMBEDDING_MODEL_NAME)


def count_tokens(text: str) -> int:
    with _lock:
        return len(_tokenizer().encode(text, add_special_tokens=False, verbose=False))

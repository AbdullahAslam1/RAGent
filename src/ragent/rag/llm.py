"""Structured LLM calls used inside the RAG pipeline.

Every call carries the "nostream" tag so its tokens never reach the chat stream,
and every failure returns None so the caller can fall back to plain retrieval.
"""

import logging
import time
from functools import lru_cache

from langchain_groq import ChatGroq
from pydantic import BaseModel

import config

from pydantic import SecretStr

log = logging.getLogger(__name__)


class Route(BaseModel):
    ambiguous: bool
    multi_part: bool


class Question(BaseModel):
    question: str


class Queries(BaseModel):
    queries: list[str]


class Passage(BaseModel):
    passage: str


class Answer(BaseModel):
    answer: str


@lru_cache(maxsize=4)
def chat_model(model: str):
    return ChatGroq(
        model=model,
        api_key=SecretStr(config.GROQ_API_KEY),
        temperature=0,
        max_retries=1,
    )


def ask(schema: type[BaseModel], prompt: str, model: str | None = None):
    model = model or config.UTILITY_MODEL
    if not model:
        return None
    started = time.perf_counter()
    try:
        result = chat_model(model).with_structured_output(schema).invoke(
            prompt, config={"tags": ["nostream"]})
        log.info("llm call %s model=%s took=%.2fs", schema.__name__, model,
                 time.perf_counter() - started)
        return result
    except Exception as exc:
        log.warning("LLM call failed (%s): %s", schema.__name__, exc)
        return None


def text_of(message) -> str:
    """Plain text of a LangChain message."""
    content = message.content
    if isinstance(content, list):
        content = " ".join(b if isinstance(b, str) else b.get("text", "") for b in content)
    return " ".join(content.split())
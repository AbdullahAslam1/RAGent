"""Every path, model name, tunable value and feature flag of RAGent.

Modules use `import config` and read `config.NAME` at call time, so the tests and
the evaluation runner can switch a feature on or off without re-importing code.

Test/deploy overrides for the data folders:
RAGENT_DATA_DIR, RAGENT_UPLOADS_DIR, RAGENT_CHROMA_DIR.
"""

import logging
import os
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv())


def _flag(name: str, default: bool) -> bool:
    value = os.getenv(name)
    return default if value is None else value.strip().lower() in ("1", "true", "yes", "on")


# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("RAGENT_DATA_DIR", BASE_DIR / "data")).resolve()
UPLOADS_DIR = Path(os.getenv("RAGENT_UPLOADS_DIR", BASE_DIR / "uploads")).resolve()
CHROMA_DIR = Path(os.getenv("RAGENT_CHROMA_DIR", BASE_DIR / "chroma_db")).resolve()
for _folder in (DATA_DIR, UPLOADS_DIR, CHROMA_DIR):
    _folder.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "chatbot_memory.db"          # chats, memory, document store
CHECKPOINT_DB_PATH = DATA_DIR / "langgraph_checkpoints.sqlite"


def _parse_port(raw: str | None, default: int = 8080) -> int:
    try:
        port = int((raw or "").strip())
        return port if 1 <= port <= 65535 else default
    except ValueError:
        return default


# --------------------------------------------------------------------------
# Server and uploads
# --------------------------------------------------------------------------
HOST = os.getenv("HOST", "127.0.0.1")             # there is no login: think before using 0.0.0.0
PORT = _parse_port(os.getenv("PORT", "8080"))
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
SUPPORTED_EXTENSIONS = [".pdf", ".txt"]

# --------------------------------------------------------------------------
# Groq models & credentials
# --------------------------------------------------------------------------
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()

DEFAULT_MODEL = os.getenv(
    "GROQ_MODEL",
    "openai/gpt-oss-120b",
).strip()

ALLOWED_MODELS = {
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "openai/gpt-oss-safeguard-20b",
    "qwen/qwen3.8-27b",
    "allam-2-7b",
}

# Cheap, faster model for background calls (router, rewrite, context lines).
UTILITY_MODEL = os.getenv(
    "UTILITY_MODEL",
    "openai/gpt-oss-20b",
).strip()

# --------------------------------------------------------------------------
# Phase 1: ingestion
# --------------------------------------------------------------------------
EMBEDDING_MODEL_NAME = os.getenv("EMBEDDING_MODEL_NAME", "sentence-transformers/all-MiniLM-L6-v2")
EMBEDDING_DEVICE = os.getenv("EMBEDDING_DEVICE", "cpu")
COLLECTION_NAME = "ragent_chunks_v2"
LEGACY_COLLECTION_NAME = "pdf_documents"          # pre-Phase-1 vectors, read once by reindex
PIPELINE_VERSION = 1

PARENT_MAX_CHARS = 3000
PARENT_MIN_CHARS = 200
CHILD_MIN_TOKENS = 40
CHILD_MAX_TOKENS = 180                            # leaves room for the context line
EMBED_MAX_TOKENS = 250                            # MiniLM truncates at 256
BREAKPOINT_PERCENTILE = 80
USE_MARKDOWN = True                               # only if pymupdf4llm is installed
CONTEXTUAL_RETRIEVAL = _flag("CONTEXTUAL_RETRIEVAL", False)  # one LLM call per chunk
CONTEXT_CONCURRENCY = 2

# --------------------------------------------------------------------------
# Phase 2: hybrid retrieval
# --------------------------------------------------------------------------
RETRIEVAL_MODE = os.getenv("RETRIEVAL_MODE", "hybrid")       # hybrid | vector | bm25
CANDIDATES = 25
RRF_K = 60
BM25_K1 = 1.5
BM25_B = 0.75
TOP_K = 5                                         # used when reranking is off
MMR_ENABLED = True
MMR_LAMBDA = 0.7
MMR_POOL = 15

# --------------------------------------------------------------------------
# Phase 3: query intelligence
# --------------------------------------------------------------------------
QUERY_INTELLIGENCE = _flag("QUERY_INTELLIGENCE", True)
ENABLE_REWRITE = True
ENABLE_DECOMPOSE = True
ENABLE_MULTI_QUERY = True
ENABLE_HYDE = False                               # experiment
MAX_SUB_QUESTIONS = 4
MULTI_QUERY_COUNT = 3
HISTORY_TURNS = 6
WEAK_SIMILARITY = 0.35                            # provisional: tune with the eval set
WEAK_COVERAGE = 0.5

# --------------------------------------------------------------------------
# Phase 4: retrieval optimisation
# --------------------------------------------------------------------------
ENABLE_RERANK = _flag("ENABLE_RERANK", True)
RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
RERANK_CANDIDATES = 25
RERANK_KEEP = 8
ENABLE_EXPAND = True
MAX_PARENTS = 6
MAX_CONTEXT_CHARS = 12000
COMPRESSION = "extractive"                        # extractive | llm | off
COMPRESS_MIN_CHARS = 800
COMPRESS_TOP_SENTENCES = 3
MIN_SCORE = 0.1                                   # guesses: tune with the eval set
SUPPORT_SCORE = 0.5

# --------------------------------------------------------------------------
# Logging
# --------------------------------------------------------------------------
_LOGGING_CONFIGURED = False


def setup_logging() -> None:
    """Configure logging once. Safe to call from several entry points."""
    global _LOGGING_CONFIGURED
    if _LOGGING_CONFIGURED:
        return
    level = getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    for noisy in ("httpx", "httpcore", "chromadb", "urllib3", "sentence_transformers"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    _LOGGING_CONFIGURED = True
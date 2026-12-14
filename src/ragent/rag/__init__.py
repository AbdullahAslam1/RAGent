"""RAG package. Code outside rag/ imports only from here (the facade in service.py)."""

from .service import (
    SUPPORTED_EXTENSIONS,
    add_document_to_rag,
    answer_from_rag,
    cleanup_interrupted_uploads,
    delete_document,
    delete_thread_documents,
    get_evidence,
    list_thread_documents,
    needs_reindex,
    reindex_all,
    retrieve_from_rag,
)

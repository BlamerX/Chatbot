"""Zero-card local SQLite vector store adapter for QueryLab."""

from backend.vector_store.sqlite_store import (
    delete_collection,
    ensure_collection,
    get_vector_store_config,
    search_vectors,
    upsert_chunks,
)

__all__ = [
    "delete_collection",
    "ensure_collection",
    "get_vector_store_config",
    "search_vectors",
    "upsert_chunks",
]

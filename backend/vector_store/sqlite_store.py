"""Lightweight zero-card local SQLite vector store (stdlib sqlite3 + struct — zero PyTorch/RAM bloat).

Stores L2-normalized float32 embeddings as compact BLOBs alongside a collection metadata table
that locks (embedding_provider, embedding_model, dimensions) so incompatible vector spaces can
never be silently mixed in the same index.

Render Free note: ephemeral disk resets `vectors.sqlite` on spin-down/redeploy, so uploaded
documents must be re-indexed per session. `*.sqlite*` is already gitignored.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import sqlite3
import struct
from threading import Lock
import time
from typing import Any, Dict, List, Optional
from uuid import NAMESPACE_URL, uuid5

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT_DIR / ".env")

_LOCK = Lock()
_INITIALIZED_PATH: Optional[str] = None


def _db_path() -> Path:
    raw = (os.getenv("VECTOR_DB_PATH") or str(ROOT_DIR / "vectors.sqlite")).strip()
    p = Path(raw)
    return p if p.is_absolute() else (ROOT_DIR / p)


def _default_collection() -> str:
    return (os.getenv("VECTOR_COLLECTION") or "querylab_docs").strip()


def _connect() -> sqlite3.Connection:
    global _INITIALIZED_PATH
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    key = str(path.resolve())
    if _INITIALIZED_PATH != key:
        conn.executescript(
            """
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS collections (
                collection TEXT PRIMARY KEY,
                embedding_provider TEXT NOT NULL,
                embedding_model TEXT NOT NULL,
                dimensions INTEGER NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS vectors (
                id TEXT PRIMARY KEY,
                collection TEXT NOT NULL,
                chunk_id TEXT,
                source TEXT NOT NULL,
                text TEXT NOT NULL,
                doc_type TEXT NOT NULL DEFAULT 'document',
                vector BLOB NOT NULL,
                dims INTEGER NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_vectors_collection ON vectors(collection);
            CREATE TABLE IF NOT EXISTS indexed_docs (
                collection TEXT NOT NULL,
                doc_hash TEXT NOT NULL,
                source TEXT NOT NULL,
                embedding_provider TEXT NOT NULL,
                embedding_model TEXT NOT NULL,
                chunk_count INTEGER NOT NULL,
                updated_at REAL NOT NULL,
                PRIMARY KEY (collection, doc_hash)
            );
            """
        )
        conn.commit()
        _INITIALIZED_PATH = key
    return conn


def _normalize(vec: List[float]) -> List[float]:
    norm = math.sqrt(sum(float(x) * float(x) for x in vec))
    if norm <= 0.0:
        return [float(x) for x in vec]
    return [float(x) / norm for x in vec]


def _pack(vec: List[float]) -> bytes:
    return struct.pack(f"<{len(vec)}f", *vec)


def _unpack(blob: bytes, dims: int) -> tuple[float, ...]:
    return struct.unpack(f"<{dims}f", blob)


def get_vector_store_config(collection: Optional[str] = None) -> dict:
    """Return non-secret status for the local SQLite vector store."""
    col = (collection or _default_collection()).strip()
    path = _db_path()
    locked: Optional[dict] = None
    chunk_count = 0
    if path.is_file():
        with _LOCK:
            conn = _connect()
            try:
                meta = conn.execute(
                    "SELECT embedding_provider, embedding_model, dimensions, updated_at "
                    "FROM collections WHERE collection = ?",
                    (col,),
                ).fetchone()
                if meta:
                    locked = {
                        "provider": meta["embedding_provider"],
                        "model": meta["embedding_model"],
                        "dimensions": int(meta["dimensions"]),
                    }
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM vectors WHERE collection = ?", (col,)
                ).fetchone()
                chunk_count = int(row["cnt"]) if row else 0
            finally:
                conn.close()
    return {
        "provider": "sqlite_local",
        "configured": True,
        "db_path": path.name,
        "collection": col,
        "chunk_count": chunk_count,
        "locked_embedding": locked,
    }


def _check_or_lock_collection(
    conn: sqlite3.Connection,
    col: str,
    vector_size: int,
    embedding_provider: str,
    embedding_model: str,
) -> None:
    row = conn.execute(
        "SELECT embedding_provider, embedding_model, dimensions FROM collections WHERE collection = ?",
        (col,),
    ).fetchone()
    now = time.time()
    if row is None:
        conn.execute(
            "INSERT INTO collections (collection, embedding_provider, embedding_model, dimensions, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (col, embedding_provider, embedding_model, int(vector_size), now),
        )
        return
    old_dims = int(row["dimensions"])
    old_prov = row["embedding_provider"]
    old_model = row["embedding_model"]
    if old_dims != int(vector_size) or (
        embedding_provider and old_prov and old_prov != embedding_provider
    ) or (
        embedding_model and old_model and old_model != embedding_model
    ):
        raise ValueError(
            f"Vector space mismatch for collection '{col}': index is locked to "
            f"{old_prov}/{old_model} ({old_dims}d), got "
            f"{embedding_provider}/{embedding_model} ({vector_size}d). "
            "Use a separate collection name or clear the collection before switching embedding models."
        )


def ensure_collection(
    vector_size: int,
    collection: Optional[str] = None,
    *,
    embedding_provider: str = "",
    embedding_model: str = "",
) -> dict:
    """Create or verify the collection metadata locking its embedding space."""
    col = (collection or _default_collection()).strip()
    with _LOCK:
        conn = _connect()
        try:
            _check_or_lock_collection(conn, col, int(vector_size), embedding_provider, embedding_model)
            conn.commit()
        finally:
            conn.close()
    return {"collection": col, "dimensions": int(vector_size), "provider": embedding_provider, "model": embedding_model}


def upsert_chunks(
    chunks: List[Dict[str, Any]],
    vectors: List[List[float]],
    *,
    collection: Optional[str] = None,
    embedding_provider: str = "",
    embedding_model: str = "",
) -> int:
    """Upsert document chunks and normalized float32 embeddings into SQLite."""
    if not chunks:
        return 0
    if len(chunks) != len(vectors):
        raise ValueError("chunks and vectors must have the same length.")
    col = (collection or _default_collection()).strip()
    dims = len(vectors[0])
    now = time.time()

    with _LOCK:
        conn = _connect()
        try:
            _check_or_lock_collection(conn, col, dims, embedding_provider, embedding_model)
            rows = []
            for chunk, raw_vec in zip(chunks, vectors):
                if len(raw_vec) != dims:
                    raise ValueError(f"Inconsistent embedding length: expected {dims}, got {len(raw_vec)}")
                norm_vec = _normalize(raw_vec)
                raw_id = f"{col}:{chunk.get('source', '')}:{chunk.get('id', '')}:{chunk.get('text', '')[:64]}"
                rows.append(
                    (
                        str(uuid5(NAMESPACE_URL, raw_id)),
                        col,
                        str(chunk.get("id") or ""),
                        str(chunk.get("source") or "Document"),
                        str(chunk.get("text") or ""),
                        str(chunk.get("doc_type") or "document"),
                        _pack(norm_vec),
                        dims,
                        now,
                    )
                )
            conn.executemany(
                """
                INSERT INTO vectors (id, collection, chunk_id, source, text, doc_type, vector, dims, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    text = excluded.text,
                    vector = excluded.vector,
                    dims = excluded.dims,
                    updated_at = excluded.updated_at
                """,
                rows,
            )
            conn.commit()
            return len(rows)
        finally:
            conn.close()


def search_vectors(
    query_vector: List[float],
    *,
    top_k: int = 30,
    collection: Optional[str] = None,
    embedding_provider: str = "",
    embedding_model: str = "",
) -> List[Dict[str, Any]]:
    """Run exact cosine similarity search over normalized float32 vectors in SQLite."""
    col = (collection or _default_collection()).strip()
    q_dims = len(query_vector)
    if q_dims == 0:
        return []
    q_norm = _normalize(query_vector)

    with _LOCK:
        conn = _connect()
        try:
            meta = conn.execute(
                "SELECT embedding_provider, embedding_model, dimensions FROM collections WHERE collection = ?",
                (col,),
            ).fetchone()
            if meta is None:
                return []
            old_dims = int(meta["dimensions"])
            if old_dims != q_dims or (
                embedding_provider and meta["embedding_provider"] and meta["embedding_provider"] != embedding_provider
            ) or (
                embedding_model and meta["embedding_model"] and meta["embedding_model"] != embedding_model
            ):
                raise ValueError(
                    f"Vector space mismatch for collection '{col}': index is locked to "
                    f"{meta['embedding_provider']}/{meta['embedding_model']} ({old_dims}d), "
                    f"query is {embedding_provider}/{embedding_model} ({q_dims}d)."
                )
            cursor = conn.execute(
                "SELECT id, chunk_id, source, text, doc_type, vector, dims FROM vectors WHERE collection = ?",
                (col,),
            )
            scored: List[Dict[str, Any]] = []
            for row in cursor:
                dims = int(row["dims"])
                if dims != q_dims:
                    continue
                vec = _unpack(row["vector"], dims)
                sim = sum(a * b for a, b in zip(q_norm, vec))
                scored.append(
                    {
                        "id": row["chunk_id"] or row["id"],
                        "source": row["source"],
                        "text": row["text"],
                        "doc_type": row["doc_type"],
                        "score": round(float(sim), 4),
                        "provider": "sqlite_dense",
                    }
                )
        finally:
            conn.close()

    scored.sort(key=lambda r: r["score"], reverse=True)
    return scored[: max(1, int(top_k))]


def has_indexed_doc(
    doc_hash: str,
    *,
    collection: Optional[str] = None,
    embedding_provider: str = "",
    embedding_model: str = "",
) -> bool:
    """Return True if this exact document hash is already indexed under the same embedding model."""
    col = (collection or _default_collection()).strip()
    if not _db_path().is_file():
        return False
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT embedding_provider, embedding_model FROM indexed_docs "
                "WHERE collection = ? AND doc_hash = ?",
                (col, doc_hash),
            ).fetchone()
            if not row:
                return False
            if embedding_provider and row["embedding_provider"] != embedding_provider:
                return False
            if embedding_model and row["embedding_model"] != embedding_model:
                return False
            return True
        finally:
            conn.close()


def mark_doc_indexed(
    doc_hash: str,
    source: str,
    chunk_count: int,
    *,
    collection: Optional[str] = None,
    embedding_provider: str = "",
    embedding_model: str = "",
) -> None:
    col = (collection or _default_collection()).strip()
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """
                INSERT INTO indexed_docs (collection, doc_hash, source, embedding_provider, embedding_model, chunk_count, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(collection, doc_hash) DO UPDATE SET
                    source = excluded.source,
                    embedding_provider = excluded.embedding_provider,
                    embedding_model = excluded.embedding_model,
                    chunk_count = excluded.chunk_count,
                    updated_at = excluded.updated_at
                """,
                (col, doc_hash, source, embedding_provider, embedding_model, int(chunk_count), time.time()),
            )
            conn.commit()
        finally:
            conn.close()


def delete_collection(collection: Optional[str] = None) -> dict:
    """Clear a collection and unlock its embedding metadata (for clean re-indexing)."""
    col = (collection or _default_collection()).strip()
    with _LOCK:
        conn = _connect()
        try:
            deleted = conn.execute("DELETE FROM vectors WHERE collection = ?", (col,)).rowcount
            conn.execute("DELETE FROM indexed_docs WHERE collection = ?", (col,))
            conn.execute("DELETE FROM collections WHERE collection = ?", (col,))
            conn.commit()
            return {"collection": col, "deleted_vectors": int(deleted or 0)}
        finally:
            conn.close()

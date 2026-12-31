"""Global Render-Free-safe Hybrid Search pipeline shared by Chat, Research, and Blog Writer.

Architecture (zero duplicate retrieval code across workflows):
    Query ──┬─> BM25 sparse (compound-ID tokenizer) ─┬─> RRF (c=60) -> Rerank API -> top_k
            ├─> SQLite dense (locked provider)  ─────┤
            └─> Optional web/wiki/arxiv results ─────┘
"""

from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import logging
import math
import os
import re
from typing import Any, Dict, Iterable, Iterator, List, Optional

from backend.embeddings import embed_texts, get_embedding_config
from backend.reranking import get_reranker_config, rerank_passages
from backend.vector_store import (
    delete_collection,
    get_vector_store_config,
    search_vectors,
    upsert_chunks,
)
from backend.vector_store.sqlite_store import has_indexed_doc, mark_doc_indexed

logger = logging.getLogger(__name__)

# In-memory runtime health tracker so Query Insights dots reflect REAL call outcomes
# instead of just "is an API key present?".
_COMPONENT_HEALTH: Dict[str, Dict[str, Any]] = {}


def _record_health(component: str, state: str, *, detail: str = "") -> None:
    """state: ok | degraded | error"""
    _COMPONENT_HEALTH[component] = {"state": state, "detail": detail[:220]}


def get_component_health() -> Dict[str, Dict[str, Any]]:
    return {k: dict(v) for k, v in _COMPONENT_HEALTH.items()}

# Global configurable defaults (read dynamically so .env changes apply cleanly).
def get_hybrid_defaults() -> dict:
    rrf_k = max(1, int((os.getenv("HYBRID_RRF_K") or "60").strip() or "60"))
    top_k_sources = max(1, int((os.getenv("HYBRID_TOP_K_SOURCES") or "10").strip() or "10"))
    top_k_llm = max(1, int((os.getenv("HYBRID_TOP_K_LLM") or "6").strip() or "6"))
    chunk_chars = max(200, int((os.getenv("HYBRID_CHUNK_CHARS") or "1000").strip() or "1000"))
    chunk_overlap = max(0, min(chunk_chars // 2, int((os.getenv("HYBRID_CHUNK_OVERLAP") or "150").strip() or "150")))
    auto_index = (os.getenv("HYBRID_AUTO_INDEX") or "true").strip().lower() in ("1", "true", "yes", "on")
    return {
        "rrf_k": rrf_k,
        "top_k_sources": top_k_sources,
        "top_k_llm": top_k_llm,
        "chunk_chars": chunk_chars,
        "chunk_overlap": chunk_overlap,
        "auto_index": auto_index,
    }


RRF_K = 60
QUERY_STOPWORDS = {"the", "a", "an", "is", "of", "what", "how", "in", "to", "and", "it", "does"}


def _tokenize_compound(text: str) -> List[str]:
    """Lowercase tokenizer preserving compound IDs like AC-2, v1.4, ISO-27001."""
    return re.findall(r"[a-z0-9]+(?:[._-][a-z0-9]+)*", (text or "").lower())


def _doc_hash(doc: Dict[str, Any]) -> str:
    payload = f"{doc.get('name', '')}\0{doc.get('text', '')}".encode("utf-8", errors="ignore")
    return hashlib.sha256(payload).hexdigest()


_RECURSIVE_SEPARATORS = ("\n## ", "\n# ", "\n\n", "\n", ". ", " ")


def _recursive_split_text(text: str, chunk_chars: int, overlap: int) -> Iterator[str]:
    """Lazily split text on natural boundaries (headings -> paragraphs -> sentences -> words) with overlap."""
    cleaned = (text or "").strip()
    if not cleaned:
        return
    if len(cleaned) <= chunk_chars:
        yield cleaned
        return

    # Break into natural segments using the coarsest separator that actually splits the text.
    segments: List[str] = [cleaned]
    for sep in _RECURSIVE_SEPARATORS:
        if sep in cleaned:
            raw_parts = cleaned.split(sep)
            rebuilt = []
            for idx, part in enumerate(raw_parts):
                piece = (sep.lstrip("\n") + part) if (idx > 0 and sep.startswith("\n#")) else (part + (sep if (idx < len(raw_parts) - 1 and sep in (". ",)) else ""))
                piece = piece.strip()
                if piece:
                    rebuilt.append(piece)
            if len(rebuilt) > 1:
                segments = rebuilt
                break

    step = max(1, chunk_chars - overlap)
    buf = ""
    for seg in segments:
        if len(seg) > chunk_chars:
            if buf:
                yield buf
                buf = ""
            for offset in range(0, len(seg), step):
                piece = seg[offset : offset + chunk_chars].strip()
                if piece:
                    yield piece
                if offset + chunk_chars >= len(seg):
                    break
            continue
        candidate = f"{buf}\n\n{seg}".strip() if buf else seg
        if len(candidate) <= chunk_chars:
            buf = candidate
        else:
            if buf:
                yield buf
            tail = buf[-overlap:].lstrip() if (overlap and buf) else ""
            merged = f"{tail} {seg}".strip() if tail else seg
            if len(merged) <= chunk_chars:
                buf = merged
            else:
                buf = seg
    if buf:
        yield buf


def iter_document_chunks(
    documents: Iterable[Dict[str, str]],
    *,
    chunk_chars: Optional[int] = None,
    overlap: Optional[int] = None,
) -> Iterator[Dict[str, Any]]:
    """True lazy chunk generator yielding bounded overlapping chunks (default 1000 chars / 150 overlap)."""
    defaults = get_hybrid_defaults()
    size = int(chunk_chars if chunk_chars is not None else defaults["chunk_chars"])
    ov = max(0, min(size // 2, int(overlap if overlap is not None else defaults["chunk_overlap"])))
    cid = 1
    for doc in documents:
        if not isinstance(doc, dict):
            continue
        name = str(doc.get("name") or "Document")
        text = str(doc.get("text") or "").strip()
        if not text:
            continue
        for piece in _recursive_split_text(text, size, ov):
            yield {"id": cid, "source": name, "text": piece, "doc_type": "document"}
            cid += 1


def chunk_documents(
    documents: Iterable[Dict[str, str]],
    *,
    chunk_chars: Optional[int] = None,
    overlap: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Materialize overlapping chunks from `iter_document_chunks()` (backward-compatible helper)."""
    return list(iter_document_chunks(documents, chunk_chars=chunk_chars, overlap=overlap))


def bm25_search(query: str, chunks: List[Dict[str, Any]], *, top_k: int = 30) -> List[Dict[str, Any]]:
    if not chunks or not query.strip():
        return []
    tokens = [_tokenize_compound(c["text"]) for c in chunks]
    avg_len = (sum(map(len, tokens)) / len(tokens)) if tokens else 1.0
    terms = set(_tokenize_compound(query)) - QUERY_STOPWORDS
    if not terms:
        terms = set(_tokenize_compound(query))
    df = Counter(word for doc_tokens in tokens for word in set(doc_tokens))
    n_docs = len(tokens)

    scored: List[Dict[str, Any]] = []
    for chunk, words in zip(chunks, tokens):
        counts = Counter(words)
        score = 0.0
        for term in terms:
            tf = counts[term]
            if tf:
                idf = math.log(1 + (n_docs - df[term] + 0.5) / (df[term] + 0.5))
                score += idf * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * len(words) / max(1.0, avg_len)))
        if score > 0:
            scored.append({**chunk, "score": round(score, 4), "provider": "bm25"})
    scored.sort(key=lambda r: r["score"], reverse=True)
    return scored[:top_k]


def rrf_fuse(
    ranked_lists: List[List[Dict[str, Any]]],
    *,
    c: Optional[int] = None,
    top_k: int = 30,
) -> List[Dict[str, Any]]:
    """Reciprocal Rank Fusion across arbitrary ranked candidate lists (scale-free)."""
    k_val = int(c if c is not None else get_hybrid_defaults()["rrf_k"])
    scores: Dict[str, float] = {}
    items: Dict[str, Dict[str, Any]] = {}
    sources_seen: Dict[str, List[str]] = {}

    for rlist in ranked_lists:
        for rank, item in enumerate(rlist, start=1):
            # Include URL in dedup key when present so distinct web pages never collide.
            ident = item.get("url") or f"{item.get('source', '')}::{(item.get('text') or '')[:160]}"
            scores[ident] = scores.get(ident, 0.0) + 1.0 / (k_val + rank)
            if ident not in items:
                items[ident] = dict(item)
                sources_seen[ident] = []
            prov = item.get("provider") or "retriever"
            if prov not in sources_seen[ident]:
                sources_seen[ident].append(prov)

    fused = []
    for ident, rrf_score in sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:top_k]:
        row = items[ident]
        row["rrf_score"] = round(rrf_score, 6)
        row["channels"] = sources_seen[ident]
        fused.append(row)
    return fused


def fuse_and_rerank(
    query: str,
    ranked_lists: List[List[Dict[str, Any]]],
    *,
    top_k: Optional[int] = None,
    c: Optional[int] = None,
    skip_rerank: bool = False,
) -> dict:
    """Reusable Stage 2+3 helper: RRF (c=60) -> Cohere/Jina Rerank (or raw RRF)."""
    defaults = get_hybrid_defaults()
    limit = int(top_k if top_k is not None else defaults["top_k_sources"])
    non_empty = [r for r in ranked_lists if r]
    if not non_empty:
        return {"items": [], "reranker_used": "none", "stages": ["rrf:0"]}

    fused = rrf_fuse(non_empty, c=c, top_k=max(30, limit))
    stages = [f"rrf:{len(fused)}"]
    if skip_rerank or len(fused) <= 1:
        stages.append("rerank:skipped")
        return {"items": fused[:limit], "reranker_used": "rrf_passthrough", "stages": stages}

    reranked, reranker_used = rerank_passages(query, fused, top_k=limit)
    stages.append(f"rerank:{reranker_used}")
    return {"items": reranked, "reranker_used": reranker_used, "stages": stages}


def get_hybrid_status() -> dict:
    defaults = get_hybrid_defaults()
    return {
        "embeddings": get_embedding_config(),
        "vector_store": get_vector_store_config(),
        "reranking": get_reranker_config(),
        "rrf_k": defaults["rrf_k"],
        "chunk_chars": defaults["chunk_chars"],
        "chunk_overlap": defaults["chunk_overlap"],
        "top_k_sources": defaults["top_k_sources"],
        "top_k_llm": defaults["top_k_llm"],
        "auto_index": defaults["auto_index"],
    }


def clear_vector_collection(collection: Optional[str] = None) -> dict:
    return delete_collection(collection)


def index_documents_to_vector_store(
    documents: List[Dict[str, str]],
    *,
    batch_size: int = 32,
    collection: Optional[str] = None,
    skip_cached: bool = True,
) -> dict:
    """Chunk, embed (locked provider), and upsert documents into local SQLite vector store.

    When `skip_cached=True`, documents whose SHA-256 hash is already indexed under the same
    collection + embedding provider/model are skipped (saving API quota on repeat queries).
    """
    emb_cfg = get_embedding_config()
    vs_cfg = get_vector_store_config(collection)
    if not emb_cfg["configured"]:
        raise RuntimeError(
            f"Embedding provider '{emb_cfg['provider']}' is not configured. Check your .env credentials."
        )

    pending_docs: List[tuple[str, Dict[str, str], List[Dict[str, Any]]]] = []
    skipped = 0
    for doc in documents:
        if not isinstance(doc, dict) or not str(doc.get("text") or "").strip():
            continue
        dh = _doc_hash(doc)
        if skip_cached and has_indexed_doc(
            dh,
            collection=vs_cfg["collection"],
            embedding_provider=emb_cfg["provider"],
            embedding_model=emb_cfg["model"],
        ):
            skipped += 1
            continue
        pending_docs.append((dh, doc))

    if not pending_docs:
        return {
            "indexed": 0,
            "skipped_cached": skipped,
            "collection": vs_cfg["collection"],
            "db_path": vs_cfg["db_path"],
            "embedding_provider": emb_cfg["provider"],
            "embedding_model": emb_cfg["model"],
        }

    total_indexed = 0
    dims = 0
    for dh, doc in pending_docs:
        doc_count = 0
        batch: List[Dict[str, Any]] = []
        # Stream chunks lazily in bounded batches so full-corpus chunk lists never accumulate in RAM.
        for chunk in iter_document_chunks([doc]):
            batch.append(chunk)
            if len(batch) >= batch_size:
                vectors, meta = embed_texts([c["text"] for c in batch], input_type="passage")
                dims = meta.get("dimensions") or dims
                doc_count += upsert_chunks(
                    batch,
                    vectors,
                    collection=vs_cfg["collection"],
                    embedding_provider=emb_cfg["provider"],
                    embedding_model=emb_cfg["model"],
                )
                batch.clear()
        if batch:
            vectors, meta = embed_texts([c["text"] for c in batch], input_type="passage")
            dims = meta.get("dimensions") or dims
            doc_count += upsert_chunks(
                batch,
                vectors,
                collection=vs_cfg["collection"],
                embedding_provider=emb_cfg["provider"],
                embedding_model=emb_cfg["model"],
            )
        mark_doc_indexed(
            dh,
            str(doc.get("name") or "Document"),
            doc_count,
            collection=vs_cfg["collection"],
            embedding_provider=emb_cfg["provider"],
            embedding_model=emb_cfg["model"],
        )
        total_indexed += doc_count

    return {
        "indexed": total_indexed,
        "skipped_cached": skipped,
        "collection": vs_cfg["collection"],
        "db_path": vs_cfg["db_path"],
        "dimensions": dims,
        "embedding_provider": emb_cfg["provider"],
        "embedding_model": emb_cfg["model"],
    }


def _scope_hits_to_documents(
    dense_hits: List[Dict[str, Any]],
    allowed_names: Optional[set[str]],
) -> List[Dict[str, Any]]:
    if not allowed_names:
        return dense_hits
    return [h for h in dense_hits if (h.get("source") or "") in allowed_names]


def run_hybrid_query(
    query: str,
    documents: Optional[List[Dict[str, str]]] = None,
    *,
    web_results: Optional[List[Dict[str, Any]]] = None,
    top_k_sources: Optional[int] = None,
    top_k_llm: Optional[int] = None,
    collection: Optional[str] = None,
    auto_index: Optional[bool] = None,
    restrict_to_documents: bool = True,
) -> dict:
    """Global Hybrid Search: parallel (BM25 || SQLite Dense) + optional web -> RRF (c=60) -> Rerank API."""
    defaults = get_hybrid_defaults()
    k_sources = int(top_k_sources if top_k_sources is not None else defaults["top_k_sources"])
    k_llm = int(top_k_llm if top_k_llm is not None else defaults["top_k_llm"])
    do_auto_index = defaults["auto_index"] if auto_index is None else bool(auto_index)

    docs = documents or []
    allowed_names = {str(d.get("name") or "") for d in docs if isinstance(d, dict)} if (restrict_to_documents and docs) else None
    chunks = chunk_documents(docs)

    emb_cfg = get_embedding_config()
    vs_cfg = get_vector_store_config(collection)
    col = vs_cfg["collection"]

    # Optional lazy SHA-256-cached indexing so New Chat & Blog Writer get dense search automatically.
    auto_index_info: Optional[dict] = None
    dense_error: Optional[str] = None
    if do_auto_index and docs and emb_cfg["configured"]:
        try:
            auto_index_info = index_documents_to_vector_store(docs, collection=col, skip_cached=True)
            vs_cfg = get_vector_store_config(col)
        except Exception as exc:
            dense_error = f"auto_index:{type(exc).__name__}: {exc}"
            logger.warning("Auto-index skipped; continuing BM25-only (%s)", dense_error)

    def _run_bm25() -> List[Dict[str, Any]]:
        return bm25_search(query, chunks, top_k=30) if chunks else []

    def _run_dense() -> tuple[List[Dict[str, Any]], Optional[str], str]:
        if not emb_cfg["configured"]:
            return [], None, "sqlite_dense:skipped_unconfigured"
        if vs_cfg["chunk_count"] <= 0:
            return [], None, "sqlite_dense:skipped_empty_index"
        try:
            q_vecs, _ = embed_texts([query], input_type="query")
            raw_hits = search_vectors(
                q_vecs[0],
                top_k=max(30, k_sources * 3),
                collection=col,
                embedding_provider=emb_cfg["provider"],
                embedding_model=emb_cfg["model"],
            )
            hits = _scope_hits_to_documents(raw_hits, allowed_names)
            _record_health("embeddings", "ok", detail=f"{emb_cfg['provider']}/{emb_cfg['model']} returned {len(hits)} hits")
            _record_health("vector_store", "ok", detail=f"{col} ({vs_cfg['chunk_count']} chunks)")
            return hits, None, f"sqlite_dense:{len(hits)}"
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            _record_health("embeddings", "error", detail=err)
            logger.warning("Dense retrieval unavailable; continuing BM25-only (%s)", err)
            return [], err, "sqlite_dense:fallback_bm25"

    # Run BM25 sparse and SQLite dense retrieval in parallel.
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_bm25 = pool.submit(_run_bm25)
        f_dense = pool.submit(_run_dense)
        bm25_hits = f_bm25.result()
        dense_hits, d_err, dense_stage = f_dense.result()

    if d_err:
        dense_error = f"{dense_error}; {d_err}" if dense_error else d_err

    stages: List[str] = []
    if bm25_hits:
        stages.append(f"bm25:{len(bm25_hits)}")
    stages.append(dense_stage)

    ranked_lists: List[List[Dict[str, Any]]] = []
    if bm25_hits:
        ranked_lists.append(bm25_hits)
    if dense_hits:
        ranked_lists.append(dense_hits)
    if web_results:
        ranked_lists.append(web_results)
        stages.append(f"web:{len(web_results)}")

    merged = fuse_and_rerank(query, ranked_lists, top_k=k_sources, c=defaults["rrf_k"])
    ru = merged["reranker_used"]
    if ru not in ("none", "rrf_passthrough"):
        _record_health("reranking", "ok", detail=f"Last rerank succeeded via {ru}")
    elif ru == "rrf_passthrough" and get_reranker_config().get("configured") and len(ranked_lists) > 0:
        _record_health("reranking", "degraded", detail="Reranker unavailable or single candidate; used raw RRF order")
    stages.extend(merged["stages"])
    reranked = merged["items"]

    return {
        "query": query,
        "stages": stages,
        "embedding_provider": emb_cfg["provider"],
        "embedding_model": emb_cfg["model"],
        "reranker_used": merged["reranker_used"],
        "auto_indexed": (auto_index_info or {}).get("indexed", 0),
        "dense_error": dense_error,
        "llm_context": reranked[:k_llm],
        "sources": reranked[:k_sources],
    }

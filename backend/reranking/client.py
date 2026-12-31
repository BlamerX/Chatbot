"""Zero-PyTorch hosted reranker adapter with safe fallback: Cohere <-> Jina -> raw RRF order.

Unlike embeddings, rerankers only re-score candidate passages at query time, so falling back
between Cohere and Jina (or raw RRF order) is completely safe and never corrupts stored vectors.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Tuple
import urllib.request

from dotenv import load_dotenv

logger = logging.getLogger(__name__)
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT_DIR / ".env")

JINA_RERANK_URL = "https://api.jina.ai/v1/rerank"
COHERE_RERANK_URL = "https://api.cohere.com/v2/rerank"


def _rerank_order() -> List[str]:
    raw = (os.getenv("RERANK_ORDER") or "cohere,jina").strip().lower()
    order = [p.strip() for p in raw.split(",") if p.strip() in ("cohere", "jina")]
    return order or ["cohere", "jina"]


def get_reranker_config() -> dict:
    has_jina = bool((os.getenv("JINA_API_KEY") or "").strip())
    has_cohere = bool((os.getenv("COHERE_API_KEY") or "").strip())
    order = _rerank_order()
    chain = []
    for p in order:
        if p == "cohere" and has_cohere:
            chain.append("cohere")
        elif p == "jina" and has_jina:
            chain.append("jina")
    chain.append("rrf_passthrough")
    return {
        "configured": has_jina or has_cohere,
        "order": order,
        "cohere_configured": has_cohere,
        "jina_configured": has_jina,
        "cohere_model": (os.getenv("COHERE_RERANK_MODEL") or "rerank-v3.5").strip(),
        "jina_model": (os.getenv("JINA_RERANK_MODEL") or "jina-reranker-v3").strip(),
        "chain": chain,
    }


def _call_rerank_api(
    url: str,
    api_key: str,
    model: str,
    query: str,
    documents: List[str],
    top_n: int,
    timeout: float = 20.0,
) -> List[Tuple[int, float]]:
    body = {
        "model": model,
        "query": query,
        "documents": documents,
        "top_n": min(int(top_n), len(documents)),
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    results = payload.get("results") or []
    return [(int(r["index"]), float(r.get("relevance_score", 0.0))) for r in results]


def rerank_passages(
    query: str,
    candidates: List[Dict[str, Any]],
    *,
    top_k: int = 10,
) -> Tuple[List[Dict[str, Any]], str]:
    """Rerank RRF-fused candidates using RERANK_ORDER (default Cohere -> Jina -> raw RRF)."""
    if not candidates:
        return [], "none"
    docs = [str(c.get("text") or "") for c in candidates]
    providers = {
        "cohere": (
            (os.getenv("COHERE_API_KEY") or "").strip(),
            COHERE_RERANK_URL,
            (os.getenv("COHERE_RERANK_MODEL") or "rerank-v3.5").strip(),
        ),
        "jina": (
            (os.getenv("JINA_API_KEY") or "").strip(),
            JINA_RERANK_URL,
            (os.getenv("JINA_RERANK_MODEL") or "jina-reranker-v3").strip(),
        ),
    }

    for name in _rerank_order():
        key, url, model = providers[name]
        if not key:
            continue
        try:
            ranked = _call_rerank_api(url, key, model, query, docs, top_n=top_k)
            out: List[Dict[str, Any]] = []
            for idx, score in ranked:
                if 0 <= idx < len(candidates):
                    row = dict(candidates[idx])
                    row["rerank_score"] = round(score, 4)
                    row["reranker"] = f"{name}/{model}"
                    out.append(row)
            if out:
                return out, f"{name}/{model}"
        except Exception as exc:
            logger.warning("Reranker %s (%s) failed (%s); falling back", name, model, exc)

    return [dict(c) for c in candidates[:top_k]], "rrf_passthrough"

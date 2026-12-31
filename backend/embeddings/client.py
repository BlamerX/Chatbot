"""Zero-PyTorch hosted embedding adapter (locked single provider per vector collection).

Supported providers (selectable via EMBEDDING_PROVIDER):
  - gemini     : gemini-embedding-001 (default — daily free quota, batch, MRL outputDimensionality=768)
  - cloudflare : @cf/baai/bge-base-en-v1.5 (daily free Neurons, 339ms, 768d; shares quota with image gen)
  - jina       : jina-embeddings-v3 (10M one-time lifetime tokens, 1024d)
  - nvidia     : nvidia/nemotron-3.5-embed-1b (NOTE: timed out/404 on live key probe)

Never silently falls back between different embedding models because vector spaces are
incompatible — if the locked embedding API fails, callers fall back to BM25-only.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List, Tuple
import urllib.request

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT_DIR / ".env")

JINA_EMBED_URL = "https://api.jina.ai/v1/embeddings"
NVIDIA_EMBED_URL = "https://integrate.api.nvidia.com/v1/embeddings"
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


def get_embedding_config() -> dict:
    """Return active non-secret embedding configuration."""
    provider = (os.getenv("EMBEDDING_PROVIDER") or "gemini").strip().lower()
    if provider == "gemini":
        api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
        model = (os.getenv("GEMINI_EMBED_MODEL") or "gemini-embedding-001").strip()
        dims = int((os.getenv("GEMINI_EMBED_DIMS") or "768").strip() or "768")
        return {
            "provider": "gemini",
            "model": model,
            "dimensions": dims,
            "configured": bool(api_key),
            "url": f"{GEMINI_API_BASE}/{model}:batchEmbedContents",
        }
    if provider == "cloudflare":
        acc = (os.getenv("CLOUDFLARE_ACCOUNT_ID") or "").strip()
        tok = (os.getenv("CLOUDFLARE_API_TOKEN") or "").strip()
        model = (os.getenv("CLOUDFLARE_EMBED_MODEL") or "@cf/baai/bge-base-en-v1.5").strip()
        return {
            "provider": "cloudflare",
            "model": model,
            "configured": bool(acc and tok),
            "url": f"https://api.cloudflare.com/client/v4/accounts/<account>/ai/run/{model}",
        }
    if provider == "nvidia":
        api_key = (os.getenv("NVIDIA_API_KEY") or "").strip()
        model = (os.getenv("NVIDIA_EMBED_MODEL") or "nvidia/nemotron-3.5-embed-1b").strip()
        return {
            "provider": "nvidia",
            "model": model,
            "configured": bool(api_key),
            "url": NVIDIA_EMBED_URL,
        }
    api_key = (os.getenv("JINA_API_KEY") or "").strip()
    model = (os.getenv("JINA_EMBED_MODEL") or "jina-embeddings-v3").strip()
    return {
        "provider": "jina",
        "model": model,
        "configured": bool(api_key),
        "url": JINA_EMBED_URL,
    }


def _post_json(url: str, headers: dict, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def embed_texts(
    texts: List[str],
    *,
    input_type: str = "passage",
    timeout: float = 30.0,
) -> Tuple[List[List[float]], dict]:
    """Embed a batch of strings using the single locked provider.

    Returns (vectors, metadata). Raises RuntimeError if no key is set or API fails.
    """
    if not texts:
        return [], get_embedding_config()
    cfg = get_embedding_config()
    provider = cfg["provider"]
    model = cfg["model"]

    if provider == "gemini":
        api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not set for embeddings.")
        task = "RETRIEVAL_QUERY" if input_type == "query" else "RETRIEVAL_DOCUMENT"
        dims = int(cfg.get("dimensions") or 768)
        url = f"{GEMINI_API_BASE}/{model}:batchEmbedContents?key={api_key}"
        body = {
            "requests": [
                {
                    "model": f"models/{model}",
                    "content": {"parts": [{"text": t}]},
                    "taskType": task,
                    "outputDimensionality": dims,
                }
                for t in texts
            ]
        }
        payload = _post_json(url, {}, body, timeout)
        vectors = [item["values"] for item in (payload.get("embeddings") or [])]

    elif provider == "cloudflare":
        acc = (os.getenv("CLOUDFLARE_ACCOUNT_ID") or "").strip()
        tok = (os.getenv("CLOUDFLARE_API_TOKEN") or "").strip()
        if not acc or not tok:
            raise RuntimeError("CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN are required for Cloudflare embeddings.")
        url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{model}"
        payload = _post_json(url, {"Authorization": f"Bearer {tok}"}, {"text": texts}, timeout)
        vectors = (payload.get("result") or {}).get("data") or []

    elif provider == "nvidia":
        api_key = (os.getenv("NVIDIA_API_KEY") or "").strip()
        if not api_key:
            raise RuntimeError("NVIDIA_API_KEY is not set for embeddings.")
        body = {
            "model": model,
            "input": texts,
            "input_type": "query" if input_type == "query" else "passage",
        }
        payload = _post_json(NVIDIA_EMBED_URL, {"Authorization": f"Bearer {api_key}"}, body, timeout)
        data = sorted(payload.get("data") or [], key=lambda x: x.get("index", 0))
        vectors = [item["embedding"] for item in data]

    else:
        api_key = (os.getenv("JINA_API_KEY") or "").strip()
        if not api_key:
            raise RuntimeError("JINA_API_KEY is not set for embeddings.")
        body = {
            "model": model,
            "input": texts,
            "task": "retrieval.query" if input_type == "query" else "retrieval.passage",
        }
        payload = _post_json(JINA_EMBED_URL, {"Authorization": f"Bearer {api_key}"}, body, timeout)
        data = sorted(payload.get("data") or [], key=lambda x: x.get("index", 0))
        vectors = [item["embedding"] for item in data]

    if len(vectors) != len(texts):
        raise RuntimeError(f"Embedding count mismatch: expected {len(texts)}, got {len(vectors)}")
    return vectors, {**cfg, "dimensions": len(vectors[0]) if vectors else 0}

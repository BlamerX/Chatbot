"""New Chat image tool: Cloudflare FLUX generation + Tavily web image retrieval with provenance."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from typing import Dict, List, Optional
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from backend import jobs
from backend.llm_apis.image_gen import generate_image_bytes, image_provider_configured
from backend.llm_apis.models import IMAGE_GEN_MODEL
from backend.sidebar.blog_writer.reducer import OUTPUT_DIR
from backend.tools.web_search import reserve_tavily_request

logger = logging.getLogger(__name__)

_IMAGE_INTENT_RE = re.compile(
    r"\b(?:generate|create|make|draw|render|produce|show\s+me|find|fetch|get)\s+"
    r"(?:an?\s+|the\s+)?(?:ai\s+)?(?:image|picture|photo|illustration|artwork|drawing|visual|diagram)\s+"
    r"(?:of|for|about|showing|depicting)\b",
    re.IGNORECASE,
)


def is_image_request(query: str) -> bool:
    """Return True if a New Chat prompt asks to generate or fetch an image."""
    q = (query or "").strip()
    if not q or len(q) > 400:
        return False
    return bool(_IMAGE_INTENT_RE.search(q))


def extract_image_subject(query: str) -> str:
    """Extract the clean subject/prompt from an image request."""
    q = (query or "").strip().rstrip("?.! ")
    m = _IMAGE_INTENT_RE.search(q)
    if m:
        subject = q[m.end() :].strip(" :,-")
        if subject:
            return subject
    return q


def search_web_images(query: str, max_results: int = 3) -> List[Dict[str, str]]:
    """Retrieve matching HTTPS web images via Tavily (respects monthly cap)."""
    key = (os.getenv("TAVILY_API_KEY") or "").strip()
    if not key or not reserve_tavily_request():
        return []
    payload = json.dumps(
        {
            "query": query,
            "search_depth": "basic",
            "max_results": max_results,
            "include_images": True,
            "include_image_descriptions": True,
            "include_answer": False,
        }
    ).encode("utf-8")
    req = Request(
        "https://api.tavily.com/search",
        data=payload,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    try:
        with urlopen(req, timeout=10) as resp:
            data = json.load(resp)
    except Exception as exc:
        logger.warning("Tavily web image search failed: %s", type(exc).__name__)
        return []

    raw_images = data.get("images") or []
    out: List[Dict[str, str]] = []
    for item in raw_images:
        if isinstance(item, str):
            url, desc = item.strip(), ""
        elif isinstance(item, dict):
            url = str(item.get("url") or "").strip()
            desc = str(item.get("description") or "").strip()
        else:
            continue
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.netloc:
            continue
        # Skip tiny tracker/svg icons or whitespace URLs.
        if any(ch in url for ch in (" ", "\n", '"', "'", ")")):
            continue
        out.append({"url": url, "description": desc})
        if len(out) >= max_results:
            break
    return out


def generate_chat_image(prompt: str, thread_id: str) -> Optional[Dict[str, str]]:
    """Generate a session-scoped JPEG via Cloudflare FLUX and save under images/<hash>.jpg."""
    if not image_provider_configured():
        return None
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:20]
    filename = f"{digest}.jpg"
    images_dir = jobs.blog_dir(OUTPUT_DIR, thread_id) / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    out_path = images_dir / filename
    if not out_path.exists():
        img_bytes = generate_image_bytes(prompt)
        out_path.write_bytes(img_bytes)
    return {
        "filename": filename,
        "provider": "Cloudflare Workers AI",
        "model": IMAGE_GEN_MODEL,
        "alt": prompt[:140],
    }

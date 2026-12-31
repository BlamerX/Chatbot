"""Global reusable summarization & conversation-titling module for QueryLab.

Shared across:
  1. Document summarization (`backend/sidebar/summarize_documents.py`)
  2. Automatic rolling context-length chat summarization (`backend/rag_graph.py`)
  3. On-demand chat summarization & concise sidebar title generation (`POST /api/chat/summarize`, `/api/chat/title`)
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from langchain_core.messages import HumanMessage, SystemMessage

from backend.llm_apis import get_available_providers, get_chat_llm, get_last_used_models

logger = logging.getLogger(__name__)

# Global configurable threshold for automatic chat context summarization.
def get_auto_summarize_threshold() -> int:
    return max(1000, int((os.getenv("AUTO_SUMMARIZE_CHARS") or "6000").strip() or "6000"))


DOC_SUMMARY_SYSTEM = """You are a precise document summarization assistant.

Summarize ONLY the facts contained in the provided evidence passages.
Rules:
- Format cleanly with:
  1. A concise Executive Summary (2-4 sentences).
  2. Bullet-point Key Takeaways organized clearly.
  3. A brief Per-Document Highlights section when multiple documents are provided.
- Every factual claim must cite its source marker exactly as given (e.g., [1: filename.pdf]).
- Do NOT invent facts outside the provided excerpts.
"""

CHAT_SUMMARY_SYSTEM = """You are a concise conversation memory compressor.

Condense the provided conversation history into a compact factual summary (max 6 bullet points, under 180 words).
Rules:
- Preserve user goals, key decisions, constraints, exact file/model/control names, and unresolved questions.
- Drop greetings, filler, and repeated phrasing.
- Do NOT invent facts not present in the messages.
"""

TITLE_SYSTEM = """Generate a crisp sidebar conversation title.

Rules:
- Return ONLY the title (3 to 6 words, Title Case).
- No quotes, no trailing punctuation, no prefixes like "Title:".
"""


def _clean_title(raw: str, fallback: str) -> str:
    cleaned = re.sub(r'^["\'`#*\s]+|["\'`.!?,;:\s]+$', "", (raw or "").strip())
    cleaned = re.sub(r"^(title|topic)\s*:\s*", "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return fallback[:48].strip() or "New conversation"
    words = cleaned.split()
    return " ".join(words[:7])[:56]


def summarize_text(
    evidence_block: str,
    *,
    mode: str = "document",
    title_hint: str = "",
    max_input_chars: int = 18000,
    temperature: float = 0.2,
    timeout: float = 40.0,
) -> Tuple[Optional[str], Optional[Dict[str, str]]]:
    """Summarize structured text via centralized LLM gateway (returns `(summary_text, model_used)` or `(None, None)`)."""
    content = (evidence_block or "").strip()[:max_input_chars]
    if not content or not get_available_providers("text_gen"):
        return None, None
    system_prompt = CHAT_SUMMARY_SYSTEM if mode == "chat" else DOC_SUMMARY_SYSTEM
    user_prompt = f"{title_hint}\n\n{content}".strip() if title_hint else content
    try:
        resp = get_chat_llm("text_gen", temperature=temperature, timeout=timeout).invoke(
            [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
        )
        text = (getattr(resp, "content", "") or "").strip()
        if not text:
            return None, None
        lu = get_last_used_models().get("text_gen")
        model_used = (
            {"role": "text_gen", "provider": lu["provider"], "model": lu["model"]}
            if lu
            else None
        )
        return text, model_used
    except Exception:
        logger.exception("Global summarize_text (mode=%s) failed", mode)
        return None, None


def summarize_chat_history(
    turns: List[Dict[str, Any]],
    *,
    prior_summary: str = "",
    keep_recent: int = 2,
    force: bool = False,
) -> Dict[str, Any]:
    """Compress older chat turns automatically once total text exceeds `AUTO_SUMMARIZE_CHARS`.

    Returns:
        {
            "summarized": bool,
            "summary": str,
            "recent_turns": list[dict],
            "total_chars": int,
            "threshold_chars": int,
            "model_used": dict | None,
        }
    """
    threshold = get_auto_summarize_threshold()
    clean_turns = [t for t in (turns or []) if isinstance(t, dict)]
    lines_all = []
    for t in clean_turns:
        q = str(t.get("query") or "").strip()
        a = str(t.get("answer") or "").strip()
        if q:
            lines_all.append(f"User: {q}")
        if a:
            lines_all.append(f"Assistant: {a}")
    total_chars = len(prior_summary or "") + sum(len(l) for l in lines_all)

    if not clean_turns or (not force and total_chars < threshold):
        return {
            "summarized": False,
            "summary": prior_summary or "",
            "recent_turns": clean_turns,
            "total_chars": total_chars,
            "threshold_chars": threshold,
            "model_used": None,
        }

    older = clean_turns if force else clean_turns[:-keep_recent] if len(clean_turns) > keep_recent else clean_turns
    recent = [] if force else (clean_turns[-keep_recent:] if len(clean_turns) > keep_recent else [])

    transcript_parts = []
    if (prior_summary or "").strip():
        transcript_parts.append(f"Previous summary:\n{prior_summary.strip()}")
    for t in older:
        q = str(t.get("query") or "").strip()
        a = str(t.get("answer") or "").strip()
        if q:
            transcript_parts.append(f"User: {q[:800]}")
        if a:
            transcript_parts.append(f"Assistant: {a[:1200]}")
    block = "\n\n".join(transcript_parts)

    summary_text, model_used = summarize_text(
        block,
        mode="chat",
        title_hint="Compress this conversation history:",
        temperature=0.1,
    )
    if not summary_text:
        # Deterministic extractive fallback so context compression never crashes offline.
        fallback_bullets = [f"- {str(t.get('query') or '')[:120].strip()}" for t in older[-6:] if t.get("query")]
        summary_text = "\n".join(fallback_bullets) if fallback_bullets else (prior_summary or "")

    return {
        "summarized": True,
        "summary": summary_text,
        "recent_turns": recent,
        "total_chars": total_chars,
        "threshold_chars": threshold,
        "model_used": model_used,
    }


def generate_chat_title(query: str, answer: str = "") -> Dict[str, Any]:
    """Generate a concise 3–6 word sidebar title using the fast `router` model (with local fallback)."""
    q = (query or "").strip()
    fallback = _clean_title(q, "New conversation")
    if not q:
        return {"title": "New conversation", "model_used": None, "source": "default"}
    if not get_available_providers("router"):
        return {"title": fallback, "model_used": None, "source": "fallback"}
    try:
        snippet = f"User question: {q[:400]}"
        if answer.strip():
            snippet += f"\nAssistant excerpt: {answer.strip()[:300]}"
        resp = get_chat_llm("router", temperature=0.1, timeout=12.0).invoke(
            [SystemMessage(content=TITLE_SYSTEM), HumanMessage(content=snippet)]
        )
        title = _clean_title(getattr(resp, "content", "") or "", fallback)
        lu = get_last_used_models().get("router")
        model_used = (
            {"role": "router", "provider": lu["provider"], "model": lu["model"]}
            if lu
            else None
        )
        return {"title": title, "model_used": model_used, "source": "llm"}
    except Exception:
        logger.warning("LLM title generation failed; falling back to trimmed query")
        return {"title": fallback, "model_used": None, "source": "fallback"}

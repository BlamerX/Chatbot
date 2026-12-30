"""Centralized, cached ChatOpenAI client factory used across all agents and tools."""

from __future__ import annotations

import os
from threading import Lock
from typing import Optional

from langchain_openai import ChatOpenAI

from backend.llm_apis.models import MODEL_REGISTRY, OPENAI_API_BASE, TEXT_GEN_MODEL

_CLIENT_CACHE: dict[tuple, ChatOpenAI] = {}
_CACHE_LOCK = Lock()


def get_chat_llm(
    role: str = "text_gen",
    *,
    model: Optional[str] = None,
    temperature: float = 0.0,
    timeout: float = 90.0,
    max_retries: int = 1,
) -> ChatOpenAI:
    """Return a cached ChatOpenAI client configured from backend/llm_apis/models.py and .env.

    Avoids importing ChatOpenAI directly in every agent or tool file.
    """
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set in .env or environment.")

    base_url = OPENAI_API_BASE or None
    entry = MODEL_REGISTRY.get(role)
    resolved_model = (model or (entry.name if entry else TEXT_GEN_MODEL)).strip()
    cache_key = (resolved_model, base_url, temperature, timeout, max_retries)

    with _CACHE_LOCK:
        client = _CLIENT_CACHE.get(cache_key)
        if client is None:
            kwargs = {
                "model": resolved_model,
                "api_key": api_key,
                "temperature": temperature,
                "timeout": timeout,
                "max_retries": max_retries,
            }
            if base_url:
                kwargs["base_url"] = base_url
            client = ChatOpenAI(**kwargs)
            _CLIENT_CACHE[cache_key] = client
        return client


def clear_llm_cache() -> None:
    """Clear cached LLM clients (useful after rotating env vars in tests)."""
    with _CACHE_LOCK:
        _CLIENT_CACHE.clear()

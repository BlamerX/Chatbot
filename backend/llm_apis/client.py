"""Centralized multi-provider ChatOpenAI factory with automatic mid-run rate-limit switching."""

from __future__ import annotations

import logging
import os
import re
from threading import Lock
import time
from typing import Any, Dict, Iterator, List, Optional, Tuple

from langchain_core.runnables import RunnableLambda
from langchain_openai import ChatOpenAI

from backend.llm_apis.models import LLM_PROVIDERS, get_configured_providers

logger = logging.getLogger(__name__)

_CLIENT_CACHE: dict[tuple, ChatOpenAI] = {}
_CACHE_LOCK = Lock()

# Process-wide cooldown map: (provider_key, model_name) -> monotonic timestamp when eligible again.
_COOLDOWNS: dict[tuple[str, str], float] = {}
_COOLDOWN_LOCK = Lock()
DEFAULT_RATE_LIMIT_COOLDOWN_SEC = float(os.getenv("LLM_RATE_LIMIT_COOLDOWN_SEC", "60"))
DEFAULT_FALLBACK_LOOPS = max(1, min(int(os.getenv("LLM_FALLBACK_LOOPS", "2")), 5))
FALLBACK_LOOP_DELAY_SEC = float(os.getenv("LLM_FALLBACK_LOOP_DELAY_SEC", "0.5"))

# Track the exact (provider, model) that last succeeded for each role.
_LAST_USED: dict[str, dict[str, Any]] = {}
_LAST_USED_LOCK = Lock()


def _record_last_used(role: str, provider_key: str, model_name: str) -> None:
    with _LAST_USED_LOCK:
        _LAST_USED[role] = {
            "provider": provider_key,
            "model": model_name,
            "timestamp": time.time(),
        }


def get_last_used_models() -> Dict[str, dict[str, Any]]:
    """Return a shallow copy of the last model that succeeded for each role."""
    with _LAST_USED_LOCK:
        return {k: dict(v) for k, v in _LAST_USED.items()}


def _is_rate_limit_error(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    return (
        "ratelimit" in name
        or "429" in msg
        or "rate limit" in msg
        or "quota" in msg
        or "resource_exhausted" in msg
        or "too many requests" in msg
        or "503" in msg
        or "overloaded" in msg
    )


def _extract_retry_after(exc: Exception) -> float:
    msg = str(exc)
    m = re.search(r"retry[- ]after[:\s]+(\d+(?:\.\d+)?)", msg, re.IGNORECASE)
    if m:
        try:
            return max(5.0, min(float(m.group(1)), 300.0))
        except ValueError:
            pass
    return DEFAULT_RATE_LIMIT_COOLDOWN_SEC


def _mark_cooldown(provider_key: str, model_name: str, exc: Exception) -> Optional[float]:
    if not _is_rate_limit_error(exc):
        return None
    seconds = _extract_retry_after(exc)
    until = time.monotonic() + seconds
    with _COOLDOWN_LOCK:
        _COOLDOWNS[(provider_key, model_name)] = until
    logger.warning(
        "Rate-limit cooldown activated: %s (%s) paused for %.0fs",
        provider_key,
        model_name,
        seconds,
    )
    return seconds


def _order_by_health(chain: List[Tuple[str, str, ChatOpenAI]]) -> List[Tuple[str, str, ChatOpenAI]]:
    """Put healthy providers first in priority order; keep cooling-down ones at the end (soonest first)."""
    now = time.monotonic()
    healthy: List[Tuple[str, str, ChatOpenAI]] = []
    cooling: List[Tuple[float, Tuple[str, str, ChatOpenAI]]] = []
    with _COOLDOWN_LOCK:
        for item in chain:
            key = (item[0], item[1])
            until = _COOLDOWNS.get(key, 0.0)
            if until > now:
                cooling.append((until, item))
            else:
                _COOLDOWNS.pop(key, None)
                healthy.append(item)
    cooling.sort(key=lambda pair: pair[0])
    return healthy + [item for _, item in cooling]


def get_cooldown_status() -> Dict[str, float]:
    """Return active cooldowns as {'provider/model': seconds_remaining}."""
    now = time.monotonic()
    active: Dict[str, float] = {}
    with _COOLDOWN_LOCK:
        for (prov, model), until in list(_COOLDOWNS.items()):
            remaining = until - now
            if remaining > 0:
                active[f"{prov}/{model}"] = round(remaining, 1)
            else:
                _COOLDOWNS.pop((prov, model), None)
    return active


def clear_cooldowns() -> None:
    """Clear all rate-limit cooldowns (useful for tests)."""
    with _COOLDOWN_LOCK:
        _COOLDOWNS.clear()


def _get_or_create_client(
    provider_key: str,
    model_name: str,
    api_key: str,
    base_url: str,
    *,
    temperature: float,
    timeout: float,
    max_retries: int,
    max_tokens: Optional[int],
) -> ChatOpenAI:
    cache_key = (
        provider_key,
        model_name,
        base_url,
        temperature,
        timeout,
        max_retries,
        max_tokens,
    )
    with _CACHE_LOCK:
        client = _CLIENT_CACHE.get(cache_key)
        if client is None:
            kwargs: dict[str, Any] = {
                "model": model_name,
                "api_key": api_key,
                "temperature": temperature,
                "timeout": timeout,
                "max_retries": max_retries,
            }
            if base_url:
                kwargs["base_url"] = base_url
            if max_tokens is not None:
                kwargs["max_tokens"] = max_tokens
            client = ChatOpenAI(**kwargs)
            _CLIENT_CACHE[cache_key] = client
        return client


class FallbackChatLLM:
    """Proxy wrapping a per-role chain of ChatOpenAI clients with mid-run rate-limit switching.

    When any (provider, model) hits 429/rate-limit/quota mid-run, it enters a temporary
    process-wide cooldown so concurrent workers immediately route to the next healthy model.
    """

    def __init__(self, role: str, chain: List[Tuple[str, str, ChatOpenAI]]) -> None:
        self.role = role
        self.chain = chain  # list of (provider_key, model_name, ChatOpenAI)

    @property
    def model_name(self) -> str:
        return _order_by_health(self.chain)[0][1]

    @property
    def provider_names(self) -> List[str]:
        return [p for p, _, _ in _order_by_health(self.chain)]

    def invoke(self, input_data: Any, config: Any = None, **kwargs: Any) -> Any:
        last_exc: Optional[Exception] = None
        for loop_idx in range(DEFAULT_FALLBACK_LOOPS):
            ordered = _order_by_health(self.chain)
            for idx, (provider_key, model_name, client) in enumerate(ordered):
                try:
                    result = client.invoke(input_data, config=config, **kwargs)
                    _record_last_used(self.role, provider_key, model_name)
                    return result
                except Exception as exc:
                    last_exc = exc
                    _mark_cooldown(provider_key, model_name, exc)
                    if idx + 1 < len(ordered):
                        nxt_prov, nxt_model, _ = ordered[idx + 1]
                        logger.warning(
                            "LLM switch [%s pass %d/%d]: %s (%s) failed (%s: %s) -> switching to %s (%s)",
                            self.role,
                            loop_idx + 1,
                            DEFAULT_FALLBACK_LOOPS,
                            provider_key,
                            model_name,
                            type(exc).__name__,
                            str(exc)[:180],
                            nxt_prov,
                            nxt_model,
                        )
            if loop_idx + 1 < DEFAULT_FALLBACK_LOOPS:
                logger.warning(
                    "LLM loop [%s]: pass %d/%d exhausted; looping provider list again in %.1fs",
                    self.role,
                    loop_idx + 1,
                    DEFAULT_FALLBACK_LOOPS,
                    FALLBACK_LOOP_DELAY_SEC,
                )
                time.sleep(FALLBACK_LOOP_DELAY_SEC)
        assert last_exc is not None
        raise last_exc

    def stream(self, input_data: Any, config: Any = None, **kwargs: Any) -> Iterator[Any]:
        last_exc: Optional[Exception] = None
        for loop_idx in range(DEFAULT_FALLBACK_LOOPS):
            ordered = _order_by_health(self.chain)
            for idx, (provider_key, model_name, client) in enumerate(ordered):
                yielded_any = False
                try:
                    for chunk in client.stream(input_data, config=config, **kwargs):
                        if not yielded_any:
                            _record_last_used(self.role, provider_key, model_name)
                        yielded_any = True
                        yield chunk
                    return
                except Exception as exc:
                    last_exc = exc
                    _mark_cooldown(provider_key, model_name, exc)
                    if yielded_any:
                        raise
                    if idx + 1 < len(ordered):
                        nxt_prov, nxt_model, _ = ordered[idx + 1]
                        logger.warning(
                            "LLM stream switch [%s pass %d/%d]: %s (%s) failed before first token (%s) -> switching to %s (%s)",
                            self.role,
                            loop_idx + 1,
                            DEFAULT_FALLBACK_LOOPS,
                            provider_key,
                            model_name,
                            type(exc).__name__,
                            nxt_prov,
                            nxt_model,
                        )
            if loop_idx + 1 < DEFAULT_FALLBACK_LOOPS:
                logger.warning(
                    "LLM stream loop [%s]: pass %d/%d exhausted; looping again in %.1fs",
                    self.role,
                    loop_idx + 1,
                    DEFAULT_FALLBACK_LOOPS,
                    FALLBACK_LOOP_DELAY_SEC,
                )
                time.sleep(FALLBACK_LOOP_DELAY_SEC)
        assert last_exc is not None
        raise last_exc

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:
        role = self.role
        # Pre-build structured runnables per provider so invalid providers are skipped immediately.
        built: List[Tuple[str, str, Any]] = []
        last_err: Optional[Exception] = None
        for provider_key, model_name, client in self.chain:
            try:
                built.append((provider_key, model_name, client.with_structured_output(schema, **kwargs)))
            except Exception as exc:
                last_err = exc
                logger.warning(
                    "Structured output unavailable on [%s] %s (%s): %s",
                    role,
                    provider_key,
                    model_name,
                    exc,
                )
        if not built:
            raise last_err or RuntimeError(
                f"No configured provider for role '{role}' supports structured output."
            )

        def _invoke_with_health(input_data: Any, config: Any = None) -> Any:
            last_exc: Optional[Exception] = None
            for loop_idx in range(DEFAULT_FALLBACK_LOOPS):
                ordered = _order_by_health(built)
                for idx, (provider_key, model_name, runnable) in enumerate(ordered):
                    try:
                        result = runnable.invoke(input_data, config=config)
                        _record_last_used(role, provider_key, model_name)
                        return result
                    except Exception as exc:
                        last_exc = exc
                        _mark_cooldown(provider_key, model_name, exc)
                        if idx + 1 < len(ordered):
                            nxt_prov, nxt_model, _ = ordered[idx + 1]
                            logger.warning(
                                "Structured LLM switch [%s pass %d/%d]: %s (%s) failed (%s: %s) -> switching to %s (%s)",
                                role,
                                loop_idx + 1,
                                DEFAULT_FALLBACK_LOOPS,
                                provider_key,
                                model_name,
                                type(exc).__name__,
                                str(exc)[:180],
                                nxt_prov,
                                nxt_model,
                            )
                if loop_idx + 1 < DEFAULT_FALLBACK_LOOPS:
                    logger.warning(
                        "Structured LLM loop [%s]: pass %d/%d exhausted; looping again in %.1fs",
                        role,
                        loop_idx + 1,
                        DEFAULT_FALLBACK_LOOPS,
                        FALLBACK_LOOP_DELAY_SEC,
                    )
                    time.sleep(FALLBACK_LOOP_DELAY_SEC)
            assert last_exc is not None
            raise last_exc

        return RunnableLambda(_invoke_with_health)


def get_available_providers(role: str = "text_gen") -> List[dict[str, Any]]:
    """Return non-secret metadata for configured providers for `role` in live health order."""
    cooldowns = get_cooldown_status()
    rows: List[dict[str, Any]] = []
    for cfg, _, base_url, model_name in get_configured_providers(role):
        cd = cooldowns.get(f"{cfg.key}/{model_name}", 0.0)
        rows.append(
            {
                "provider": cfg.key,
                "model": model_name,
                "base_url": base_url,
                "cooldown_sec": cd,
            }
        )
    # Show healthy providers first, matching actual runtime routing order.
    healthy = [r for r in rows if not r["cooldown_sec"]]
    cooling = sorted([r for r in rows if r["cooldown_sec"]], key=lambda r: r["cooldown_sec"])
    return healthy + cooling


def get_chat_llm(
    role: str = "text_gen",
    *,
    model: Optional[str] = None,
    temperature: float = 0.0,
    timeout: float = 90.0,
    max_retries: int = 1,
    max_tokens: Optional[int] = None,
) -> Any:
    """Return a cached ChatOpenAI client or FallbackChatLLM chain for `role`.

    Automatically skips any provider whose API key is blank in .env.
    """
    configured = get_configured_providers(role, model_override=model)
    if not configured:
        keys = ", ".join(cfg.api_key_env for cfg in LLM_PROVIDERS.values())
        raise RuntimeError(f"No LLM API key configured. Set at least one in .env: {keys}")

    chain: List[Tuple[str, str, ChatOpenAI]] = [
        (
            cfg.key,
            model_name,
            _get_or_create_client(
                cfg.key,
                model_name,
                api_key,
                base_url,
                temperature=temperature,
                timeout=timeout,
                max_retries=max_retries,
                max_tokens=max_tokens,
            ),
        )
        for cfg, api_key, base_url, model_name in configured
    ]

    if len(chain) == 1:
        return chain[0][2]
    return FallbackChatLLM(role=role, chain=chain)


def clear_llm_cache() -> None:
    """Clear cached LLM clients (useful after rotating env vars in tests)."""
    with _CACHE_LOCK:
        _CLIENT_CACHE.clear()

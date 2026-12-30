"""Shared LangGraph checkpointer factory (SQLite durable default) and state inspection helpers."""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
from threading import Lock
from typing import Any, Dict, List, Optional

from langgraph.checkpoint.memory import InMemorySaver

ROOT_DIR = Path(__file__).resolve().parent.parent
CHECKPOINTER_BACKEND = (os.getenv("CHECKPOINTER_BACKEND") or "sqlite").strip().lower()
CHECKPOINT_DB_PATH = Path(
    (os.getenv("CHECKPOINT_DB_PATH") or str(ROOT_DIR / "checkpoints.sqlite")).strip()
)

_CHECKPOINTER = None
_SQLITE_CONN = None
_LOCK = Lock()


def get_checkpointer():
    """Return the singleton LangGraph checkpointer configured by CHECKPOINTER_BACKEND.

    Defaults to durable SQLite (`langgraph-checkpoint-sqlite`) so checkpoints survive
    local server restarts. Set CHECKPOINTER_BACKEND=memory for ephemeral in-RAM runs.
    Note: Render Free uses ephemeral disk — use external Postgres for deploy persistence.
    """
    global _CHECKPOINTER, _SQLITE_CONN
    with _LOCK:
        if _CHECKPOINTER is not None:
            return _CHECKPOINTER
        if CHECKPOINTER_BACKEND == "sqlite":
            from langgraph.checkpoint.sqlite import SqliteSaver

            CHECKPOINT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
            _SQLITE_CONN = sqlite3.connect(str(CHECKPOINT_DB_PATH), check_same_thread=False)
            saver = SqliteSaver(_SQLITE_CONN)
            saver.setup()
            _CHECKPOINTER = saver
            return _CHECKPOINTER
        if CHECKPOINTER_BACKEND == "memory":
            _CHECKPOINTER = InMemorySaver()
            return _CHECKPOINTER
        raise RuntimeError(
            f"Unsupported or uninstalled CHECKPOINTER_BACKEND='{CHECKPOINTER_BACKEND}'. "
            "Available backends: 'sqlite' (default), 'memory'. Install "
            "langgraph-checkpoint-postgres for Postgres persistence."
        )


def _to_json_safe(value: Any, *, max_str: int = 1200, max_items: int = 40) -> Any:
    """Convert LangGraph state values (including Pydantic models) into JSON-safe objects."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        if len(value) > max_str:
            return f"{value[:max_str]}… [truncated, {len(value)} chars total]"
        return value
    if hasattr(value, "model_dump"):
        return _to_json_safe(value.model_dump(), max_str=max_str, max_items=max_items)
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            if k == "source_doc_text" and isinstance(v, str) and len(v) > 300:
                out[k] = f"{v[:300]}… [{len(v)} chars total]"
            else:
                out[str(k)] = _to_json_safe(v, max_str=max_str, max_items=max_items)
        return out
    if isinstance(value, (list, tuple, set)):
        seq = list(value)
        clipped = [_to_json_safe(item, max_str=max_str, max_items=max_items) for item in seq[:max_items]]
        if len(seq) > max_items:
            clipped.append(f"… [{len(seq) - max_items} more items]")
        return clipped
    return str(value)


def serialize_snapshot(snapshot: Any) -> Dict[str, Any]:
    """Serialize a LangGraph StateSnapshot for inspection endpoints."""
    cfg = getattr(snapshot, "config", None) or {}
    configurable = cfg.get("configurable", {}) if isinstance(cfg, dict) else {}
    parent = getattr(snapshot, "parent_config", None) or {}
    parent_cfg = parent.get("configurable", {}) if isinstance(parent, dict) else {}
    values = getattr(snapshot, "values", None) or {}
    next_nodes = list(getattr(snapshot, "next", None) or ())
    metadata = getattr(snapshot, "metadata", None) or {}
    created_at = getattr(snapshot, "created_at", None)
    return {
        "thread_id": configurable.get("thread_id"),
        "checkpoint_id": configurable.get("checkpoint_id"),
        "parent_checkpoint_id": parent_cfg.get("checkpoint_id"),
        "created_at": created_at,
        "next": next_nodes,
        "metadata": _to_json_safe(metadata, max_str=300),
        "values": _to_json_safe(values),
    }


def inspect_thread_state(graph_app: Any, thread_id: str) -> Optional[Dict[str, Any]]:
    """Return the latest checkpoint snapshot for a thread, or None if not found."""
    cfg = {"configurable": {"thread_id": thread_id}}
    snap = graph_app.get_state(cfg)
    if not snap or (not getattr(snap, "values", None) and not getattr(snap, "created_at", None)):
        return None
    return serialize_snapshot(snap)


def inspect_thread_history(graph_app: Any, thread_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    """Return checkpoint snapshots for a thread (newest first), capped at `limit`."""
    safe_limit = max(1, min(int(limit or 20), 100))
    cfg = {"configurable": {"thread_id": thread_id}}
    items: List[Dict[str, Any]] = []
    for snap in graph_app.get_state_history(cfg):
        items.append(serialize_snapshot(snap))
        if len(items) >= safe_limit:
            break
    return items

"""Web search tool: keyless Keenable primary with optional monthly-capped Tavily fallback."""

from contextlib import closing
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import sqlite3
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
logger = logging.getLogger(__name__)


def reserve_tavily_request():
    """Atomically reserve one monthly Tavily request under the configured cap."""
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    cap = max(0, min(1000, int(os.getenv("TAVILY_MONTHLY_LIMIT", "900"))))
    database = os.getenv("TAVILY_USAGE_DB", str(ROOT_DIR / "tavily_usage.sqlite3"))
    with closing(sqlite3.connect(database, timeout=5)) as connection:
        with connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS usage (month TEXT PRIMARY KEY, requests INTEGER NOT NULL)"
            )
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT requests FROM usage WHERE month = ?", (month,)
            ).fetchone()
            if (row[0] if row else 0) >= cap:
                return False
            connection.execute(
                "INSERT INTO usage VALUES (?, 1) ON CONFLICT(month) DO UPDATE SET requests=requests+1",
                (month,),
            )
            return True


def keenable_search(query, max_results=5):
    """Search the web via keyless Keenable public API."""
    payload = json.dumps({"query": query, "max_results": max_results}).encode("utf-8")
    req = Request(
        "https://api.keenable.ai/v1/search/public",
        data=payload,
        headers={"Content-Type": "application/json", "X-Keenable-Title": "QueryLab"},
    )
    with urlopen(req, timeout=12) as response:
        items = json.load(response).get("results", [])
    return [
        {
            "title": item.get("title"),
            "url": item.get("url"),
            "content": item.get("snippet") or item.get("description") or "",
        }
        for item in items
        if isinstance(item, dict)
    ]


def tavily_search(query, max_results=5):
    """Search the web via optional monthly-capped Tavily API."""
    key = os.getenv("TAVILY_API_KEY", "").strip()
    if not key or not reserve_tavily_request():
        return []
    payload = json.dumps(
        {
            "query": query,
            "search_depth": "basic",
            "max_results": max_results,
            "include_answer": False,
            "auto_parameters": False,
        }
    ).encode()
    req = Request(
        "https://api.tavily.com/search",
        data=payload,
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
    )
    with urlopen(req, timeout=8) as response:
        return json.load(response).get("results", [])


def web_search(query, max_results=5):
    """Global default: capped Tavily primary (when key is set), keyless Keenable fallback."""
    try:
        items = tavily_search(query, max_results=max_results)
        if items:
            return items, "Tavily"
    except Exception as exc:
        logger.warning("Tavily search failed: %s; trying Keenable fallback", type(exc).__name__)

    keenable_rate_limited = False
    try:
        results = keenable_search(query, max_results=max_results)
        if results:
            return results, "Keenable"
    except HTTPError as exc:
        logger.warning("Keenable search returned HTTP %s", exc.code)
        if exc.code == 429:
            keenable_rate_limited = True
    except Exception as exc:
        logger.warning("Keenable search failed: %s", type(exc).__name__)

    return [], ("Keenable rate limit reached" if keenable_rate_limited else "Web search unavailable")

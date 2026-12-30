"""Wikipedia search tool using the keyless public MediaWiki API."""

import html as html_lib
import json
import logging
import re
from urllib.parse import quote
from urllib.request import Request, urlopen

USER_AGENT = "QueryLab/0.1 (RAG prototype; local research tool)"
logger = logging.getLogger(__name__)


def wikipedia_search(query, max_results=3):
    """Fetch encyclopedic intro extracts from Wikipedia's keyless public API."""
    headers = {"User-Agent": USER_AGENT}
    try:
        search_url = (
            "https://en.wikipedia.org/w/api.php?action=query&list=search"
            f"&srsearch={quote(query)}&srlimit={max_results}&format=json&utf8=1"
        )
        with urlopen(Request(search_url, headers=headers), timeout=10) as response:
            hits = json.load(response).get("query", {}).get("search", [])
        if not hits:
            return [], "Wikipedia"
        page_ids = [str(h["pageid"]) for h in hits if "pageid" in h]
        extracts = {}
        if page_ids:
            ext_url = (
                "https://en.wikipedia.org/w/api.php?action=query&prop=extracts"
                f"&exintro=1&explaintext=1&pageids={'|'.join(page_ids)}&format=json&utf8=1"
            )
            with urlopen(Request(ext_url, headers=headers), timeout=10) as response:
                pages = json.load(response).get("query", {}).get("pages", {})
            for pid, pdata in pages.items():
                extracts[str(pid)] = (pdata.get("extract") or "").strip()
        results = []
        for h in hits:
            pid = str(h.get("pageid", ""))
            title = h.get("title") or "Wikipedia"
            snippet = re.sub(r"<[^>]+>", "", html_lib.unescape(h.get("snippet") or "")).strip()
            text = extracts.get(pid) or snippet
            if not text:
                continue
            url = (
                f"https://en.wikipedia.org/?curid={pid}"
                if pid
                else f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
            )
            results.append({"title": f"Wikipedia: {title}", "url": url, "content": text[:1800]})
        return results, "Wikipedia"
    except Exception as exc:
        logger.warning("Wikipedia search failed: %s", type(exc).__name__)
        return [], "Wikipedia unavailable"

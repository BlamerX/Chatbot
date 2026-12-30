"""ArXiv preprint search tool with automatic keyless OpenAlex fallback."""

import json
import logging
from urllib.error import HTTPError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree

USER_AGENT = "QueryLab/0.1 (RAG prototype; local research tool)"
logger = logging.getLogger(__name__)


def _reconstruct_openalex_abstract(inverted_index):
    if not isinstance(inverted_index, dict):
        return ""
    positions = []
    for word, idxs in inverted_index.items():
        if isinstance(word, str) and isinstance(idxs, list):
            for pos in idxs:
                if isinstance(pos, int):
                    positions.append((pos, word))
    positions.sort(key=lambda item: item[0])
    return " ".join(word for _, word in positions).strip()


def arxiv_search(query, max_results=3):
    """Search ArXiv preprints, automatically falling back to keyless OpenAlex on errors/429."""
    headers = {"User-Agent": USER_AGENT}
    arxiv_code = None
    try:
        url = (
            "https://export.arxiv.org/api/query"
            f"?search_query=all:{quote(query)}&start=0&max_results={max_results}"
        )
        with urlopen(Request(url, headers=headers), timeout=10) as response:
            raw = response.read()
        root = ElementTree.fromstring(raw)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        results = []
        for entry in root.findall("a:entry", ns):
            title = " ".join(entry.findtext("a:title", default="", namespaces=ns).split())
            summary = " ".join(entry.findtext("a:summary", default="", namespaces=ns).split())
            link = entry.findtext("a:id", default="", namespaces=ns).strip()
            published = entry.findtext("a:published", default="", namespaces=ns)[:10]
            if not summary or urlparse(link).scheme not in {"http", "https"}:
                continue
            prefix = f"Published {published}. " if published else ""
            results.append(
                {"title": f"ArXiv: {title or link}", "url": link, "content": (prefix + summary)[:1800]}
            )
        if results:
            return results, "ArXiv"
    except HTTPError as exc:
        arxiv_code = exc.code
        logger.warning("ArXiv search returned HTTP %s; trying OpenAlex fallback", exc.code)
    except Exception as exc:
        logger.warning("ArXiv search failed: %s; trying OpenAlex fallback", type(exc).__name__)
    try:
        url = f"https://api.openalex.org/works?search={quote(query)}&per-page={max_results}"
        with urlopen(Request(url, headers=headers), timeout=10) as response:
            items = json.load(response).get("results", [])
        results = []
        for item in items:
            if not isinstance(item, dict):
                continue
            title = (item.get("title") or "").strip()
            abstract = _reconstruct_openalex_abstract(item.get("abstract_inverted_index"))
            link = (item.get("doi") or item.get("id") or "").strip()
            year = item.get("publication_year")
            if not abstract or urlparse(link).scheme not in {"http", "https"}:
                continue
            prefix = f"Published {year}. " if year else ""
            results.append(
                {"title": f"Paper: {title or link}", "url": link, "content": (prefix + abstract)[:1800]}
            )
        if results:
            label = (
                f"OpenAlex (ArXiv HTTP {arxiv_code} fallback)"
                if arxiv_code
                else "OpenAlex (ArXiv fallback)"
            )
            return results, label
    except Exception as exc:
        logger.warning("OpenAlex fallback failed: %s", type(exc).__name__)
    return [], ("ArXiv rate limit reached" if arxiv_code == 429 else "ArXiv unavailable")

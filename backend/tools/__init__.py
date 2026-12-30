"""QueryLab tool modules — add new RAG, search, and agentic tools here."""

from backend.tools.arxiv import arxiv_search
from backend.tools.deep_research import build_research_brief
from backend.tools.documents import (
    SAMPLE_DOCS_DIR,
    extract_document,
    list_sample_documents,
    load_example_documents,
    load_sample_document,
)
from backend.tools.web_search import reserve_tavily_request, web_search
from backend.tools.wikipedia import wikipedia_search

__all__ = [
    "SAMPLE_DOCS_DIR",
    "arxiv_search",
    "build_research_brief",
    "extract_document",
    "list_sample_documents",
    "load_example_documents",
    "load_sample_document",
    "reserve_tavily_request",
    "web_search",
    "wikipedia_search",
]

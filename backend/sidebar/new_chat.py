"""Sidebar agent: New Chat (default Hybrid RAG / BM25 conversational workflow)."""


def run_new_chat(data):
    """Execute the default conversational RAG search workflow."""
    from backend.retrieval import run_search

    return run_search(data)

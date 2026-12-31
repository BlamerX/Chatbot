"""Main LangGraph definition for the CampusX-style Blog Writing Agent."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Tuple

from uuid import uuid4

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph

from backend import jobs
from backend.checkpointer import get_checkpointer

from backend.sidebar.blog_writer.nodes import (
    fanout,
    orchestrator_node,
    research_node,
    route_next,
    router_node,
    worker_node,
)
from backend.sidebar.blog_writer.reducer import reducer_subgraph
from backend.sidebar.blog_writer.schemas import BlogRequest, State

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
load_dotenv(ROOT_DIR / ".env")

g = StateGraph(State)
g.add_node("router", router_node)
g.add_node("research", research_node)
g.add_node("orchestrator", orchestrator_node)
g.add_node("worker", worker_node)
g.add_node("reducer", reducer_subgraph)

g.add_edge(START, "router")
g.add_conditional_edges("router", route_next, {"research": "research", "orchestrator": "orchestrator"})
g.add_edge("research", "orchestrator")
g.add_conditional_edges("orchestrator", fanout, ["worker"])
g.add_edge("worker", "reducer")
g.add_edge("reducer", END)

app = g.compile(checkpointer=get_checkpointer())


def build_initial_state(
    topic: str,
    as_of: Optional[str] = None,
    blog_options: Optional[dict] = None,
    documents: Optional[list] = None,
) -> Dict[str, Any]:
    """Build the initial State dict matching CampusX's blog-writing-agent inputs."""
    request = BlogRequest(topic=topic, as_of=as_of or date.today(), options=blog_options or {})
    opts = request.options
    source_mode = opts.source_mode
    doc_name = ""
    doc_text = ""
    if source_mode == "document":
        if not isinstance(documents, list) or not documents or not isinstance(documents[0], dict):
            raise ValueError("Select a readable document for document-only blog generation.")
        first = documents[0]
        doc_name = str(first.get("name") or "Uploaded document")
        doc_text = first.get("text")
        if not isinstance(doc_text, str) or not doc_text.strip() or len(doc_text) > 1_000_000:
            raise ValueError("The selected document must contain between 1 and 1,000,000 characters.")
    return {
        "topic": request.topic,
        "mode": "document" if source_mode == "document" else "",
        "needs_research": False,
        "queries": [],
        "evidence": [],
        "plan": None,
        "as_of": request.as_of.isoformat(),
        "recency_days": 7,
        "max_results_per_query": 5,
        "source_mode": source_mode,
        "source_doc_name": doc_name,
        "source_doc_text": doc_text,
        "preferred_tone": opts.tone,
        "preferred_length": opts.length,
        "sections": [],
        "merged_md": "",
        "md_with_placeholders": "",
        "image_specs": [],
        "final": "",
    }


def run_blog_writer(
    topic: str,
    as_of: Optional[str] = None,
    blog_options: Optional[dict] = None,
    documents: Optional[list] = None,
    thread_id: Optional[str] = None,
) -> dict:
    """Run the compiled Blog Writer LangGraph workflow synchronously and return final state."""
    tid = thread_id.strip() if isinstance(thread_id, str) and thread_id.strip() else f"blog-{uuid4().hex[:12]}"
    inputs = build_initial_state(
        topic=topic, as_of=as_of, blog_options=blog_options, documents=documents
    )
    return app.invoke(inputs, config={"configurable": {"thread_id": tid}, "max_concurrency": 2})


def stream_blog_writer(
    topic: str,
    as_of: Optional[str] = None,
    blog_options: Optional[dict] = None,
    documents: Optional[list] = None,
    thread_id: Optional[str] = None,
) -> Iterator[Tuple[str, dict]]:
    """Yield (node_name, update_dict) events while executing the Blog Writer graph."""
    tid = thread_id.strip() if isinstance(thread_id, str) and thread_id.strip() else f"blog-{uuid4().hex[:12]}"
    inputs = build_initial_state(
        topic=topic, as_of=as_of, blog_options=blog_options, documents=documents
    )
    for event in app.stream(inputs, config={"configurable": {"thread_id": tid}, "max_concurrency": 2}, stream_mode="updates", subgraphs=True):
        jobs.check({"configurable": {"thread_id": tid}})
        if isinstance(event, tuple):
            _, event = event
        if isinstance(event, dict):
            for node_name, update in event.items():
                yield node_name, update if isinstance(update, dict) else {}

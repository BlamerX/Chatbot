"""Main LangGraph definition for the Game-Based Quiz Studio."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Tuple
from uuid import uuid4

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph

from backend import jobs
from backend.checkpointer import get_checkpointer
from backend.sidebar.quiz_studio.nodes import generate_quiz_node, retrieve_node
from backend.sidebar.quiz_studio.schemas import QuizRequest, QuizState

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
load_dotenv(ROOT_DIR / ".env")

g = StateGraph(QuizState)
g.add_node("retrieve", retrieve_node)
g.add_node("generate_quiz", generate_quiz_node)

g.add_edge(START, "retrieve")
g.add_edge("retrieve", "generate_quiz")
g.add_edge("generate_quiz", END)

app = g.compile(checkpointer=get_checkpointer())


def build_initial_state(
    topic: str,
    quiz_options: Optional[dict] = None,
    documents: Optional[list] = None,
) -> Dict[str, Any]:
    """Build the initial QuizState dict from validated request inputs."""
    request = QuizRequest(
        topic=topic,
        options=quiz_options or {},
    )
    opts = request.options
    source_mode = opts.source_mode
    doc_name = ""
    doc_text = ""
    if source_mode == "document":
        if not isinstance(documents, list) or not documents or not isinstance(documents[0], dict):
            raise ValueError("Select a readable document for document-only quiz generation.")
        first = documents[0]
        doc_name = str(first.get("name") or "Uploaded document")
        doc_text = first.get("text")
        if not isinstance(doc_text, str) or not doc_text.strip() or len(doc_text) > 1_000_000:
            raise ValueError("The selected document must contain between 1 and 1,000,000 characters.")
    return {
        "topic": request.topic,
        "source_mode": source_mode,
        "source_doc_name": doc_name,
        "source_doc_text": doc_text,
        "num_questions": opts.num_questions,
        "difficulty": opts.difficulty,
        "missed_concepts": [item.model_dump() for item in opts.missed_concepts],
        "mode": source_mode,
        "evidence": [],
        "deck": None,
        "used_fallback": False,
        "markdown_summary": "",
        "final": "",
    }


def run_quiz_studio(
    topic: str,
    quiz_options: Optional[dict] = None,
    documents: Optional[list] = None,
    thread_id: Optional[str] = None,
) -> dict:
    """Run the compiled Quiz Studio LangGraph workflow synchronously and return final state."""
    tid = (
        thread_id.strip()
        if isinstance(thread_id, str) and thread_id.strip()
        else f"quiz-{uuid4().hex[:12]}"
    )
    inputs = build_initial_state(
        topic=topic, quiz_options=quiz_options, documents=documents
    )
    return app.invoke(inputs, config={"configurable": {"thread_id": tid}})


def stream_quiz_studio(
    topic: str,
    quiz_options: Optional[dict] = None,
    documents: Optional[list] = None,
    thread_id: Optional[str] = None,
) -> Iterator[Tuple[str, dict]]:
    """Yield (node_name, update_dict) events while executing the Quiz Studio graph."""
    tid = (
        thread_id.strip()
        if isinstance(thread_id, str) and thread_id.strip()
        else f"quiz-{uuid4().hex[:12]}"
    )
    inputs = build_initial_state(
        topic=topic, quiz_options=quiz_options, documents=documents
    )
    for event in app.stream(
        inputs,
        config={"configurable": {"thread_id": tid}},
        stream_mode="updates",
    ):
        jobs.check({"configurable": {"thread_id": tid}})
        if isinstance(event, dict):
            for node_name, update in event.items():
                yield node_name, update if isinstance(update, dict) else {}

"""Orchestrator delegating QueryLab workflows to checkpointed LangGraph graphs."""

import logging
import math
import time
from uuid import uuid4

from backend.jobs import JobCancelled
from backend.rag_graph import (
    QUERY_STOPWORDS,
    SAMPLE,
    TASK_STOPWORDS,
    rag_graph_app,
    run_rag_graph,
    stream_rag_graph,
)
from backend.sidebar.blog_writer import run_blog_writer
from backend.sidebar.slide_deck import run_slide_deck
from backend.sidebar.quiz_studio import run_quiz_studio

__all__ = [
    "QUERY_STOPWORDS",
    "SAMPLE",
    "TASK_STOPWORDS",
    "rag_graph_app",
    "run_rag_graph",
    "run_search",
    "stream_rag_graph",
]


def run_search(data):
    """Execute search/task logic through LangGraph and return (payload_dict, status_code)."""
    started = time.perf_counter()
    if not isinstance(data, dict):
        return {"error": "Expected a JSON object."}, 400
    query = data.get("query")
    if not isinstance(query, str) or not query.strip() or len(query) > 1000:
        return {"error": "Enter a question of up to 1,000 characters."}, 400

    task = data.get("task")
    if task not in (None, "compare", "summarize", "blog", "slides", "quiz", "research"):
        return {"error": "Unsupported task."}, 400

    # Standalone CampusX LangGraph Blog Writer — checkpointed under blog-* thread IDs.
    if task == "blog":
        raw_tid = data.get("thread_id")
        tid = raw_tid.strip() if isinstance(raw_tid, str) and raw_tid.strip() else f"blog-{uuid4().hex[:12]}"
        try:
            state = run_blog_writer(
                query,
                blog_options=data.get("blog_options"),
                documents=data.get("documents"),
                thread_id=tid,
            )
        except JobCancelled:
            raise
        except Exception as exc:
            logging.getLogger(__name__).exception("Blog writer failed")
            return {
                "error": f"Blog writer unavailable: {exc}",
                "thread_id": tid,
            }, 503
        answer = state.get("final") or state.get("merged_md") or ""
        evidence = state.get("evidence") or []
        results = []
        for idx, item in enumerate(evidence, start=1):
            d = item.model_dump() if hasattr(item, "model_dump") else (item if isinstance(item, dict) else {})
            url = d.get("url") or ""
            if not url:
                continue
            results.append(
                {
                    "id": idx,
                    "text": d.get("snippet") or d.get("title") or url,
                    "source": d.get("title") or url,
                    "url": url,
                    "provider": d.get("source") or "Web",
                    "score": 0.0,
                }
            )
        plan = state.get("plan")
        plan_dict = plan.model_dump() if hasattr(plan, "model_dump") else (plan if isinstance(plan, dict) else {})
        usage = {
            "input_tokens": math.ceil(len(query) / 4),
            "output_tokens": math.ceil(len(answer) / 4),
            "estimated": True,
        }
        mode = state.get("mode") or "closed_book"
        return {
            "thread_id": tid,
            "answer": answer,
            "results": results,
            "usage": usage,
            "task": "blog",
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            "web_status": f"Blog mode: {mode} · {len(results)} evidence sources" if state.get("needs_research") else f"Blog mode: {mode} (no web research needed)",
            "wiki_status": "",
            "arxiv_status": "",
            "blog_meta": {
                "title": plan_dict.get("blog_title"),
                "blog_kind": plan_dict.get("blog_kind"),
                "mode": mode,
                "needs_research": bool(state.get("needs_research")),
                "tasks_count": len(plan_dict.get("tasks") or []),
                "images_planned": len(state.get("image_specs") or []),
            },
        }, 200

    # Standalone Slide Deck Studio LangGraph workflow — checkpointed under slides-* thread IDs.
    if task == "slides":
        raw_tid = data.get("thread_id")
        tid = raw_tid.strip() if isinstance(raw_tid, str) and raw_tid.strip() else f"slides-{uuid4().hex[:12]}"
        slide_options = data.get("slide_options") if isinstance(data.get("slide_options"), dict) else {}
        try:
            state = run_slide_deck(
                query,
                slide_options=slide_options,
                documents=data.get("documents"),
                thread_id=tid,
            )
        except JobCancelled:
            raise
        except Exception as exc:
            logging.getLogger(__name__).exception("Slide deck studio failed")
            return {
                "error": f"Slide deck studio unavailable: {exc}",
                "thread_id": tid,
            }, 503
        answer = state.get("final") or state.get("deck_md") or ""
        evidence = state.get("evidence") or []
        results = []
        for idx, item in enumerate(evidence, start=1):
            d = item.model_dump() if hasattr(item, "model_dump") else (item if isinstance(item, dict) else {})
            url = d.get("url") or ""
            if not url:
                continue
            results.append(
                {
                    "id": idx,
                    "text": d.get("snippet") or d.get("title") or url,
                    "source": d.get("title") or url,
                    "url": url,
                    "provider": d.get("source") or "Web",
                    "score": 0.0,
                }
            )
        plan = state.get("plan")
        plan_dict = plan.model_dump() if hasattr(plan, "model_dump") else (plan if isinstance(plan, dict) else {})
        usage = {
            "input_tokens": math.ceil(len(query) / 4),
            "output_tokens": math.ceil(len(answer) / 4),
            "estimated": True,
        }
        mode = state.get("mode") or "closed_book"
        assembled = state.get("assembled_slides") or []
        return {
            "thread_id": tid,
            "answer": answer,
            "results": results,
            "usage": usage,
            "task": "slides",
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            "web_status": f"Slide mode: {mode} · {len(results)} evidence sources" if state.get("needs_research") else f"Slide mode: {mode} (no web research needed)",
            "wiki_status": "",
            "arxiv_status": "",
            "slide_meta": {
                "deck_title": plan_dict.get("deck_title") or query.strip(),
                "subtitle": plan_dict.get("subtitle") or "",
                "audience": plan_dict.get("audience") or slide_options.get("audience") or "",
                "theme": slide_options.get("theme") or "warm_paper",
                "mode": mode,
                "needs_research": bool(state.get("needs_research")),
                "slides_count": len(assembled or plan_dict.get("slides") or []),
                "plan_slides": plan_dict.get("slides") or [],
                "slides": assembled,
                "deck_html": state.get("deck_html") or "",
                "deck_dir": state.get("deck_dir") or "",
                "images_planned": len(state.get("image_specs") or []),
            },
        }, 200

    # Standalone Game-Based Quiz Studio — checkpointed under quiz-* thread IDs.
    if task == "quiz":
        raw_tid = data.get("thread_id")
        tid = raw_tid.strip() if isinstance(raw_tid, str) and raw_tid.strip() else f"quiz-{uuid4().hex[:12]}"
        quiz_options = data.get("quiz_options") if isinstance(data.get("quiz_options"), dict) else {}
        try:
            state = run_quiz_studio(
                query,
                quiz_options=quiz_options,
                documents=data.get("documents"),
                thread_id=tid,
            )
        except JobCancelled:
            raise
        except Exception as exc:
            logging.getLogger(__name__).exception("Quiz studio failed")
            return {
                "error": f"Quiz studio unavailable: {exc}",
                "thread_id": tid,
            }, 503
        answer = state.get("final") or state.get("markdown_summary") or ""
        evidence = state.get("evidence") or []
        results = []
        for idx, item in enumerate(evidence, start=1):
            d = item.model_dump() if hasattr(item, "model_dump") else (item if isinstance(item, dict) else {})
            url = d.get("url") or ""
            if not url:
                continue
            results.append(
                {
                    "id": idx,
                    "text": d.get("snippet") or d.get("title") or url,
                    "source": d.get("title") or url,
                    "url": url,
                    "provider": d.get("source") or "Web",
                    "score": 0.0,
                }
            )
        deck = state.get("deck")
        deck_dict = deck.model_dump() if hasattr(deck, "model_dump") else (deck if isinstance(deck, dict) else {})
        usage = {
            "input_tokens": math.ceil(len(query) / 4),
            "output_tokens": math.ceil(len(answer) / 4),
            "estimated": True,
        }
        mode = state.get("mode") or quiz_options.get("source_mode") or "web"
        return {
            "thread_id": tid,
            "answer": answer,
            "results": results,
            "usage": usage,
            "task": "quiz",
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            "web_status": f"Quiz mode: {mode} · {len(results)} evidence sources",
            "wiki_status": "",
            "arxiv_status": "",
            "quiz_meta": {
                "title": deck_dict.get("title") or query.strip(),
                "summary": deck_dict.get("summary") or "",
                "mode": mode,
                "source_mode": quiz_options.get("source_mode") or mode,
                "difficulty": quiz_options.get("difficulty") or "medium",
                "questions_count": len(deck_dict.get("questions") or []),
                "questions": deck_dict.get("questions") or [],
                "used_fallback": bool(state.get("used_fallback")),
                "deck": deck_dict,
            },
        }, 200

    # Q&A, Compare, Summarize, and Research execute via checkpointed RagState StateGraph.
    return run_rag_graph(data)

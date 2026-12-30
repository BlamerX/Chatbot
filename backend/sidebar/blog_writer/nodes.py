"""Graph nodes: router, research, orchestrator, fanout, and parallel section worker."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import re
from typing import List, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import Send

from backend.llm_apis import get_chat_llm

from backend.sidebar.blog_writer.prompts import (
    ORCH_SYSTEM,
    RESEARCH_SYSTEM,
    ROUTER_SYSTEM,
    WORKER_SYSTEM,
)
from backend.sidebar.blog_writer.schemas import (
    EvidenceItem,
    EvidencePack,
    Plan,
    RouterDecision,
    State,
    Task,
)
from backend.tools.web_search import web_search


def _extract_doc_evidence(topic: str, doc_name: str, doc_text: str, max_chunks: int = 12) -> List[EvidenceItem]:
    """Select the highest-overlap passages from a user-selected document (no web calls)."""
    raw_chunks = [c.strip() for c in re.split(r"\n\n+|(?<=[.!?])\s+", doc_text.strip()) if c.strip()]
    merged: List[str] = []
    buf = ""
    for part in raw_chunks:
        if len(buf) + len(part) < 900:
            buf = (buf + " " + part).strip()
        else:
            if buf:
                merged.append(buf)
            buf = part[:1200]
    if buf:
        merged.append(buf)

    q_terms = set(re.findall(r"\b\w{3,}\b", topic.lower()))
    scored = []
    for idx, chunk in enumerate(merged):
        c_terms = set(re.findall(r"\b\w{3,}\b", chunk.lower()))
        overlap = len(q_terms & c_terms)
        scored.append((overlap, -idx, idx, chunk))
    scored.sort(reverse=True)

    chosen = scored[:max_chunks] if any(s[0] > 0 for s in scored) else scored[: min(max_chunks, len(scored))]
    chosen.sort(key=lambda s: s[2])
    return [
        EvidenceItem(
            title=f"{doc_name} (excerpt {idx + 1})",
            url=f"#source-doc-{idx + 1}",
            published_at=None,
            snippet=chunk[:1000],
            source=f"Document: {doc_name}",
        )
        for _, _, idx, chunk in chosen
    ]


def router_node(state: State) -> dict:
    # Document-only mode: never run web search; ground strictly in the chosen document.
    if state.get("source_mode") == "document":
        doc_name = state.get("source_doc_name") or "Uploaded document"
        doc_text = state.get("source_doc_text") or ""
        evidence = _extract_doc_evidence(state["topic"], doc_name, doc_text) if doc_text.strip() else []
        return {
            "needs_research": False,
            "mode": "document",
            "queries": [],
            "recency_days": 3650,
            "evidence": evidence,
        }

    decider = get_chat_llm("router").with_structured_output(RouterDecision)
    decision = decider.invoke(
        [
            SystemMessage(content=ROUTER_SYSTEM),
            HumanMessage(content=f"Topic: {state['topic']}\nAs-of date: {state['as_of']}"),
        ]
    )

    if decision.mode == "open_book":
        recency_days = 7
    elif decision.mode == "hybrid":
        recency_days = 45
    else:
        recency_days = 3650

    return {
        "needs_research": decision.needs_research,
        "mode": decision.mode,
        "queries": decision.queries,
        "recency_days": recency_days,
    }


def route_next(state: State) -> str:
    return "research" if state["needs_research"] else "orchestrator"


def _search_web(query: str, max_results: int = 6) -> List[dict]:
    """Reuse QueryLab's capped Tavily -> keyless Keenable web_search adapter."""
    items, provider = web_search(query)
    out: List[dict] = []
    for r in (items or [])[:max_results]:
        out.append(
            {
                "title": r.get("title") or "",
                "url": r.get("url") or "",
                "snippet": r.get("content") or r.get("snippet") or "",
                "published_at": r.get("published_date") or r.get("published_at"),
                "source": r.get("source") or provider,
            }
        )
    return out


def _iso_to_date(s: Optional[str]) -> Optional[date]:
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except Exception:
        return None


def research_node(state: State) -> dict:
    queries = (state.get("queries") or [])[:10]
    if not queries:
        return {"evidence": []}
    raw: List[dict] = []
    with ThreadPoolExecutor(max_workers=min(4, len(queries))) as pool:
        for batch in pool.map(lambda q: _search_web(q, max_results=5), queries):
            raw.extend(batch)

    if not raw:
        return {"evidence": []}

    extractor = get_chat_llm("research").with_structured_output(EvidencePack)
    pack = extractor.invoke(
        [
            SystemMessage(content=RESEARCH_SYSTEM),
            HumanMessage(
                content=(
                    f"As-of date: {state['as_of']}\n"
                    f"Recency days: {state['recency_days']}\n\n"
                    f"Raw results:\n{raw}"
                )
            ),
        ]
    )

    dedup = {}
    for e in pack.evidence:
        if e.url:
            dedup[e.url] = e
    evidence = list(dedup.values())

    if state.get("mode") == "open_book":
        as_of = date.fromisoformat(state["as_of"])
        cutoff = as_of - timedelta(days=int(state["recency_days"]))
        filtered = [e for e in evidence if (d := _iso_to_date(e.published_at)) and d >= cutoff]
        if filtered:
            evidence = filtered

    return {"evidence": evidence}


def orchestrator_node(state: State) -> dict:
    planner = get_chat_llm("blog_writer").with_structured_output(Plan)
    mode = state.get("mode", "closed_book")
    evidence = state.get("evidence", [])
    forced_kind = "news_roundup" if mode == "open_book" else None

    preferred_tone = (state.get("preferred_tone") or "").strip()
    preferred_length = (state.get("preferred_length") or "").strip()
    hints = []
    if mode == "document":
        hints.append(
            f"STRICT GROUNDING: Web search is DISABLED. Build the entire blog outline ONLY from the "
            f"provided document excerpts ({state.get('source_doc_name') or 'uploaded document'}). "
            f"Mark sections requires_research=False and requires_citations=True."
        )
    if preferred_tone:
        hints.append(f"Preferred tone: {preferred_tone}")
    if preferred_length == "short":
        hints.append("Target total length: ~300-450 words (fewer/shorter tasks).")
    elif preferred_length == "medium":
        hints.append("Target total length: ~600-900 words.")
    elif preferred_length == "long":
        hints.append("Target total length: ~1,000-1,500 words.")

    plan = planner.invoke(
        [
            SystemMessage(content=ORCH_SYSTEM),
            HumanMessage(
                content=(
                    f"Topic: {state['topic']}\n"
                    f"Mode: {mode}\n"
                    f"As-of: {state['as_of']} (recency_days={state['recency_days']})\n"
                    f"{'Force blog_kind=news_roundup' if forced_kind else ''}\n"
                    f"{chr(10).join(hints)}\n\n"
                    f"Evidence:\n{[e.model_dump() for e in evidence][:16]}"
                )
            ),
        ]
    )
    if forced_kind:
        plan.blog_kind = "news_roundup"

    return {"plan": plan}


def fanout(state: State):
    assert state["plan"] is not None
    return [
        Send(
            "worker",
            {
                "task": task.model_dump(),
                "topic": state["topic"],
                "mode": state["mode"],
                "as_of": state["as_of"],
                "recency_days": state["recency_days"],
                "plan": state["plan"].model_dump(),
                "evidence": [e.model_dump() for e in state.get("evidence", [])],
            },
        )
        for task in state["plan"].tasks
    ]


def worker_node(payload: dict) -> dict:
    task = Task(**payload["task"])
    plan = Plan(**payload["plan"])
    evidence = [EvidenceItem(**e) for e in payload.get("evidence", [])]

    bullets_text = "\n- " + "\n- ".join(task.bullets)
    evidence_text = "\n".join(
        f"- {e.title} | {e.url} | {e.published_at or 'date:unknown'}"
        for e in evidence[:20]
    )

    section_md = get_chat_llm("blog_writer").invoke(
        [
            SystemMessage(content=WORKER_SYSTEM),
            HumanMessage(
                content=(
                    f"Blog title: {plan.blog_title}\n"
                    f"Audience: {plan.audience}\n"
                    f"Tone: {plan.tone}\n"
                    f"Blog kind: {plan.blog_kind}\n"
                    f"Constraints: {plan.constraints}\n"
                    f"Topic: {payload['topic']}\n"
                    f"Mode: {payload.get('mode')}\n"
                    f"As-of: {payload.get('as_of')} (recency_days={payload.get('recency_days')})\n\n"
                    f"Section title: {task.title}\n"
                    f"Goal: {task.goal}\n"
                    f"Target words: {task.target_words}\n"
                    f"Tags: {task.tags}\n"
                    f"requires_research: {task.requires_research}\n"
                    f"requires_citations: {task.requires_citations}\n"
                    f"requires_code: {task.requires_code}\n"
                    f"Bullets:{bullets_text}\n\n"
                    f"Evidence (ONLY cite these URLs):\n{evidence_text}\n"
                )
            ),
        ]
    ).content.strip()

    return {"sections": [(task.id, section_md)]}

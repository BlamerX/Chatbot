"""Graph nodes: router, research, orchestrator, fanout, and parallel section worker."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import re
from typing import List, Optional

from langchain_core.runnables import RunnableConfig
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import Send

from backend import jobs
from backend.hybrid_search import fuse_and_rerank, run_hybrid_query
from backend.llm_apis import get_chat_llm

from backend.sidebar.blog_writer.prompts import (
    ORCH_SYSTEM,
    RESEARCH_SYSTEM,
    ROUTER_SYSTEM,
    WORKER_SYSTEM,
)
from backend.sidebar.blog_writer.schemas import (
    BLOG_LENGTHS,
    BlogSection,
    EvidenceItem,
    EvidencePack,
    Plan,
    RouterDecision,
    State,
    Task,
)
from backend.tools.web_search import web_search


def _extract_doc_evidence(topic: str, doc_name: str, doc_text: str, max_chunks: int = 12) -> List[EvidenceItem]:
    """Select the highest-relevance passages via global Hybrid Search (no web calls)."""
    if not (doc_text or "").strip():
        return []
    hybrid = run_hybrid_query(
        topic,
        [{"name": doc_name, "text": doc_text}],
        top_k_sources=max_chunks,
        top_k_llm=max_chunks,
    )
    hits = hybrid.get("sources") or []
    if hits:
        return [
            EvidenceItem(
                title=f"{doc_name} (excerpt {idx + 1})",
                url=f"#source-doc-{idx + 1}",
                published_at=None,
                snippet=(item.get("text") or "")[:1000],
                source=f"Document: {doc_name}",
            )
            for idx, item in enumerate(hits)
            if (item.get("text") or "").strip()
        ]
    # Fallback slice if query had zero matching terms and dense search was unavailable.
    return [
        EvidenceItem(
            title=f"{doc_name} (excerpt 1)",
            url="#source-doc-1",
            published_at=None,
            snippet=doc_text.strip()[:1000],
            source=f"Document: {doc_name}",
        )
    ]


def router_node(state: State, config: RunnableConfig) -> dict:
    jobs.check(config)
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

    recency_days = decision.recency_days if decision.mode != "closed_book" else 3650

    needs_research = decision.mode != "closed_book"
    queries = []
    if needs_research:
        queries = list(dict.fromkeys(q.strip() for q in decision.queries if q.strip()))[:10]
    if needs_research and not queries:
        queries = [state["topic"]]
    return {
        "needs_research": needs_research,
        "mode": decision.mode,
        "queries": queries,
        "recency_days": recency_days,
        "max_results_per_query": decision.max_results_per_query,
    }


def route_next(state: State) -> str:
    return "research" if state["needs_research"] else "orchestrator"


def _search_web(query: str, max_results: int = 6) -> List[dict]:
    """Reuse QueryLab's capped Tavily -> keyless Keenable web_search adapter."""
    items, provider = web_search(query, max_results=max_results)
    out: List[dict] = []
    for r in (items or [])[:max_results]:
        out.append(
            {
                "title": r.get("title") or "",
                "url": r.get("url") or "",
                "snippet": (r.get("content") or r.get("snippet") or "")[:1500],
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


def research_node(state: State, config: RunnableConfig) -> dict:
    jobs.check(config)
    queries = (state.get("queries") or [])[:6]
    if not queries:
        return {"evidence": []}
    raw: List[dict] = []
    max_results = state.get("max_results_per_query", 5)
    with ThreadPoolExecutor(max_workers=min(2, len(queries))) as pool:
        for batch in pool.map(lambda q: _search_web(q, max_results=max_results), queries):
            raw.extend(batch)

    if not raw:
        return {"evidence": []}

    jobs.check(config)
    raw_by_url = {item['url']: item for item in raw if item.get('url')}
    dedup_raw = list(raw_by_url.values())[:20]
    # Rank web evidence through the global RRF + Cohere/Jina rerank pipeline to reduce noise.
    if len(dedup_raw) > 1:
        web_ranked_in = [
            {
                "id": idx + 1,
                "source": item.get("title") or item["url"],
                "url": item["url"],
                "text": item.get("snippet") or item.get("title") or "",
                "published_at": item.get("published_at"),
                "provider": item.get("source") or "web",
            }
            for idx, item in enumerate(dedup_raw)
        ]
        reranked = fuse_and_rerank(state["topic"], [web_ranked_in], top_k=12)
        ranked_urls = [r.get("url") for r in reranked["items"] if r.get("url") in raw_by_url]
        raw = [raw_by_url[u] for u in ranked_urls] if ranked_urls else dedup_raw[:12]
    else:
        raw = dedup_raw
    raw_by_url = {item['url']: item for item in raw}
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
        if e.url in raw_by_url:
            fetched = raw_by_url[e.url]
            dedup[e.url] = EvidenceItem(
                title=fetched['title'] or e.title,
                url=e.url,
                published_at=_iso_to_date(fetched.get("published_at")).isoformat() if _iso_to_date(fetched.get("published_at")) else None,
                snippet=fetched['snippet'][:1500],
                source=fetched['source'],
            )
    evidence = list(dedup.values())
    if not evidence:
        evidence = [
            EvidenceItem(
                title=item['title'], url=item['url'],
                snippet=item['snippet'], source=item['source'],
            )
            for item in raw[:10]
        ]

    if state.get("mode") == "open_book":
        as_of = date.fromisoformat(state["as_of"])
        cutoff = as_of - timedelta(days=int(state["recency_days"]))
        evidence = [e for e in evidence if not e.published_at or cutoff <= date.fromisoformat(e.published_at) <= as_of]

    return {"evidence": evidence}


def orchestrator_node(state: State, config: RunnableConfig) -> dict:
    jobs.check(config)
    planner = get_chat_llm("blog_writer").with_structured_output(Plan)
    mode = state.get("mode", "closed_book")
    evidence = state.get("evidence", [])

    preferred_tone = (state.get("preferred_tone") or "").strip()
    preferred_length = state.get("preferred_length") or "medium"
    min_sections, max_sections, min_words, max_words = BLOG_LENGTHS[preferred_length]
    hints = []
    if mode == "document":
        hints.append(
            f"STRICT GROUNDING: Web search is DISABLED. Build the entire blog outline ONLY from the "
            f"provided document excerpts ({state.get('source_doc_name') or 'uploaded document'}). "
            f"Mark sections requires_research=False and requires_citations=True."
        )
    if preferred_tone:
        hints.append(f"Preferred tone: {preferred_tone}")
    hints.append(
        f"Use {min_sections}–{max_sections} sections with a total target of {min_words}–{max_words} words."
    )

    messages = [
        SystemMessage(content=ORCH_SYSTEM),
        HumanMessage(
            content=(
                f"Topic: {state['topic']}\n"
                f"Mode: {mode}\n"
                f"As-of: {state['as_of']} (recency_days={state['recency_days']})\n"
                f"{chr(10).join(hints)}\n\n"
                f"Evidence:\n{[e.model_dump() for e in evidence][:16]}"
            )
        ),
    ]
    plan = planner.invoke(messages)
    if not min_sections <= len(plan.tasks) <= max_sections:
        messages.append(HumanMessage(
            content=f"Revise the outline to {min_sections}–{max_sections} distinct sections."
        ))
        jobs.check(config)
        plan = planner.invoke(messages)
    if mode == "document":
        for task in plan.tasks:
            task.requires_research = False
            task.requires_citations = True
    if not min_sections <= len(plan.tasks) <= max_sections:
        raise ValueError(f"Blog outline must contain {min_sections}–{max_sections} sections.")
    if preferred_tone:
        plan.tone = preferred_tone
    # Normalize the total word budget while preserving relative section sizes.
    total_words = sum(task.target_words for task in plan.tasks)
    if not min_words <= total_words <= max_words:
        target = (min_words + max_words) // 2
        for task in plan.tasks:
            task.target_words = round(target / len(plan.tasks))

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


def worker_node(payload: dict, config: RunnableConfig) -> dict:
    jobs.check(config)
    task = Task(**payload["task"])
    plan = Plan(**payload["plan"])
    evidence = [EvidenceItem(**e) for e in payload.get("evidence", [])]

    bullets_text = "\n- " + "\n- ".join(task.bullets)
    evidence_text = "\n".join(
        f"- {e.title} | {e.url} | {e.published_at or 'date:unknown'}\n"
        f"  Excerpt: {(e.snippet or '')[:1000]}"
        for e in evidence[:20]
    )

    writer = get_chat_llm("blog_writer").with_structured_output(BlogSection)
    messages = [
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
    for attempt in range(2):
        jobs.check(config)
        try:
            section = BlogSection.model_validate(writer.invoke(messages))
            body = "\n".join(section.markdown_lines).strip()
            if body.startswith("## "):
                body = body.split("\n", 1)[1].lstrip() if "\n" in body else ""
            if not body:
                raise ValueError("Blog section returned no body content.")
            # Resolve section-local footnotes to ordinary Markdown links.
            footnotes = dict(re.findall(r"^\[\^([^\]]+)\]:\s+(https?://\S+|#source-doc-\d+)\s*$", body, re.MULTILINE))
            if footnotes:
                body = re.sub(r"^\[\^([^\]]+)\]:\s+(https?://\S+|#source-doc-\d+)\s*$", "", body, flags=re.MULTILINE)
                body = re.sub(r"\[\^([^\]]+)\]", lambda match: f"[Source]({footnotes[match.group(1)]})" if match.group(1) in footnotes else match.group(0), body)
            prose = re.sub(r"```[\s\S]*?```", "", body)
            allowed_urls = {item.url for item in evidence}
            cited_urls = re.findall(r"\]\((https?://[^)]+|#source-doc-\d+)\)", prose)
            if any(url not in allowed_urls for url in cited_urls):
                raise ValueError("Blog section contains a source URL outside the retrieved evidence.")
            break
        except ValueError:
            if attempt:
                raise
            messages.append(HumanMessage(content=(
                "Correct the section's format. Provide a nonempty Markdown body, "
                "balanced code fences, and cite only the exact supplied source URLs."
            )))
    jobs.check(config)
    section_md = f"## {task.title}\n\n{body}"
    return {"sections": [(task.id, section_md)]}

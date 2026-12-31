"""Graph nodes: router, research, orchestrator, fanout, and parallel slide worker."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import html
import logging
from typing import List, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import Send

from backend import jobs
from backend.hybrid_search import fuse_and_rerank, run_hybrid_query
from backend.llm_apis import get_chat_llm
from backend.llm_apis.image_gen import image_provider_configured
from backend.sidebar.blog_writer.prompts import RESEARCH_SYSTEM
from backend.sidebar.slide_deck.prompts import (
    SLIDE_ORCH_SYSTEM,
    SLIDE_ROUTER_SYSTEM,
    SLIDE_WORKER_SYSTEM,
)
from backend.sidebar.slide_deck.schemas import (
    EvidenceItem,
    EvidencePack,
    RouterDecision,
    SlideContent,
    SlideDeckPlan,
    SlideDeckState,
    SlideTask,
    SvgSlideVisual,
)
from backend.tools.web_search import web_search

logger = logging.getLogger(__name__)


def _extract_doc_evidence(
    topic: str, doc_name: str, doc_text: str, max_chunks: int = 12
) -> List[EvidenceItem]:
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
    return [
        EvidenceItem(
            title=f"{doc_name} (excerpt 1)",
            url="#source-doc-1",
            published_at=None,
            snippet=doc_text.strip()[:1000],
            source=f"Document: {doc_name}",
        )
    ]


def router_node(state: SlideDeckState, config: RunnableConfig) -> dict:
    jobs.check(config)
    if state.get("source_mode") == "document":
        doc_name = state.get("source_doc_name") or "Uploaded document"
        doc_text = state.get("source_doc_text") or ""
        evidence = (
            _extract_doc_evidence(state["topic"], doc_name, doc_text)
            if doc_text.strip()
            else []
        )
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
            SystemMessage(content=SLIDE_ROUTER_SYSTEM),
            HumanMessage(content=f"Topic: {state['topic']}\nAs-of date: {state['as_of']}"),
        ]
    )

    recency_days = decision.recency_days if decision.mode != "closed_book" else 3650
    needs_research = decision.mode != "closed_book"
    queries: List[str] = []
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


def route_next(state: SlideDeckState) -> str:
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


def research_node(state: SlideDeckState, config: RunnableConfig) -> dict:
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
    raw_by_url = {item["url"]: item for item in raw if item.get("url")}
    dedup_raw = list(raw_by_url.values())[:20]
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
    raw_by_url = {item["url"]: item for item in raw}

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
            parsed_date = _iso_to_date(fetched.get("published_at"))
            dedup[e.url] = EvidenceItem(
                title=fetched["title"] or e.title,
                url=e.url,
                published_at=parsed_date.isoformat() if parsed_date else None,
                snippet=fetched["snippet"][:1500],
                source=fetched["source"],
            )
    evidence = list(dedup.values())
    if not evidence:
        evidence = [
            EvidenceItem(
                title=item["title"],
                url=item["url"],
                snippet=item["snippet"],
                source=item["source"],
            )
            for item in raw[:10]
        ]

    if state.get("mode") == "open_book":
        as_of = date.fromisoformat(state["as_of"])
        cutoff = as_of - timedelta(days=int(state["recency_days"]))
        evidence = [
            e
            for e in evidence
            if not e.published_at or cutoff <= date.fromisoformat(e.published_at) <= as_of
        ]

    return {"evidence": evidence}


def orchestrator_node(state: SlideDeckState, config: RunnableConfig) -> dict:
    jobs.check(config)
    planner = get_chat_llm("blog_writer").with_structured_output(SlideDeckPlan)
    mode = state.get("mode", "closed_book")
    evidence = state.get("evidence", [])
    target_count = max(4, min(12, int(state.get("slide_count") or 8)))
    audience = (state.get("audience") or "").strip()
    flux_ready = image_provider_configured()

    hints = [f"Create EXACTLY {target_count} slides (IDs 1..{target_count})."]
    if audience:
        hints.append(f"Target audience: {audience}")
    if mode == "document":
        hints.append(
            f"STRICT GROUNDING: Web search is DISABLED. Build the entire deck outline ONLY from "
            f"the provided document excerpts ({state.get('source_doc_name') or 'uploaded document'}). "
            f"Mark slides requires_citations=True."
        )
    if flux_ready:
        hints.append(
            "Visual formats available: 'mermaid', 'svg', and 'flux_image' (HARD CAP: at most 3 flux_image slides)."
        )
    else:
        hints.append(
            "Cloudflare FLUX image generation is NOT configured. Use ONLY 'mermaid' or 'svg' for preferred_visual_kind."
        )

    messages = [
        SystemMessage(content=SLIDE_ORCH_SYSTEM),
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
    if len(plan.slides) != target_count:
        messages.append(
            HumanMessage(
                content=(
                    f"Revise the plan to contain EXACTLY {target_count} slides with unique IDs "
                    f"1..{target_count} and at most 3 flux_image slides."
                )
            )
        )
        jobs.check(config)
        plan = planner.invoke(messages)

    if len(plan.slides) != target_count:
        raise ValueError(f"Expected exactly {target_count} slides after revision. Please regenerate.")
    if audience:
        plan.audience = audience
    if mode == "document":
        for slide in plan.slides:
            slide.requires_citations = True
    if not flux_ready:
        for slide in plan.slides:
            if slide.preferred_visual_kind == "flux_image":
                slide.preferred_visual_kind = "svg"
    # Normalize slide IDs to 1..N while keeping order.
    for idx, slide in enumerate(plan.slides, start=1):
        slide.id = idx

    return {"plan": plan}


def fanout(state: SlideDeckState):
    assert state["plan"] is not None
    return [
        Send(
            "worker",
            {
                "slide_task": slide.model_dump(),
                "topic": state["topic"],
                "mode": state["mode"],
                "as_of": state["as_of"],
                "recency_days": state["recency_days"],
                "theme": state.get("theme") or "warm_paper",
                "plan": state["plan"].model_dump(),
                "evidence": [e.model_dump() for e in state.get("evidence", [])],
            },
        )
        for slide in state["plan"].slides
    ]


def _make_safe_svg_card(title: str, caption: str, theme: str = "warm_paper") -> SvgSlideVisual:
    """Deterministic safe SVG title/caption card used if worker visual validation retries fail."""
    palettes = {
        "warm_paper": ("#f7f2e8", "#d9cbb3", "#27241e", "#a65316", "#6b5f4f"),
        "slate_dark": ("#1e2430", "#384152", "#f1f5f9", "#e08e45", "#94a3b8"),
        "clean_light": ("#f8fafc", "#cbd5e1", "#0f172a", "#0f766e", "#475569"),
    }
    bg, border, ink, accent, muted = palettes.get(theme, palettes["warm_paper"])
    safe_title = html.escape((title or "Slide Overview").strip()[:70])
    safe_caption = html.escape((caption or "Key takeaway").strip()[:95])
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 360" width="800" height="360">'
        f'<rect x="12" y="12" width="776" height="336" rx="18" fill="{bg}" stroke="{border}" stroke-width="2"/>'
        f'<rect x="56" y="78" width="64" height="6" rx="3" fill="{accent}"/>'
        f'<text x="56" y="148" font-family="Georgia, serif" font-size="30" font-weight="700" fill="{ink}">'
        f"{safe_title}</text>"
        f'<text x="56" y="206" font-family="system-ui, sans-serif" font-size="18" fill="{muted}">'
        f"{safe_caption}</text>"
        f'<line x1="56" y1="268" x2="744" y2="268" stroke="{border}" stroke-width="1.5"/>'
        f'<circle cx="716" cy="96" r="24" fill="{accent}" opacity="0.18"/>'
        f'<circle cx="716" cy="96" r="10" fill="{accent}"/>'
        f"</svg>"
    )
    return SvgSlideVisual(
        kind="svg",
        diagram_code=svg,
        alt=f"Visual summary card for {title[:120]}",
        caption=(caption or title)[:280],
    )


def _fallback_slide_content(task: SlideTask, theme: str) -> SlideContent:
    return SlideContent(
        slide_id=task.id,
        headline=task.title[:180],
        bullets=[task.goal[:160]],
        table_markdown="",
        speaker_notes=f"Cover the key objective: {task.goal}",
        visual=_make_safe_svg_card(task.title, task.goal, theme=theme),
        source_refs=[],
    )


def worker_node(payload: dict, config: RunnableConfig) -> dict:
    jobs.check(config)
    task = SlideTask(**payload["slide_task"])
    plan = SlideDeckPlan(**payload["plan"])
    evidence = [EvidenceItem(**e) for e in payload.get("evidence", [])]
    theme = payload.get("theme") or "warm_paper"
    flux_ready = image_provider_configured()
    allowed_urls = {e.url for e in evidence if e.url}

    evidence_text = "\n".join(
        f"- {e.title} | {e.url} | {e.published_at or 'date:unknown'}\n"
        f"  Excerpt: {(e.snippet or '')[:900]}"
        for e in evidence[:16]
    )
    preferred = task.preferred_visual_kind
    if preferred == "flux_image" and not flux_ready:
        preferred = "svg"
    visual_guidance = (
        f"Preferred visual kind for this slide: '{preferred}'. "
        + (
            "Cloudflare FLUX is configured, but still prefer mermaid/svg if a diagram depicts this clearly."
            if flux_ready
            else "Cloudflare FLUX is NOT configured: use ONLY kind='mermaid' or kind='svg'."
        )
    )

    writer = get_chat_llm("blog_writer").with_structured_output(SlideContent)
    messages = [
        SystemMessage(content=SLIDE_WORKER_SYSTEM),
        HumanMessage(
            content=(
                f"Deck title: {plan.deck_title}\n"
                f"Subtitle: {plan.subtitle}\n"
                f"Audience: {plan.audience}\n"
                f"Theme: {theme}\n"
                f"Topic: {payload['topic']}\n"
                f"Mode: {payload.get('mode')}\n"
                f"As-of: {payload.get('as_of')}\n\n"
                f"Slide ID: {task.id} of {len(plan.slides)}\n"
                f"Slide title: {task.title}\n"
                f"Layout: {task.layout}\n"
                f"Goal: {task.goal}\n"
                f"requires_citations: {task.requires_citations}\n"
                f"{visual_guidance}\n\n"
                f"Evidence (ONLY cite these URLs in source_refs):\n{evidence_text}\n"
            )
        ),
    ]

    slide_content: Optional[SlideContent] = None
    last_error = ""
    for attempt in range(2):
        jobs.check(config)
        try:
            raw = writer.invoke(messages)
            content = SlideContent.model_validate(raw)
            if content.visual.kind == "flux_image" and (not flux_ready or task.preferred_visual_kind != "flux_image"):
                raise ValueError(
                    "Do not use kind='flux_image' for this slide. Return kind='mermaid' or kind='svg' instead."
                )
            if content.slide_id != task.id:
                raise ValueError("Slide ID must match the planned slide.")
            if set(content.source_refs) - allowed_urls:
                raise ValueError("Source references must match supplied evidence URLs.")
            if task.requires_citations and allowed_urls and not content.source_refs:
                raise ValueError("This slide requires at least one supplied citation.")
            slide_content = content
            break
        except jobs.JobCancelled:
            raise
        except Exception as exc:
            last_error = str(exc)
            logger.warning(
                "Slide %s validation attempt %s failed: %s", task.id, attempt + 1, last_error
            )
            if attempt == 0:
                messages.append(
                    HumanMessage(
                        content=(
                            f"Your previous slide output failed validation: {last_error[:400]}\n"
                            "Repair the output strictly matching SlideContent. Ensure a valid "
                            "`visual` (kind='mermaid' with valid header, or safe static kind='svg' "
                            "with viewBox=, or kind='flux_image' only if allowed), <= 5 bullets "
                            "each <= 160 chars, and only exact supplied URLs in source_refs."
                        )
                    )
                )

    if slide_content is None:
        logger.warning(
            "Slide %s exhausted validation retries; emitting deterministic safe SVG card.",
            task.id,
        )
        slide_content = _fallback_slide_content(task, theme=theme)

    jobs.check(config)
    return {"slides": [(task.id, slide_content.model_dump())]}

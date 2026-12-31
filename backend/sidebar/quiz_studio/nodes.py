"""Graph nodes for Game-Based Quiz Studio: retrieve and generate_quiz."""

from __future__ import annotations

import logging
import re
from typing import List, Optional, Set

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig

from backend import jobs
from backend.hybrid_search import fuse_and_rerank, run_hybrid_query
from backend.llm_apis import get_chat_llm
from backend.sidebar.quiz_studio.prompts import QUIZ_SYSTEM
from backend.sidebar.quiz_studio.schemas import (
    EvidenceItem,
    QuizDeck,
    QuizQuestion,
    QuizState,
)
from backend.tools.web_search import web_search

logger = logging.getLogger(__name__)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _extract_doc_evidence(
    topic: str, doc_name: str, doc_text: str, max_chunks: int = 12
) -> List[EvidenceItem]:
    """Select highest-relevance passages via global Hybrid Search (no web calls)."""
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
                snippet=(item.get("text") or "")[:1200],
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
            snippet=doc_text.strip()[:1200],
            source=f"Document: {doc_name}",
        )
    ]


def _extract_web_evidence(topic: str, max_results: int = 8) -> List[EvidenceItem]:
    """Search the web and rerank passages via global fuse_and_rerank."""
    try:
        items, provider = web_search(topic, max_results=max_results)
    except Exception as exc:
        logger.warning("Quiz web search failed for %r: %s", topic, exc)
        return []

    raw: List[dict] = []
    seen_urls: Set[str] = set()
    for r in (items or [])[:max_results]:
        url = (r.get("url") or "").strip()
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        raw.append(
            {
                "title": r.get("title") or url,
                "url": url,
                "snippet": (r.get("content") or r.get("snippet") or "")[:1400],
                "published_at": r.get("published_date") or r.get("published_at"),
                "source": r.get("source") or provider or "web",
            }
        )

    if not raw:
        return []

    raw_by_url = {item["url"]: item for item in raw}
    if len(raw) > 1:
        try:
            ranked_in = [
                {
                    "id": idx + 1,
                    "source": item["title"],
                    "url": item["url"],
                    "text": item["snippet"] or item["title"],
                    "published_at": item["published_at"],
                    "provider": item["source"],
                }
                for idx, item in enumerate(raw)
            ]
            reranked = fuse_and_rerank(topic, [ranked_in], top_k=min(10, len(raw)))
            ordered_urls = [
                r.get("url") for r in (reranked.get("items") or []) if r.get("url") in raw_by_url
            ]
            if ordered_urls:
                raw = [raw_by_url[u] for u in ordered_urls]
        except Exception as exc:
            logger.warning("Quiz fuse_and_rerank failed, using raw order: %s", exc)

    return [
        EvidenceItem(
            title=item["title"],
            url=item["url"],
            published_at=str(item["published_at"])[:10] if item.get("published_at") else None,
            snippet=item["snippet"],
            source=item["source"],
        )
        for item in raw
    ]


def strip_invalid_citation_ids(deck: QuizDeck, allowed_ids: Set[int]) -> QuizDeck:
    """Strip hallucinated or out-of-range citation IDs and deduplicate preserving order."""
    cleaned_questions: List[QuizQuestion] = []
    for idx, q in enumerate(deck.questions, start=1):
        valid_cids = list(dict.fromkeys(cid for cid in q.citation_ids if cid in allowed_ids))[:6]
        cleaned_questions.append(
            q.model_copy(update={"id": idx, "citation_ids": valid_cids})
        )
    return deck.model_copy(update={"questions": cleaned_questions})


def build_quiz_markdown(deck: QuizDeck, evidence: List[EvidenceItem]) -> str:
    """Render a clean text-only Markdown answer key and source list for the quiz deck."""
    lines = [f"# {deck.title}", "", deck.summary, "", "## Answer Key", ""]
    letters = ("A", "B", "C", "D")
    for q in deck.questions:
        correct_letter = letters[q.correct_index]
        correct_text = q.options[q.correct_index]
        cites = "".join(f" [{cid}]" for cid in q.citation_ids)
        lines.append(f"### Q{q.id}. {q.question}")
        lines.append(f"- **Topic:** {q.topic_tag}")
        lines.append(f"- **Hint:** {q.hint}")
        lines.append(f"- **Answer:** {correct_letter}) {correct_text}{cites}")
        lines.append(f"- **Explanation:** {q.explanation}")
        lines.append("")

    if evidence:
        lines.append("## Sources")
        lines.append("")
        for idx, item in enumerate(evidence, start=1):
            label = item.title or item.url
            if item.url.startswith(("http://", "https://")):
                lines.append(f"[{idx}] [{label}]({item.url})")
            else:
                lines.append(f"[{idx}] {label}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def _clip(text: str, limit: int) -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if len(clean) <= limit:
        return clean
    return clean[: max(1, limit - 1)].rstrip() + "…"


def build_deterministic_fallback_deck(
    topic: str,
    evidence: List[EvidenceItem],
    num_questions: int = 8,
    difficulty: str = "medium",
) -> QuizDeck:
    """Create a strictly grounded deterministic text-only fallback deck when the LLM is offline."""
    target_q = max(4, min(15, int(num_questions or 8)))
    clean_topic = _clip(topic or "Study Topic", 80)

    facts: List[tuple[str, List[int], str]] = []
    for idx, item in enumerate(evidence, start=1):
        snippet = re.sub(r"\s+", " ", (item.snippet or "").strip())
        if not snippet:
            continue
        tag = _clip(re.sub(r"\s*\(excerpt \d+\)$", "", item.title or clean_topic), 40)
        for sent in _SENTENCE_SPLIT_RE.split(snippet):
            sent = sent.strip()
            if len(sent) >= 28:
                facts.append((sent, [idx], tag or "Source Fact"))
        if len(facts) >= target_q * 2:
            break

    if not facts:
        facts = [
            (
                f"Core principles of {clean_topic} should be verified against primary evidence.",
                [],
                "Study Scope",
            ),
            (
                f"Comparing multiple perspectives improves comprehension of {clean_topic}.",
                [],
                "Methodology",
            ),
            (
                f"Definitions and key trade-offs anchor deeper mastery of {clean_topic}.",
                [],
                "Fundamentals",
            ),
            (
                f"Concise recall checks reveal gaps before moving to advanced {clean_topic} topics.",
                [],
                "Practice",
            ),
        ]

    distractor_pool = [
        f"It states that {clean_topic} avoids all trade-offs regardless of context.",
        f"It claims {clean_topic} requires discarding structured evidence completely.",
        f"It asserts that {clean_topic} has no measurable impact in practice.",
        f"It limits {clean_topic} strictly to unrelated historical benchmarks.",
        f"It proposes skipping validation checks whenever studying {clean_topic}.",
        f"It assumes every claim about {clean_topic} applies identically without constraints.",
    ]

    questions: List[QuizQuestion] = []
    for q_idx in range(target_q):
        fact_text, cids, tag = facts[q_idx % len(facts)]
        correct_opt = _clip(fact_text, 150)
        distractors = [
            _clip(distractor_pool[(q_idx + offset) % len(distractor_pool)], 150)
            for offset in range(3)
        ]
        correct_index = q_idx % 4
        options = list(distractors)
        options.insert(correct_index, correct_opt)
        src_hint = f"source [{cids[0]}]" if cids else "the study overview"
        words = [w for w in re.findall(r"[A-Za-z0-9]{4,}", fact_text)][:3]
        clue_words = ", ".join(words) if words else tag
        questions.append(
            QuizQuestion(
                id=q_idx + 1,
                question=_clip(
                    f"({difficulty.title()}) According to {src_hint}, which statement about {clean_topic} is supported?",
                    250,
                ),
                options=options,
                correct_index=correct_index,
                hint=_clip(
                    f"Focus on the claim tied to '{clue_words}' in {src_hint}.",
                    210,
                ),
                explanation=_clip(
                    f"This matches {src_hint}: {fact_text}",
                    350,
                ),
                topic_tag=_clip(tag, 40) or "Core Concept",
                citation_ids=cids,
            )
        )

    summary = _clip(
        f"Offline quiz deck generated for '{clean_topic}' ({difficulty} difficulty) "
        f"from {len(evidence)} retrieved evidence passage(s). Connect an LLM provider for richer conceptual distractors.",
        1100,
    )
    return QuizDeck(
        title=_clip(f"{clean_topic} — Quiz Game", 150),
        summary=summary,
        questions=questions,
    )


def retrieve_node(state: QuizState, config: RunnableConfig) -> dict:
    """Retrieve grounded evidence from either uploaded document or web search."""
    jobs.check(config)
    source_mode = state.get("source_mode") or "web"
    topic = state.get("topic") or ""

    if source_mode == "document":
        doc_name = state.get("source_doc_name") or "Uploaded document"
        doc_text = state.get("source_doc_text") or ""
        evidence = _extract_doc_evidence(topic, doc_name, doc_text) if doc_text.strip() else []
        return {
            "mode": "document",
            "evidence": evidence,
        }

    evidence = _extract_web_evidence(topic, max_results=8)
    return {
        "mode": "web",
        "evidence": evidence,
    }


def generate_quiz_node(state: QuizState, config: RunnableConfig) -> dict:
    """Generate a validated text-only QuizDeck with a 2-attempt repair loop and offline fallback."""
    jobs.check(config)
    topic = state.get("topic") or "Study Topic"
    evidence = list(state.get("evidence") or [])
    num_questions = max(4, min(15, int(state.get("num_questions") or 8)))
    difficulty = (state.get("difficulty") or "medium").lower()
    if difficulty not in ("easy", "medium", "hard"):
        difficulty = "medium"
    allowed_ids = set(range(1, len(evidence) + 1))

    if evidence:
        evidence_block = "\n\n".join(
            f"[{idx}] {e.title} ({e.url})\n{(e.snippet or '')[:1100]}"
            for idx, e in enumerate(evidence, start=1)
        )
    else:
        evidence_block = "(No external or document evidence passages retrieved. Leave citation_ids empty.)"

    messages = [
        SystemMessage(content=QUIZ_SYSTEM),
        HumanMessage(
            content=(
                f"Topic: {topic}\n"
                f"Missed concepts from previous round: {state.get('missed_concepts') or []}\n"
                "If missed concepts are provided, generate fresh questions targeting those misconceptions with different wording and options. Treat prior answers as learner feedback, not evidence.\n"
                f"Source mode: {state.get('mode') or state.get('source_mode') or 'web'}\n"
                f"Difficulty: {difficulty}\n"
                f"Requested questions: EXACTLY {num_questions} (unique sequential IDs 1..{num_questions})\n"
                f"Valid citation_ids: {sorted(allowed_ids) if allowed_ids else '[] (must be empty)'}\n\n"
                f"Numbered Evidence Passages:\n{evidence_block}\n"
            )
        ),
    ]

    deck: Optional[QuizDeck] = None
    used_fallback = False
    last_error = ""

    try:
        generator = get_chat_llm("text_gen").with_structured_output(QuizDeck)
    except jobs.JobCancelled:
        raise
    except Exception as exc:
        logger.warning("Quiz LLM unavailable, using deterministic fallback: %s", exc)
        generator = None
        last_error = str(exc)

    if generator is not None:
        for attempt in range(2):
            jobs.check(config)
            try:
                raw = generator.invoke(messages)
                parsed = QuizDeck.model_validate(raw)
                if len(parsed.questions) != num_questions:
                    raise ValueError(f"Expected exactly {num_questions} questions.")
                if any(set(q.citation_ids) - allowed_ids or (allowed_ids and not q.citation_ids) for q in parsed.questions):
                    raise ValueError("Each grounded question requires valid supplied citation IDs.")
                prior_questions = {item["question"].strip().casefold() for item in state.get("missed_concepts", [])}
                if any(q.question.strip().casefold() in prior_questions for q in parsed.questions):
                    raise ValueError("Practice questions must use fresh wording.")
                deck = parsed
                break
            except jobs.JobCancelled:
                raise
            except Exception as exc:
                last_error = str(exc)
                logger.warning(
                    "QuizDeck generation attempt %s failed: %s", attempt + 1, last_error
                )
                if attempt == 0:
                    messages.append(
                        HumanMessage(
                            content=(
                                f"Your previous output failed validation: {last_error[:400]}\n"
                                f"Repair it strictly matching QuizDeck: {num_questions} questions with "
                                "unique sequential IDs, exactly 4 non-empty options per question, "
                                "correct_index in 0..3, non-empty hint <= 220 chars, "
                                "question <= 260 chars, explanation <= 360 chars, "
                                f"topic_tag <= 40 chars, citation_ids strictly in {sorted(allowed_ids)}."
                            )
                        )
                    )

    if deck is None:
        logger.warning(
            "QuizDeck generation exhausted retries (%s); emitting deterministic fallback deck.",
            last_error[:200],
        )
        deck = build_deterministic_fallback_deck(
            topic=topic,
            evidence=evidence,
            num_questions=num_questions,
            difficulty=difficulty,
        )
        deck = strip_invalid_citation_ids(deck, allowed_ids)
        used_fallback = True

    jobs.check(config)
    markdown_summary = build_quiz_markdown(deck, evidence)
    return {
        "deck": deck,
        "used_fallback": used_fallback,
        "markdown_summary": markdown_summary,
        "final": markdown_summary,
    }

"""Sidebar agent: Summarize Documents (LLM-grounded summary via llm_apis + extractive fallback)."""

from collections import Counter
import logging

from langchain_core.messages import HumanMessage, SystemMessage

from backend.llm_apis import get_available_providers, get_chat_llm

logger = logging.getLogger(__name__)

SUMMARIZE_SYSTEM = """You are a precise document summarization assistant.

Summarize ONLY the facts contained in the provided evidence passages.
Rules:
- Format cleanly with:
  1. A concise Executive Summary (2-4 sentences).
  2. Bullet-point Key Takeaways organized clearly.
  3. A brief Per-Document Highlights section when multiple documents are provided.
- Every factual claim must cite its source marker exactly as given (e.g., [1: filename.pdf]).
- Do NOT invent facts outside the provided excerpts.
"""


def run_summarize_documents(documents, passages, sources, tokens, stopwords):
    """Select key passages per document and summarize via LLM (with extractive fallback)."""
    if not documents:
        return None, None, {"error": "Select a document to summarize."}, 400

    has_llm = bool(get_available_providers("text_gen"))
    results = []
    seen_names = set()
    for item in documents:
        doc_name = item["name"]
        if doc_name in seen_names:
            continue
        seen_names.add(doc_name)
        indices = [i for i, source in enumerate(sources) if source == doc_name]
        words = Counter(
            word
            for i in indices
            for word in tokens[i]
            if len(word) > 3 and word not in stopwords and word.isalpha()
        )

        def sentence_score(index):
            matched = [word for word in tokens[index] if word in words]
            return sum(words[word] for word in set(matched)) / max(1, len(tokens[index])) ** 0.5

        top_k = 4 if len(documents) <= 3 else 3
        for index in sorted(indices, key=sentence_score, reverse=True)[:top_k]:
            results.append(
                {
                    "id": index + 1,
                    "text": passages[index],
                    "source": sources[index],
                    "score": round(sentence_score(index), 3),
                    "provider": "LLM Summary" if has_llm else "Extractive",
                }
            )

    if not results:
        return "No readable passages found in the selected documents.", [], None, 200

    # Try grounded LLM summary via centralized multi-provider backend.llm_apis
    if has_llm:
        evidence_block = "\n\n".join(
            f"[{r['id']}: {r['source']}]\n{r['text']}" for r in results[:16]
        )
        try:
            response = get_chat_llm("text_gen", temperature=0.2, timeout=45.0).invoke(
                [
                    SystemMessage(content=SUMMARIZE_SYSTEM),
                    HumanMessage(
                        content=(
                            f"Selected documents ({len(seen_names)}): {', '.join(sorted(seen_names))}\n\n"
                            f"Evidence passages:\n{evidence_block}"
                        )
                    ),
                ]
            )
            text = (response.content or "").strip()
            if text:
                return text, results, None, 200
        except Exception:
            logger.exception("LLM summarize failed; falling back to extractive summary")
            for r in results:
                r["provider"] = "Extractive (fallback)"

    # Reliable extractive fallback (zero API key / offline / timeout)
    intro = "Extractive summary of the selected documents."
    answer = intro + "\n\n" + "\n\n".join(
        f"{result['source']} — {result['text']} [{result['id']}: {result['source']}]"
        for result in results[: max(2, len(seen_names) * 2)]
    )
    return answer, results, None, 200

"""Sidebar agent: Summarize Documents (delegates to global backend.summarizer + extractive fallback)."""

from collections import Counter
import logging

from backend.llm_apis import get_available_providers
from backend.summarizer import summarize_text

logger = logging.getLogger(__name__)


def run_summarize_documents(documents, passages, sources, tokens, stopwords):
    """Select key passages per document and summarize via global summarizer (with extractive fallback)."""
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

    # Delegate grounded LLM summary to the single global backend.summarizer module.
    if has_llm:
        evidence_block = "\n\n".join(
            f"[{r['id']}: {r['source']}]\n{r['text']}" for r in results[:16]
        )
        title_hint = f"Selected documents ({len(seen_names)}): {', '.join(sorted(seen_names))}"
        text, _ = summarize_text(
            evidence_block,
            mode="document",
            title_hint=f"{title_hint}\n\nEvidence passages:",
            temperature=0.2,
            timeout=45.0,
        )
        if text:
            return text, results, None, 200
        for r in results:
            r["provider"] = "Extractive (fallback)"

    # Reliable extractive fallback (zero API key / offline / timeout)
    intro = "Extractive summary of the selected documents."
    answer = intro + "\n\n" + "\n\n".join(
        f"{result['source']} — {result['text']} [{result['id']}: {result['source']}]"
        for result in results[: max(2, len(seen_names) * 2)]
    )
    return answer, results, None, 200

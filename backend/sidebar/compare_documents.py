"""Sidebar agent: Compare Documents (extractive multi-doc comparison; future agentic diff)."""

from collections import Counter


def run_compare_documents(documents, passages, sources, tokens, stopwords):
    """Compare at least two selected documents by prominent shared terms and key passages."""
    if not documents or len(documents) < 2:
        return None, None, {"error": "Select at least two documents to compare."}, 400

    source_terms = []
    results = []
    for item in documents:
        indices = [i for i, source in enumerate(sources) if source == item["name"]]
        words = Counter(
            word
            for i in indices
            for word in tokens[i]
            if len(word) > 3 and word not in stopwords and word.isalpha()
        )
        source_terms.append(set(word for word, _ in words.most_common(20)))

        def sentence_score(index):
            matched = [word for word in tokens[index] if word in words]
            return sum(words[word] for word in set(matched)) / max(1, len(tokens[index])) ** 0.5

        for index in sorted(indices, key=sentence_score, reverse=True)[:1]:
            results.append(
                {
                    "id": index + 1,
                    "text": passages[index],
                    "source": sources[index],
                    "score": round(sentence_score(index), 3),
                    "provider": "Extractive",
                }
            )

    shared = set.intersection(*source_terms) if source_terms else set()
    intro = (
        "Document comparison. Shared terms: "
        + (", ".join(sorted(shared)[:12]) if shared else "No common prominent terms found")
        + "."
    )
    answer = intro + "\n\n" + "\n\n".join(
        f"{result['source']} — {result['text']} [{result['id']}: {result['source']}]"
        for result in results
    )
    return answer, results, None, 200

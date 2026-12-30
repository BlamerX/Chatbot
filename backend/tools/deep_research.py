"""Deep research tool — prototype single-pass brief (future LangGraph multi-step loop)."""

import re


def concise_excerpt(text, limit=440):
    """Return up to two concise non-heading sentences within the character limit."""
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    cleaned = " ".join(lines) if lines else text.strip()
    sentences = re.split(r"(?<=[.!?])\s+", cleaned)
    chosen = []
    for sentence in sentences:
        if not sentence.strip():
            continue
        if len(" ".join([*chosen, sentence])) > limit:
            break
        chosen.append(sentence)
        if len(chosen) == 2:
            break
    if chosen:
        return " ".join(chosen)
    return cleaned[:limit].rsplit(" ", 1)[0].rstrip() + "…"


def build_research_brief(query, results, research_options=None):
    """Format a structured single-pass Deep Research brief from gathered evidence."""
    opts = research_options if isinstance(research_options, dict) else {}
    depth = opts.get("depth") if opts.get("depth") in ("quick", "standard", "deep") else "standard"
    heading = query.strip().rstrip(".?")
    doc_count = sum(1 for r in results if not r.get("url"))
    web_count = sum(1 for r in results if r.get("url"))
    lines = [
        f"# Deep research brief: {heading}",
        f"Depth: {depth} · Sources gathered: {len(results)} ({doc_count} document, {web_count} web)",
        "",
    ]
    if results:
        lines.append("## Evidence findings")
        for idx, item in enumerate(results[:6], start=1):
            lines.append(f"{idx}. {concise_excerpt(item['text'], limit=420)} [{item['id']}: {item['source']}]")
        lines.append("")
    else:
        lines.append("No matching evidence found in the selected sources.")
        lines.append("")
    lines.append(
        "Note: Prototype single-pass brief. Full multi-step query decomposition, iterative web/doc loops, "
        "and claim verification will run through the LangGraph Deep Research workflow."
    )
    return "\n".join(lines)

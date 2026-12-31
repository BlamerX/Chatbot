"""Reducer subgraph: assemble slides, persist visuals, emit deck.md + standalone deck.html."""

from __future__ import annotations

import hashlib
import html
import logging
import re
import sqlite3
from pathlib import Path
from typing import Dict, List

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

from backend import jobs
from backend.llm_apis.image_gen import generate_image_bytes, image_provider_configured
from backend.sidebar.blog_writer.reducer import _clean_mermaid, _sanitize_svg
from backend.sidebar.slide_deck.nodes import _make_safe_svg_card
from backend.sidebar.slide_deck.schemas import SlideDeckPlan, SlideDeckState

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
OUTPUT_DIR = ROOT_DIR / "generated_decks"
MAX_FLUX_IMAGES_PER_DECK = 3
logger = logging.getLogger(__name__)

_THEMES: Dict[str, Dict[str, str]] = {
    "warm_paper": {
        "bg": "#ece9df",
        "card": "#faf7ef",
        "border": "#d9d1c2",
        "ink": "#27241e",
        "muted": "#6e6353",
        "accent": "#a65316",
        "accent_soft": "#f1e4d3",
        "code_bg": "#eee4d4",
        "notes_bg": "#f4efe6",
    },
    "slate_dark": {
        "bg": "#0f172a",
        "card": "#1e293b",
        "border": "#334155",
        "ink": "#f1f5f9",
        "muted": "#94a3b8",
        "accent": "#f59e0b",
        "accent_soft": "#332916",
        "code_bg": "#0b1120",
        "notes_bg": "#162032",
    },
    "clean_light": {
        "bg": "#f1f5f9",
        "card": "#ffffff",
        "border": "#cbd5e1",
        "ink": "#0f172a",
        "muted": "#475569",
        "accent": "#0f766e",
        "accent_soft": "#ccfbf1",
        "code_bg": "#f1f5f9",
        "notes_bg": "#f8fafc",
    },
}


def _safe_slug(title: str) -> str:
    s = (title or "").strip().lower()
    s = re.sub(r"[^a-z0-9 _-]+", "", s)
    s = re.sub(r"\s+", "_", s).strip("_")
    return s or "slide_deck"


def deck_dir(base: Path, thread_id: str) -> Path:
    """Resolve session-scoped output directory for a slide deck thread."""
    if not thread_id:
        return base
    with sqlite3.connect(jobs.DB) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS owners (thread_id TEXT PRIMARY KEY, owner TEXT NOT NULL, graph TEXT NOT NULL)"
        )
        row = db.execute(
            "SELECT owner FROM owners WHERE thread_id=? AND graph='slides'",
            (thread_id,),
        ).fetchone()
    return base / row[0] if row else base


def _render_markdown_table_html(table_md: str) -> str:
    """Convert a simple pipe-delimited Markdown table into XSS-safe HTML."""
    lines = [ln.strip() for ln in (table_md or "").splitlines() if ln.strip().startswith("|")]
    rows = [ln for ln in lines if not re.match(r"^\|?\s*:?-{2,}", ln)]
    if not rows:
        return ""
    parts = ['<table class="slide-table">']
    for idx, row in enumerate(rows):
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        tag = "th" if idx == 0 else "td"
        if idx == 0:
            parts.append("<thead>")
        if idx == 1:
            parts.append("<tbody>")
        parts.append(
            "<tr>" + "".join(f"<{tag}>{html.escape(c)}</{tag}>" for c in cells) + "</tr>"
        )
        if idx == 0:
            parts.append("</thead>")
    if len(rows) > 1:
        parts.append("</tbody>")
    parts.append("</table>")
    return "".join(parts)


from urllib.parse import urlparse


def _short_url_label(url: str) -> str:
    """Display concise hostname (+ short path indicator) while linking to the full URL."""
    try:
        parsed = urlparse(url)
        host = (parsed.netloc or url).removeprefix("www.")
        path = (parsed.path or "").strip("/")
        if not path:
            return host
        seg = path.split("/")[0][:24]
        return f"{host}/{seg}" if seg else host
    except Exception:
        return url[:36] + ("…" if len(url) > 36 else "")


def _format_slide_md(slide: dict, total: int, task_title: str = "") -> str:
    slide_id = slide.get("slide_id", 1)
    headline = (slide.get("headline") or task_title or f"Slide {slide_id}").strip()
    lines = [f"## Slide {slide_id}/{total}: {headline}", ""]
    for b in slide.get("bullets") or []:
        text = str(b).strip()
        if text:
            lines.append(f"- {text}")
    if slide.get("bullets"):
        lines.append("")
    table_md = (slide.get("table_markdown") or "").strip()
    if table_md:
        lines.append(table_md)
        lines.append("")

    visual = slide.get("visual") or {}
    vkind = visual.get("kind") or "svg"
    alt = (visual.get("alt") or headline).strip()
    caption = (visual.get("caption") or "").strip()
    asset_file = visual.get("asset_filename") or ""
    if vkind == "mermaid":
        code = _clean_mermaid(visual.get("diagram_code") or "")
        if code:
            lines.append("```mermaid")
            lines.append(code)
            lines.append("```")
            if caption:
                lines.append(f"*{caption}*")
            lines.append("")
    elif asset_file:
        lines.append(f"![{alt}](images/{asset_file})")
        if caption:
            lines.append(f"*{caption}*")
        lines.append("")

    refs = [r for r in (slide.get("source_refs") or []) if r]
    if refs:
        lines.append("**Sources:** " + ", ".join(f"[Source]({r})" for r in refs))
        lines.append("")

    notes = (slide.get("speaker_notes") or "").strip()
    if notes:
        lines.append(f"> **Speaker notes:** {notes}")
        lines.append("")

    return "\n".join(lines).rstrip()


def build_deck_markdown(plan: SlideDeckPlan, slides: List[dict]) -> str:
    """Render clean multi-slide Markdown with horizontal rule slide breaks."""
    header = [f"# {plan.deck_title}"]
    if plan.subtitle:
        header.append(f"*{plan.subtitle}*")
    if plan.audience:
        header.append(f"**Audience:** {plan.audience}")
    total = len(slides)
    chunks = ["\n\n".join(header)]
    for slide in slides:
        chunks.append(_format_slide_md(slide, total))
    return "\n\n---\n\n".join(chunks).strip() + "\n"


def build_deck_html(plan: SlideDeckPlan, slides: List[dict], theme: str = "warm_paper") -> str:
    """Render a standalone interactive HTML slide deck with keyboard nav and speaker notes."""
    t = _THEMES.get(theme, _THEMES["warm_paper"])
    total = len(slides)
    sections_html: List[str] = []
    for idx, slide in enumerate(slides):
        slide_id = slide.get("slide_id", idx + 1)
        headline = html.escape(str(slide.get("headline") or f"Slide {slide_id}"))
        bullets_html = "".join(
            f"<li>{html.escape(str(b))}</li>" for b in (slide.get("bullets") or []) if str(b).strip()
        )
        bullets_block = f'<ul class="slide-bullets">{bullets_html}</ul>' if bullets_html else ""
        table_block = _render_markdown_table_html(slide.get("table_markdown") or "")

        visual = slide.get("visual") or {}
        vkind = visual.get("kind") or "svg"
        alt = html.escape(str(visual.get("alt") or headline))
        caption = html.escape(str(visual.get("caption") or ""))
        asset_file = visual.get("asset_filename") or ""
        if vkind == "mermaid":
            code = html.escape(_clean_mermaid(visual.get("diagram_code") or ""))
            visual_block = (
                f'<figure class="slide-visual"><pre class="mermaid">{code}</pre>'
                + (f"<figcaption>{caption}</figcaption>" if caption else "")
                + "</figure>"
            )
        elif asset_file and re.fullmatch(r"[a-f0-9]{20}\.(?:jpg|svg)", asset_file):
            visual_block = (
                f'<figure class="slide-visual"><img src="images/{asset_file}" alt="{alt}">'
                + (f"<figcaption>{caption}</figcaption>" if caption else "")
                + "</figure>"
            )
        else:
            visual_block = ""

        safe_refs = []
        for ref in slide.get("source_refs") or []:
            r = str(ref or "").strip()
            if r.startswith(("https://", "http://")):
                lbl = html.escape(_short_url_label(r))
                safe_refs.append(
                    f'<a href="{html.escape(r)}" title="{html.escape(r)}" target="_blank" rel="noopener noreferrer">{lbl}</a>'
                )
            elif re.fullmatch(r"#source-doc-\d+", r):
                safe_refs.append(f'<span class="doc-ref">{html.escape(r)}</span>')
        refs_block = (
            f'<div class="slide-refs"><strong>Sources:</strong> ' + " · ".join(safe_refs) + "</div>"
            if safe_refs
            else ""
        )

        notes = html.escape(str(slide.get("speaker_notes") or "").strip())
        notes_block = (
            f'<aside class="speaker-notes" aria-label="Speaker notes"><strong>Speaker notes</strong><p>{notes}</p></aside>'
            if notes
            else ""
        )
        active_cls = " is-active" if idx == 0 else ""
        sections_html.append(
            f'<section class="slide-card{active_cls}" data-slide-index="{idx}">'
            f'<div class="slide-kicker">Slide {slide_id} of {total}</div>'
            f"<h2>{headline}</h2>"
            f'<div class="slide-grid">'
            f'<div class="slide-text">{bullets_block}{table_block}{refs_block}</div>'
            f'<div class="slide-media">{visual_block}</div>'
            f"</div>"
            f"{notes_block}"
            f"</section>"
        )

    deck_title = html.escape(plan.deck_title)
    subtitle = html.escape(plan.subtitle or "")
    audience = html.escape(plan.audience or "")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{deck_title}</title>
<style>
  :root {{
    --bg: {t["bg"]};
    --card: {t["card"]};
    --border: {t["border"]};
    --ink: {t["ink"]};
    --muted: {t["muted"]};
    --accent: {t["accent"]};
    --accent-soft: {t["accent_soft"]};
    --code-bg: {t["code_bg"]};
    --notes-bg: {t["notes_bg"]};
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    min-height: 100vh;
    background: var(--bg);
    color: var(--ink);
    font-family: system-ui, -apple-system, sans-serif;
    display: flex;
    flex-direction: column;
    align-items: center;
    padding: 24px 16px 40px;
  }}
  .deck-shell {{ width: min(1080px, 100%); display: grid; gap: 16px; }}
  .deck-top {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: baseline;
    gap: 12px;
    border-bottom: 1px solid var(--border);
    padding-bottom: 12px;
  }}
  .deck-top h1 {{ margin: 0; font-family: Georgia, serif; font-size: 24px; }}
  .deck-top p {{ margin: 4px 0 0; color: var(--muted); font-size: 13px; }}
  .deck-meta {{ font-size: 12px; color: var(--muted); }}
  .progress {{ height: 5px; background: var(--border); border-radius: 99px; overflow: hidden; }}
  .progress > i {{ display: block; height: 100%; background: var(--accent); width: 0; transition: width 220ms ease; }}
  .slide-card {{
    display: none;
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 32px;
    box-shadow: 0 8px 28px rgba(0,0,0,0.08);
    min-height: 460px;
  }}
  .slide-card.is-active {{ display: flex; flex-direction: column; gap: 18px; }}
  .slide-kicker {{
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--accent);
  }}
  .slide-card h2 {{ margin: 0; font-family: Georgia, serif; font-size: 30px; line-height: 1.2; }}
  .slide-grid {{ display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr); gap: 24px; align-items: start; flex: 1; }}
  .slide-text, .slide-media {{ min-width: 0; overflow-wrap: anywhere; }}
  .slide-bullets {{ margin: 0; padding-left: 20px; display: grid; gap: 10px; font-size: 16px; line-height: 1.5; }}
  .slide-table {{ width: 100%; border-collapse: collapse; margin-top: 14px; font-size: 13px; }}
  .slide-table th, .slide-table td {{ border: 1px solid var(--border); padding: 7px 10px; text-align: left; }}
  .slide-table th {{ background: var(--accent-soft); }}
  .slide-visual {{ margin: 0; display: grid; gap: 8px; }}
  .slide-visual img {{ width: 100%; max-height: 360px; object-fit: contain; border-radius: 10px; border: 1px solid var(--border); background: var(--notes-bg); }}
  .slide-visual pre.mermaid {{
    margin: 0;
    padding: 14px;
    border-radius: 10px;
    border: 1px solid var(--border);
    background: var(--code-bg);
    font: 12px/1.5 ui-monospace, Consolas, monospace;
    overflow: auto;
    white-space: pre-wrap;
  }}
  .slide-visual figcaption {{ font-size: 12px; color: var(--muted); text-align: center; }}
  .slide-refs {{ margin-top: 16px; font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }}
  .slide-refs a {{ color: var(--accent); }}
  .speaker-notes {{
    margin-top: auto;
    padding: 12px 14px;
    border-radius: 10px;
    border: 1px solid var(--border);
    background: var(--notes-bg);
    font-size: 13px;
    line-height: 1.5;
  }}
  .speaker-notes p {{ margin: 4px 0 0; color: var(--muted); }}
  .deck-nav {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }}
  .deck-nav button {{
    background: var(--card);
    color: var(--ink);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 16px;
    font-weight: 600;
    cursor: pointer;
  }}
  .deck-nav button:hover:not(:disabled) {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
  .deck-nav button:disabled {{ opacity: 0.45; cursor: not-allowed; }}
  body.hide-notes .speaker-notes {{ display: none; }}
  @media (max-width: 780px) {{ .slide-grid {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
<div class="deck-shell">
  <header class="deck-top">
    <div>
      <h1>{deck_title}</h1>
      {"<p>" + subtitle + "</p>" if subtitle else ""}
    </div>
    <div class="deck-meta">{"Audience: " + audience if audience else ""}</div>
  </header>
  <div class="progress"><i id="progressBar"></i></div>
  <main id="slides">
    {"".join(sections_html)}
  </main>
  <nav class="deck-nav" aria-label="Slide navigation">
    <button type="button" id="prevBtn">← Previous</button>
    <span id="counter">1 / {total}</span>
    <div>
      <button type="button" id="notesBtn">Toggle notes (N)</button>
      <button type="button" id="nextBtn">Next →</button>
    </div>
  </nav>
</div>
<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>
<script>
if (window.mermaid) {{
  mermaid.initialize({{ startOnLoad: true, securityLevel: 'strict', flowchart: {{ htmlLabels: false, curve: 'linear', nodeSpacing: 45, rankSpacing: 60, padding: 12, useMaxWidth: true }}, theme: '{("dark" if theme == "slate_dark" else "default")}' }});
}}
(function() {{
  const cards = Array.from(document.querySelectorAll('.slide-card'));
  const prevBtn = document.getElementById('prevBtn');
  const nextBtn = document.getElementById('nextBtn');
  const notesBtn = document.getElementById('notesBtn');
  const counter = document.getElementById('counter');
  const bar = document.getElementById('progressBar');
  let idx = 0;
  function render() {{
    cards.forEach((c, i) => c.classList.toggle('is-active', i === idx));
    prevBtn.disabled = idx <= 0;
    nextBtn.disabled = idx >= cards.length - 1;
    counter.textContent = (idx + 1) + ' / ' + cards.length;
    bar.style.width = ((idx + 1) / Math.max(1, cards.length) * 100) + '%';
  }}
  prevBtn.onclick = () => {{ if (idx > 0) {{ idx--; render(); }} }};
  nextBtn.onclick = () => {{ if (idx < cards.length - 1) {{ idx++; render(); }} }};
  notesBtn.onclick = () => document.body.classList.toggle('hide-notes');
  document.addEventListener('keydown', (e) => {{
    if (e.key === 'ArrowRight' || e.key === ' ') {{ e.preventDefault(); nextBtn.click(); }}
    else if (e.key === 'ArrowLeft') {{ prevBtn.click(); }}
    else if (e.key === 'Home') {{ idx = 0; render(); }}
    else if (e.key === 'End') {{ idx = cards.length - 1; render(); }}
    else if (e.key === 'n' || e.key === 'N') {{ notesBtn.click(); }}
  }});
  render();
}})();
</script>
</body>
</html>
"""


def assemble_and_persist_deck(state: SlideDeckState, config: RunnableConfig) -> dict:
    jobs.check(config)
    plan = state["plan"]
    if plan is None:
        raise ValueError("assemble_and_persist_deck called without plan.")

    raw_slides = state.get("slides") or []
    slide_ids = [sid for sid, _ in raw_slides]
    expected_ids = [task.id for task in plan.slides]
    if sorted(slide_ids) != sorted(expected_ids):
        raise ValueError("The generated slide deck has missing or duplicate slides.")

    ordered = [
        dict(slide_dict)
        for _, slide_dict in sorted(raw_slides, key=lambda pair: pair[0])
    ]
    theme = state.get("theme") or "warm_paper"
    tid = (config.get("configurable") or {}).get("thread_id", "")
    output_dir = deck_dir(OUTPUT_DIR, tid)
    output_dir.mkdir(parents=True, exist_ok=True)
    images_dir = output_dir / "images"
    images_dir.mkdir(exist_ok=True)

    flux_ready = image_provider_configured()
    flux_used = 0
    image_specs: List[dict] = []

    for slide in ordered:
        jobs.check(config)
        visual = dict(slide.get("visual") or {})
        kind = visual.get("kind") or "svg"
        headline = str(slide.get("headline") or f"Slide {slide.get('slide_id', 1)}")
        caption = str(visual.get("caption") or headline)

        if kind == "mermaid":
            code = _clean_mermaid(visual.get("diagram_code") or "")
            if code:
                visual["diagram_code"] = code
                image_specs.append({"slide_id": slide["slide_id"], "kind": "mermaid"})
                slide["visual"] = visual
                continue
            fallback = _make_safe_svg_card(headline, caption, theme=theme)
            visual = fallback.model_dump()
            kind = "svg"

        if kind == "flux_image":
            prompt = (visual.get("prompt") or "").strip()
            if flux_ready and prompt and flux_used < MAX_FLUX_IMAGES_PER_DECK:
                digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:20]
                filename = f"{digest}.jpg"
                out_path = images_dir / filename
                try:
                    if not out_path.exists():
                        img_bytes = generate_image_bytes(prompt)
                        jobs.check(config)
                        out_path.write_bytes(img_bytes)
                    flux_used += 1
                    visual["asset_filename"] = filename
                    image_specs.append(
                        {"slide_id": slide["slide_id"], "kind": "flux_image", "filename": filename}
                    )
                    slide["visual"] = visual
                    continue
                except jobs.JobCancelled:
                    raise
                except Exception as exc:
                    logger.warning("FLUX image generation failed for slide %s: %s", slide["slide_id"], exc)
            # Fall back to deterministic safe SVG card without failing the slide or wasting Neurons.
            fallback = _make_safe_svg_card(headline, caption, theme=theme)
            visual = fallback.model_dump()
            kind = "svg"

        # SVG visual (primary or fallback)
        svg = _sanitize_svg(visual.get("diagram_code") or "")
        if not svg:
            svg = _sanitize_svg(_make_safe_svg_card(headline, caption, theme=theme).diagram_code)
        digest = hashlib.sha256(svg.encode("utf-8")).hexdigest()[:20]
        filename = f"{digest}.svg"
        out_path = images_dir / filename
        if not out_path.exists():
            out_path.write_text(svg, encoding="utf-8")
        visual["kind"] = "svg"
        visual["diagram_code"] = svg
        visual["asset_filename"] = filename
        image_specs.append(
            {"slide_id": slide["slide_id"], "kind": "svg", "filename": filename}
        )
        slide["visual"] = visual

    deck_md = build_deck_markdown(plan, ordered)
    deck_html = build_deck_html(plan, ordered, theme=theme)

    jobs.check(config)
    (output_dir / "deck.md").write_text(deck_md, encoding="utf-8")
    (output_dir / "deck.html").write_text(deck_html, encoding="utf-8")

    return {
        "assembled_slides": ordered,
        "deck_md": deck_md,
        "deck_html": deck_html,
        "image_specs": image_specs,
        "deck_dir": str(output_dir),
        "final": deck_md,
    }


def build_reducer_subgraph():
    reducer_graph = StateGraph(SlideDeckState)
    reducer_graph.add_node("assemble_and_persist_deck", assemble_and_persist_deck)
    reducer_graph.add_edge(START, "assemble_and_persist_deck")
    reducer_graph.add_edge("assemble_and_persist_deck", END)
    return reducer_graph.compile()


reducer_subgraph = build_reducer_subgraph()

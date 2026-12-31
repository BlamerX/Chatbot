"""ReducerWithImages subgraph: merge_content -> decide_images -> generate_and_place_images."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
import re

from langchain_core.runnables import RunnableConfig
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from backend import jobs
from backend.llm_apis import get_chat_llm
from backend.llm_apis.image_gen import generate_image_bytes, image_provider_configured
from backend.sidebar.blog_writer.prompts import DECIDE_IMAGES_SYSTEM
from backend.sidebar.blog_writer.schemas import GlobalImagePlan, State
from backend.tools.visuals import normalize_mermaid

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
OUTPUT_DIR = ROOT_DIR / "generated_blogs"


def merge_content(state: State, config: RunnableConfig) -> dict:
    jobs.check(config)
    plan = state["plan"]
    if plan is None:
        raise ValueError("merge_content called without plan.")
    section_ids = [section_id for section_id, _ in state["sections"]]
    expected_ids = [task.id for task in plan.tasks]
    if sorted(section_ids) != sorted(expected_ids):
        raise ValueError("The generated article has missing or duplicate sections.")
    ordered_sections = [md for _, md in sorted(state["sections"], key=lambda x: x[0])]
    body = "\n\n".join(ordered_sections).strip()
    merged_md = f"# {plan.blog_title}\n\n{body}\n"
    return {"merged_md": merged_md}


def _sanitize_svg(raw_svg: str) -> str:
    """Validate and accept only safe standalone static <svg>...</svg> markup."""
    svg = (raw_svg or "").strip()
    if svg.startswith("```"):
        svg = re.sub(r"^```(?:svg|xml)?\s*|\s*```$", "", svg, flags=re.IGNORECASE).strip()
    if not svg or len(svg) > 20_000:
        return ""
    lower = svg.lower()
    if not ("<svg" in lower and "</svg>" in lower):
        return ""
    blocked = (
        "<script", "</script", "<foreignobject", "<iframe", "<object", "<embed",
        "javascript:", "data:text/html", "xlink:href=\"http", "href=\"http", "href='http",
    )
    if any(tok in lower for tok in blocked):
        return ""
    if re.search(r"\bon[a-z]+\s*=", lower):
        return ""
    if "xmlns=" not in lower:
        svg = re.sub(r"<svg\b", '<svg xmlns="http://www.w3.org/2000/svg"', svg, count=1, flags=re.IGNORECASE)
    return svg


def _clean_mermaid(raw_mermaid: str) -> str:
    return normalize_mermaid(raw_mermaid)


def decide_images(state: State, config: RunnableConfig) -> dict:
    jobs.check(config)
    if re.search(r"\b(?:text.only|no images|without images|no illustrations)\b", state["topic"], re.I):
        return {"md_with_placeholders": state["merged_md"], "image_specs": []}
    flux_ready = image_provider_configured()
    planner = get_chat_llm("blog_writer").with_structured_output(GlobalImagePlan)
    merged_md = state["merged_md"]
    plan = state["plan"]
    assert plan is not None

    availability_note = (
        "All three visual formats are available: mermaid, svg, and flux_image. "
        "Apply the decision rule honestly for each visual — use mermaid or svg if it can represent the visual clearly instead of generating a FLUX image."
        if flux_ready
        else "Cloudflare FLUX image generation is NOT configured right now. Choose ONLY kind='mermaid' or kind='svg' (or return no visuals if neither fits)."
    )

    try:
        image_plan = planner.invoke(
            [
                SystemMessage(content=DECIDE_IMAGES_SYSTEM),
                HumanMessage(
                    content=(
                        f"Blog kind: {plan.blog_kind}\n"
                        f"Topic: {state['topic']}\n"
                        f"{availability_note}\n\n"
                        f"Section IDs: {[(task.id, task.title) for task in plan.tasks]}\n"
                        "Choose visuals for existing sections.\n\n"
                        f"{merged_md}"
                    )
                ),
            ]
        )
    except Exception:
        logging.getLogger(__name__).warning("Optional visual planning failed")
        return {"md_with_placeholders": merged_md, "image_specs": []}
    jobs.check(config)

    task_ids = {task.id for task in plan.tasks}
    specs = []
    for spec in image_plan.images:
        if spec.section_id not in task_ids:
            continue
        if spec.kind == "flux_image" and (not flux_ready or not (spec.prompt or "").strip()):
            continue
        if spec.kind == "mermaid" and not _clean_mermaid(spec.diagram_code):
            continue
        if spec.kind == "svg" and not _sanitize_svg(spec.diagram_code):
            continue
        specs.append(spec)
        if len(specs) >= 3:
            break
    if not specs:
        return {"md_with_placeholders": merged_md, "image_specs": []}

    # Keep the original blog text intact. Place optional illustrations after
    # section headings in order, using stable placeholders controlled here.
    lines = merged_md.splitlines()
    section_positions = {
        task.id: lines.index(f"## {task.title}")
        for task in plan.tasks if f"## {task.title}" in lines
    }
    insertions = []
    for index, spec in enumerate(specs):
        spec.placeholder = f"[[IMAGE_{index + 1}]]"
        position = section_positions.get(spec.section_id, 0) + 1
        insertions.append((position, spec.placeholder))
    for position, placeholder in sorted(insertions, reverse=True):
        lines[position:position] = ["", placeholder, ""]
    return {
        "md_with_placeholders": "\n".join(lines),
        "image_specs": [spec.model_dump() for spec in specs],
    }


def _safe_slug(title: str) -> str:
    s = title.strip().lower()
    s = re.sub(r"[^a-z0-9 _-]+", "", s)
    s = re.sub(r"\s+", "_", s).strip("_")
    return s or "blog"


def generate_and_place_images(state: State, config: RunnableConfig) -> dict:
    jobs.check(config)
    plan = state["plan"]
    assert plan is not None

    md = state.get("md_with_placeholders") or state["merged_md"]
    image_specs = state.get("image_specs", []) or []

    output_dir = jobs.blog_dir(OUTPUT_DIR, config['configurable']['thread_id'])
    output_dir.mkdir(parents=True, exist_ok=True)
    md_path = output_dir / f"{_safe_slug(plan.blog_title)}.md"

    if not image_specs:
        md_path.write_text(md, encoding="utf-8")
        return {"final": md}

    images_dir = output_dir / "images"
    images_dir.mkdir(exist_ok=True)

    for spec in image_specs:
        jobs.check(config)
        placeholder = spec["placeholder"]
        kind = spec.get("kind") or "flux_image"
        alt = spec.get("alt") or "Visual"
        caption = spec.get("caption") or ""

        if kind == "mermaid":
            code = _clean_mermaid(spec.get("diagram_code") or "")
            if code:
                block = f"```mermaid\n{code}\n```\n*{caption}*" if caption else f"```mermaid\n{code}\n```"
                md = md.replace(placeholder, block)
            else:
                md = md.replace(placeholder, "")
            continue

        if kind == "svg":
            svg = _sanitize_svg(spec.get("diagram_code") or "")
            if not svg:
                md = md.replace(placeholder, "")
                continue
            digest = hashlib.sha256(svg.encode("utf-8")).hexdigest()[:20]
            filename = f"{digest}.svg"
            out_path = images_dir / filename
            if not out_path.exists():
                out_path.write_text(svg, encoding="utf-8")
            img_md = f"![{alt}](images/{filename})\n*{caption}*" if caption else f"![{alt}](images/{filename})"
            md = md.replace(placeholder, img_md)
            continue

        prompt = (spec.get("prompt") or "").strip()
        if not prompt:
            md = md.replace(placeholder, "")
            continue
        digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:20]
        filename = f"{digest}.jpg"
        out_path = images_dir / filename

        if not out_path.exists():
            try:
                img_bytes = generate_image_bytes(prompt)
                jobs.check(config)
                out_path.write_bytes(img_bytes)
            except jobs.JobCancelled:
                raise
            except Exception:
                logging.getLogger(__name__).warning("Optional Cloudflare image generation failed")
                md = md.replace(placeholder, "")
                continue

        img_md = f"![{alt}](images/{filename})\n*{caption}*" if caption else f"![{alt}](images/{filename})"
        md = md.replace(placeholder, img_md)

    jobs.check(config)
    md_path.write_text(md, encoding="utf-8")
    return {"final": md}


def build_reducer_subgraph():
    reducer_graph = StateGraph(State)
    reducer_graph.add_node("merge_content", merge_content)
    reducer_graph.add_node("decide_images", decide_images)
    reducer_graph.add_node("generate_and_place_images", generate_and_place_images)
    reducer_graph.add_edge(START, "merge_content")
    reducer_graph.add_edge("merge_content", "decide_images")
    reducer_graph.add_edge("decide_images", "generate_and_place_images")
    reducer_graph.add_edge("generate_and_place_images", END)
    return reducer_graph.compile()


reducer_subgraph = build_reducer_subgraph()

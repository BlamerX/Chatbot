"""Pydantic and LangGraph state schemas for the Slide Deck Studio Agent."""

from __future__ import annotations

import operator
import re
from datetime import date
from typing import Annotated, List, Literal, Optional, TypedDict, Union

from pydantic import BaseModel, Field, field_validator, model_validator

from backend.tools.visuals import MermaidSource

from backend.sidebar.blog_writer.schemas import (
    EvidenceItem,
    EvidencePack,
    RouterDecision,
)

__all__ = [
    "EvidenceItem",
    "EvidencePack",
    "FluxSlideVisual",
    "MermaidSlideVisual",
    "RouterDecision",
    "SlideContent",
    "SlideDeckOptions",
    "SlideDeckPlan",
    "SlideDeckRequest",
    "SlideDeckState",
    "SlideTask",
    "SlideVisual",
    "SlideVisualOutput",
    "SvgSlideVisual",
]

_MERMAID_HEADER_RE = re.compile(
    r"^(?:flowchart|graph|sequenceDiagram|stateDiagram(?:-v2)?|classDiagram|erDiagram|xychart-beta)\b"
)
_SVG_BLOCKED_TOKENS = (
    "<script",
    "</script",
    "<foreignobject",
    "<iframe",
    "<object",
    "<embed",
    "javascript:",
    "data:text/html",
    'href="http',
    "href='http",
    'xlink:href="http',
    "xlink:href='http",
)
_SVG_EVENT_HANDLER_RE = re.compile(r"\bon[a-z]+\s*=")


def _strip_code_fence(value: str) -> str:
    text = (value or "").strip()
    if text.startswith("```"):
        text = re.sub(
            r"^```(?:mermaid|svg|xml)?\s*\r?\n?|\r?\n?\s*```$",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
    return text


class FluxSlideVisual(BaseModel):
    """Raster editorial illustration generated via Cloudflare FLUX."""

    kind: Literal["flux_image"] = Field(default="flux_image", description='Visual format discriminator.')
    prompt: str = Field(
        min_length=20,
        max_length=1024,
        description="Visual scene prompt with no lettering, typography, words, watermarks, or labels.",
    )
    alt: str = Field(min_length=1, max_length=200, description='Concise accessible description of the visual.')
    caption: str = Field(min_length=1, max_length=300, description='Short explanation of the visual takeaway.')


class MermaidSlideVisual(MermaidSource):
    """Structured Mermaid diagram rendered directly without raster image cost."""

    kind: Literal["mermaid"] = Field(default="mermaid", description='Visual format discriminator.')
    alt: str = Field(min_length=1, max_length=200, description='Concise accessible description of the visual.')
    caption: str = Field(min_length=1, max_length=300, description='Short explanation of the visual takeaway.')


class SvgSlideVisual(BaseModel):
    """Self-contained static vector graphic validated for safe rendering."""

    kind: Literal["svg"] = Field(default="svg", description='Visual format discriminator.')
    diagram_code: str = Field(
        min_length=40,
        max_length=12000,
        description="Complete standalone static <svg ... viewBox=...>...</svg> markup.",
    )
    alt: str = Field(min_length=1, max_length=200, description='Concise accessible description of the visual.')
    caption: str = Field(min_length=1, max_length=300, description='Short explanation of the visual takeaway.')

    @field_validator("diagram_code", mode="before")
    @classmethod
    def clean_and_validate_svg(cls, value):
        if not isinstance(value, str):
            raise ValueError("SVG diagram_code must be a string.")
        cleaned = _strip_code_fence(value)
        lower = cleaned.lower()
        if "<svg" not in lower or "</svg>" not in lower:
            raise ValueError("SVG diagram_code must contain <svg and </svg> tags.")
        if "viewbox=" not in lower:
            raise ValueError("SVG diagram_code must include a viewBox= attribute.")
        if any(tok in lower for tok in _SVG_BLOCKED_TOKENS):
            raise ValueError("SVG diagram_code contains forbidden active or external content.")
        if _SVG_EVENT_HANDLER_RE.search(lower):
            raise ValueError("SVG diagram_code must not include inline event handlers (on*=).")
        return cleaned


SlideVisual = Annotated[
    Union[FluxSlideVisual, MermaidSlideVisual, SvgSlideVisual],
    Field(discriminator="kind"),
]


class SlideVisualOutput(BaseModel):
    """Structured wrapper pairing a slide ID with its validated visual."""

    slide_id: int = Field(ge=1, description='One-based ID of the corresponding planned slide.')
    visual: SlideVisual = Field(description='Validated visual matching the chosen visual kind.')


class SlideDeckOptions(BaseModel):
    """User-facing generation options for Slide Deck Studio."""

    source_mode: Literal["web", "document"] = Field(default="web", description='Select web research or document-only grounding.')
    slide_count: int = Field(default=8, ge=4, le=12, description='Exact requested number of slides.')
    audience: str = Field(default="", max_length=150, description='Intended readers and their knowledge level.')
    theme: Literal["warm_paper", "slate_dark", "clean_light"] = Field(default="warm_paper", description='Presentation appearance selected by the user.')


class SlideDeckRequest(BaseModel):
    """Validated top-level input for creating a slide deck."""

    topic: str = Field(min_length=1, max_length=1000, description='User-supplied subject, preserving its intent.')
    as_of: date = Field(default_factory=date.today, description='Date used for time-sensitive research.')
    options: SlideDeckOptions = Field(default_factory=SlideDeckOptions, description='Validated user configuration.')

    @field_validator("topic")
    @classmethod
    def nonblank_topic(cls, value):
        if not value.strip():
            raise ValueError("Enter a slide deck topic.")
        return value.strip()


class SlideTask(BaseModel):
    """Outline specification for a single slide."""

    id: int = Field(ge=1, description='One-based unique identifier in presentation order.')
    title: str = Field(min_length=1, max_length=160, description='Concise descriptive title.')
    layout: Literal[
        "title",
        "bullets",
        "two_column",
        "comparison",
        "timeline",
        "diagram",
        "quote",
        "summary",
    ] = Field(default="bullets", description='Slide content arrangement appropriate to its purpose.')
    goal: str = Field(
        ...,
        min_length=1,
        max_length=500,
        description="One sentence describing the takeaway for this slide.",
    )
    requires_citations: bool = Field(default=False, description='Whether supplied evidence must be cited.')
    preferred_visual_kind: Literal["flux_image", "mermaid", "svg"] = Field(default="svg", description='Planned visual format suitable for the slide.')


class SlideDeckPlan(BaseModel):
    """Structured presentation outline with unique slide IDs and capped FLUX usage."""

    deck_title: str = Field(min_length=1, max_length=200, description='Concise presentation title.')
    subtitle: str = Field(default="", max_length=240, description='Optional presentation subtitle.')
    audience: str = Field(default="General technical audience", min_length=1, max_length=150, description='Intended readers and their knowledge level.')
    slides: List[SlideTask] = Field(min_length=4, max_length=12, description='Ordered slide outline with unique IDs.')

    @model_validator(mode="after")
    def validate_plan(self):
        if [s.id for s in self.slides] != list(range(1, len(self.slides) + 1)):
            raise ValueError("Slide IDs must be sequential starting at one.")
        flux_count = sum(1 for s in self.slides if s.preferred_visual_kind == "flux_image")
        if flux_count > 3:
            raise ValueError(
                f"Slide deck plan may request at most 3 flux_image slides (got {flux_count}). "
                "Use 'mermaid' or 'svg' for the remaining slides."
            )
        return self


class SlideContent(BaseModel):
    """Complete generated content for one slide — visual is strictly required."""

    slide_id: int = Field(ge=1, description='One-based ID of the corresponding planned slide.')
    headline: str = Field(min_length=1, max_length=180, description='Concise slide heading.')
    bullets: List[str] = Field(default_factory=list, max_length=5, description='Concise distinct points supporting the section or slide.')
    table_markdown: str = Field(default="", max_length=2000, description='Optional Markdown table with header and separator.')
    speaker_notes: str = Field(default="", max_length=1500, description='Optional presenter explanation.')
    visual: SlideVisual = Field(description='Validated visual matching the chosen visual kind.')
    source_refs: List[str] = Field(default_factory=list, max_length=10, description='Exact URLs of supplied evidence used on this slide.')

    @field_validator("bullets")
    @classmethod
    def validate_bullets(cls, items):
        cleaned: List[str] = []
        for item in items:
            text = str(item or "").strip()
            if not text:
                continue
            if len(text) > 160:
                raise ValueError(f"Each slide bullet must be <= 160 characters (got {len(text)}).")
            cleaned.append(text)
        return cleaned


class SlideDeckState(TypedDict):
    """LangGraph state shared across router -> research -> orchestrator -> workers -> reducer."""

    topic: str

    # routing / research
    mode: str
    needs_research: bool
    queries: List[str]
    evidence: List[EvidenceItem]
    plan: Optional[SlideDeckPlan]

    # recency
    as_of: str
    recency_days: int
    max_results_per_query: int

    # source mode: "web" | "document"
    source_mode: str
    source_doc_name: str
    source_doc_text: str

    # UI options
    slide_count: int
    audience: str
    theme: str

    # workers
    slides: Annotated[List[tuple[int, dict]], operator.add]  # (slide_id, SlideContent dict)

    # reducer outputs
    assembled_slides: List[dict]
    deck_md: str
    deck_html: str
    image_specs: List[dict]
    deck_dir: str

    final: str

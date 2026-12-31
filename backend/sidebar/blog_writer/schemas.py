"""Pydantic and LangGraph state schemas for the Blog Writing Agent."""

from __future__ import annotations

import operator
import re
from datetime import date
from typing import Annotated, List, Literal, Optional, TypedDict

from pydantic import BaseModel, Field, field_validator, model_validator

from backend.tools.visuals import MermaidSource


class Task(BaseModel):
    id: int = Field(ge=1, description='One-based unique identifier in presentation order.')
    title: str = Field(min_length=1, max_length=160, description='Concise descriptive title.')
    goal: str = Field(..., min_length=1, max_length=500, description="One sentence describing what the reader should do/understand.")
    bullets: List[str] = Field(..., min_length=3, max_length=6, description='Concise distinct points supporting the section or slide.')
    target_words: int = Field(..., ge=40, le=550, description="Target words for the section.")

    tags: List[str] = Field(default_factory=list, description='Short relevant topic labels.')
    requires_research: bool = Field(default=False, description='Whether this section needs external evidence.')
    requires_citations: bool = Field(default=False, description='Whether supplied evidence must be cited.')
    requires_code: bool = Field(default=False, description='Whether a working code example is needed.')


class Plan(BaseModel):
    blog_title: str = Field(min_length=1, max_length=200, description='Concise title of the complete article.')
    audience: str = Field(min_length=1, max_length=150, description='Intended readers and their knowledge level.')
    tone: str = Field(min_length=1, max_length=100, description='Writing style appropriate to the user selection.')
    blog_kind: Literal["explainer", "tutorial", "news_roundup", "comparison", "system_design", "analysis", "narrative", "listicle", "review"] = Field(default="explainer", description='Article structure suited to the topic.')
    constraints: List[str] = Field(default_factory=list, description='Explicit writing and grounding constraints.')
    tasks: List[Task] = Field(min_length=1, max_length=9, description='Ordered section tasks with unique sequential IDs.')

    @model_validator(mode="after")
    def unique_task_ids(self):
        if len({task.id for task in self.tasks}) != len(self.tasks):
            raise ValueError("Blog section IDs must be unique.")
        return self


class EvidenceItem(BaseModel):
    title: str = Field(description='Concise descriptive title.')
    url: str = Field(description='Exact source link or supplied document reference.')
    published_at: Optional[str] = Field(default=None, description='Publication date in ISO YYYY-MM-DD format when available.')  # ISO "YYYY-MM-DD" preferred
    snippet: Optional[str] = Field(default=None, description='Actual supporting source excerpt.')
    source: Optional[str] = Field(default=None, description='Source origin or provider.')


class RouterDecision(BaseModel):
    needs_research: bool = Field(description='Whether external evidence is needed.')
    mode: Literal["closed_book", "hybrid", "open_book"] = Field(description='Research strategy appropriate to the topic and source availability.')
    reason: str = Field(description='Brief reason for the routing decision.')
    queries: List[str] = Field(default_factory=list, max_length=10, description='Distinct focused search queries.')
    max_results_per_query: int = Field(5, ge=1, le=5, description='Maximum search results requested per query.')
    recency_days: int = Field(45, ge=1, le=3650, description='Relevant publication lookback in days.')


class EvidencePack(BaseModel):
    evidence: List[EvidenceItem] = Field(default_factory=list, max_length=20, description='Retrieved evidence supporting the requested topic.')


class ImageSpec(BaseModel):
    section_id: int = Field(ge=1, description='ID of the article section receiving this visual.')
    kind: Literal["flux_image", "mermaid", "svg"] = Field(
        default="flux_image",
        description=(
            "Choose 'mermaid' or 'svg' whenever this visual can be represented clearly as a diagram/vector "
            "instead of a raster image. Choose 'flux_image' only for rich illustrative/editorial scenes."
        ),
    )
    alt: str = Field(min_length=1, max_length=200, description='Concise accessible description of the visual.')
    caption: str = Field(min_length=1, max_length=300, description='Short explanation of the visual takeaway.')
    prompt: str = Field(default="", max_length=2048, description="Image prompt (required when kind='flux_image').")
    diagram_code: str = Field(
        default="",
        max_length=6000,
        description="Raw Mermaid syntax (kind='mermaid') or clean standalone <svg>...</svg> markup (kind='svg').",
    )
    diagram_lines: List[str] = Field(default_factory=list, max_length=150, description='One literal Mermaid statement per line, without Markdown fences.')
    placeholder: str = Field(default="", description='Optional internal placement marker.')

    @model_validator(mode="after")
    def validate_visual(self):
        if self.kind == "mermaid":
            source = MermaidSource(diagram_lines=self.diagram_lines, diagram_code=self.diagram_code)
            self.diagram_lines = source.diagram_lines
            self.diagram_code = source.diagram_code
        elif self.kind == "svg" and not self.diagram_code.strip():
            raise ValueError("SVG requires diagram_code.")
        elif self.kind == "flux_image" and not self.prompt.strip():
            raise ValueError("FLUX requires an image prompt.")
        return self


class GlobalImagePlan(BaseModel):
    images: List[ImageSpec] = Field(default_factory=list, max_length=3, description='Visuals to place in the finished article.')


class BlogOptions(BaseModel):
    source_mode: Literal["web", "document"] = Field(default="web", description='Select web research or document-only grounding.')
    tone: str = Field(default="", max_length=100, description='Writing style appropriate to the user selection.')
    length: Literal["short", "medium", "long"] = Field(default="medium", description='Requested article length category.')

class BlogRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=1000, description='User-supplied subject, preserving its intent.')
    as_of: date = Field(default_factory=date.today, description='Date used for time-sensitive research.')
    options: BlogOptions = Field(default_factory=BlogOptions, description='Validated user configuration.')

    @field_validator("topic")
    @classmethod
    def nonblank_topic(cls, value):
        if not value.strip():
            raise ValueError("Enter a blog topic.")
        return value.strip()


# Section count and body length are approximate user-facing content targets.
BLOG_LENGTHS = {
    "short": (2, 4, 300, 450),
    "medium": (4, 6, 600, 900),
    "long": (5, 9, 1000, 1500),
}


class BlogSection(BaseModel):
    markdown_lines: List[str] = Field(min_length=1, description="Section body in Markdown, one physical line per array entry, including fenced code and indentation")

    @field_validator("markdown_lines")
    @classmethod
    def validate_lines(cls, lines):
        if any("\n" in line or "\r" in line for line in lines):
            raise ValueError("Each Markdown entry must represent exactly one line.")
        if not any(line.strip() for line in lines):
            raise ValueError("The section must contain content.")
        fence = None
        for line in lines:
            marker = re.match(r"^\s*(`{3,}|~{3,})", line)
            if marker:
                token = marker.group(1)
                if fence is None:
                    fence = token
                elif token[0] == fence[0] and len(token) >= len(fence):
                    fence = None
        if fence:
            raise ValueError("Section contains an unclosed Markdown code fence.")
        return lines


class State(TypedDict):
    topic: str

    # routing / research
    mode: str
    needs_research: bool
    queries: List[str]
    evidence: List[EvidenceItem]
    plan: Optional[Plan]

    # recency
    as_of: str
    recency_days: int
    max_results_per_query: int

    # source mode: "web" (default, Keenable->Tavily) | "document" (no web search)
    source_mode: str
    source_doc_name: str
    source_doc_text: str

    # optional UI hints (tone / target length)
    preferred_tone: str
    preferred_length: str

    # workers
    sections: Annotated[List[tuple[int, str]], operator.add]  # (task_id, section_md)

    # reducer/image
    merged_md: str
    md_with_placeholders: str
    image_specs: List[dict]

    final: str

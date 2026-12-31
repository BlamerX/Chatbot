"""Pydantic and LangGraph state schemas for the Blog Writing Agent."""

from __future__ import annotations

import operator
import re
from datetime import date
from typing import Annotated, List, Literal, Optional, TypedDict

from pydantic import BaseModel, Field, field_validator, model_validator


class Task(BaseModel):
    id: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=160)
    goal: str = Field(..., min_length=1, max_length=500, description="One sentence describing what the reader should do/understand.")
    bullets: List[str] = Field(..., min_length=3, max_length=6)
    target_words: int = Field(..., ge=40, le=550, description="Target words for the section.")

    tags: List[str] = Field(default_factory=list)
    requires_research: bool = False
    requires_citations: bool = False
    requires_code: bool = False


class Plan(BaseModel):
    blog_title: str = Field(min_length=1, max_length=200)
    audience: str = Field(min_length=1, max_length=150)
    tone: str = Field(min_length=1, max_length=100)
    blog_kind: Literal["explainer", "tutorial", "news_roundup", "comparison", "system_design", "analysis", "narrative", "listicle", "review"] = "explainer"
    constraints: List[str] = Field(default_factory=list)
    tasks: List[Task] = Field(min_length=1, max_length=9)

    @model_validator(mode="after")
    def unique_task_ids(self):
        if len({task.id for task in self.tasks}) != len(self.tasks):
            raise ValueError("Blog section IDs must be unique.")
        return self


class EvidenceItem(BaseModel):
    title: str
    url: str
    published_at: Optional[str] = None  # ISO "YYYY-MM-DD" preferred
    snippet: Optional[str] = None
    source: Optional[str] = None


class RouterDecision(BaseModel):
    needs_research: bool
    mode: Literal["closed_book", "hybrid", "open_book"]
    reason: str
    queries: List[str] = Field(default_factory=list, max_length=10)
    max_results_per_query: int = Field(5, ge=1, le=5)
    recency_days: int = Field(45, ge=1, le=3650)


class EvidencePack(BaseModel):
    evidence: List[EvidenceItem] = Field(default_factory=list, max_length=20)


class ImageSpec(BaseModel):
    section_id: int = Field(ge=1)
    alt: str = Field(min_length=1, max_length=200)
    caption: str = Field(min_length=1, max_length=300)
    prompt: str = Field(min_length=1, max_length=2048)
    placeholder: str = ""


class GlobalImagePlan(BaseModel):
    images: List[ImageSpec] = Field(default_factory=list, max_length=2)


class BlogOptions(BaseModel):
    source_mode: Literal["web", "document"] = "web"
    tone: str = Field(default="", max_length=100)
    length: Literal["short", "medium", "long"] = "medium"

class BlogRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=1000)
    as_of: date = Field(default_factory=date.today)
    options: BlogOptions = Field(default_factory=BlogOptions)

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

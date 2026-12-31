"""Pydantic and LangGraph state schemas for the Game-Based Quiz Studio."""

from __future__ import annotations

from typing import List, Literal, Optional, TypedDict

from pydantic import BaseModel, Field, field_validator, model_validator

from backend.sidebar.blog_writer.schemas import EvidenceItem

__all__ = [
    "EvidenceItem",
    "QuizDeck",
    "QuizOptions",
    "QuizQuestion",
    "QuizRequest",
    "QuizState",
]


class MissedConcept(BaseModel):
    question: str = Field(max_length=260, description='Clear self-contained question testing the specified concept.')
    topic: str = Field(max_length=40, description='User-supplied subject, preserving its intent.')
    chosen: str = Field(max_length=1000, description='Incorrect answer selected by the learner.')
    correct: str = Field(max_length=1000, description='Correct answer from the previous question.')
    explanation: str = Field(max_length=360, description='Concise explanation of the correct answer and misconception.')


class QuizOptions(BaseModel):
    """User-facing generation options for the Game-Based Quiz Studio."""

    source_mode: Literal["web", "document"] = Field(default="web", description='Select web research or document-only grounding.')
    num_questions: int = Field(default=8, ge=4, le=15, description='Exact number of multiple-choice questions requested.')
    difficulty: Literal["easy", "medium", "hard"] = Field(default="medium", description='Complexity level matched to the learner.')
    missed_concepts: list[MissedConcept] = Field(default_factory=list, max_length=15, description='Prior misconceptions to target using newly worded practice questions.')


class QuizRequest(BaseModel):
    """Validated top-level input for creating a text-only quiz game deck."""

    topic: str = Field(min_length=1, max_length=1000, description='User-supplied subject, preserving its intent.')
    options: QuizOptions = Field(default_factory=QuizOptions, description='Validated user configuration.')

    @field_validator("topic")
    @classmethod
    def nonblank_topic(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Enter a quiz topic.")
        return value.strip()


class QuizQuestion(BaseModel):
    """Single 4-option multiple choice question with hint, explanation, and citations."""

    id: int = Field(ge=1, description='One-based unique identifier in presentation order.')
    question: str = Field(min_length=1, max_length=260, description='Clear self-contained question testing the specified concept.')
    options: List[str] = Field(min_length=4, max_length=4, description='Exactly four distinct non-empty answer options, with one correct choice.')
    correct_index: int = Field(ge=0, le=3, description='Zero-based index of the single correct option.')
    hint: str = Field(min_length=1, max_length=220, description='Helpful clue that does not directly reveal the answer.')
    explanation: str = Field(min_length=1, max_length=360, description='Concise explanation of the correct answer and misconception.')
    topic_tag: str = Field(default="Core Concept", min_length=1, max_length=40, description='Short label for the concept tested.')
    citation_ids: List[int] = Field(default_factory=list, max_length=6, description='One-based IDs of supplied evidence supporting the answer.')

    @field_validator("options")
    @classmethod
    def validate_options(cls, items: List[str]) -> List[str]:
        cleaned = [str(item or "").strip() for item in items]
        if len(cleaned) != 4 or any(not opt for opt in cleaned):
            raise ValueError("Each question must have exactly 4 non-empty options.")
        if len({opt.casefold() for opt in cleaned}) != 4:
            raise ValueError("Answer options must be distinct.")
        return cleaned

    @field_validator("hint")
    @classmethod
    def validate_hint(cls, value: str) -> str:
        cleaned = str(value or "").strip()
        if not cleaned:
            raise ValueError("Each question must include a non-empty hint.")
        return cleaned


class QuizDeck(BaseModel):
    """Complete text-only MCQ quiz deck with unique question IDs."""

    title: str = Field(min_length=1, max_length=160, description='Concise descriptive title.')
    summary: str = Field(min_length=1, max_length=1200, description='Concise overview of the complete quiz.')
    questions: List[QuizQuestion] = Field(min_length=4, max_length=15, description='Ordered distinct questions with four distinct options each.')

    @model_validator(mode="after")
    def validate_unique_ids(self) -> "QuizDeck":
        q_ids = [q.id for q in self.questions]
        if q_ids != list(range(1, len(q_ids) + 1)):
            raise ValueError("QuizQuestion IDs must be sequential starting at one.")
        if len({q.question.strip().casefold() for q in self.questions}) != len(self.questions):
            raise ValueError("Quiz questions must be distinct.")
        return self


class QuizState(TypedDict, total=False):
    """LangGraph state shared across retrieve -> generate_quiz."""

    topic: str

    # source mode: "web" | "document"
    source_mode: str
    source_doc_name: str
    source_doc_text: str

    # UI options
    num_questions: int
    difficulty: str
    missed_concepts: list[dict]

    # retrieval outputs
    mode: str
    evidence: List[EvidenceItem]

    # generation outputs
    deck: Optional[QuizDeck]
    used_fallback: bool
    markdown_summary: str
    final: str

"""LangGraph Slide Deck Studio Agent (Router -> Research -> Orchestrator -> Workers -> Reducer)."""

from backend.sidebar.slide_deck.graph import (
    app,
    build_initial_state,
    run_slide_deck,
    stream_slide_deck,
)
from backend.sidebar.slide_deck.schemas import (
    EvidenceItem,
    EvidencePack,
    FluxSlideVisual,
    MermaidSlideVisual,
    RouterDecision,
    SlideContent,
    SlideDeckOptions,
    SlideDeckPlan,
    SlideDeckRequest,
    SlideDeckState,
    SlideTask,
    SlideVisual,
    SlideVisualOutput,
    SvgSlideVisual,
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
    "app",
    "build_initial_state",
    "run_slide_deck",
    "stream_slide_deck",
]

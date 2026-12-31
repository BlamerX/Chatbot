"""Single source of truth for all model names, provider types, and env-backed defaults."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT_DIR / ".env")


@dataclass(frozen=True)
class ModelConfig:
    """Typed registry entry describing one model/provider slot across QueryLab."""

    key: str
    task_type: str  # text_generation | embedding | vector_store | reranking | web_search | stt | tts | image_generation
    provider: str
    name: str
    env_var: str = ""
    notes: str = ""


def _resolve_base_url() -> str:
    base = (os.getenv("OPENAI_API_BASE") or os.getenv("OPENAI_BASE_URL") or "").strip().rstrip("/")
    if base.startswith("http://127.0.0.1:") and not base.endswith("/v1"):
        return f"{base}/v1"
    return base


OPENAI_API_BASE = _resolve_base_url()
_DEFAULT_TEXT_MODEL = "auto" if (OPENAI_API_BASE and "127.0.0.1" in OPENAI_API_BASE) else "gpt-4.1-mini"

# Named constants for direct import across any workflow or agent file
TEXT_GEN_MODEL = (os.getenv("OPENAI_MODEL") or _DEFAULT_TEXT_MODEL).strip()
BLOG_WRITER_MODEL = (os.getenv("BLOG_WRITER_MODEL") or TEXT_GEN_MODEL).strip()
ROUTER_MODEL = (os.getenv("ROUTER_MODEL") or TEXT_GEN_MODEL).strip()
RESEARCH_MODEL = (os.getenv("RESEARCH_MODEL") or TEXT_GEN_MODEL).strip()

IMAGE_GEN_MODEL = (os.getenv("IMAGE_GEN_MODEL") or "@cf/black-forest-labs/flux-1-schnell").strip()

EMBEDDING_MODEL = (os.getenv("EMBEDDING_MODEL") or "sentence-transformers/all-MiniLM-L6-v2").strip()
EMBEDDING_DIMENSIONS = int(os.getenv("EMBEDDING_DIMENSIONS", "384"))

VECTOR_STORE_PROVIDER = (os.getenv("VECTOR_STORE_PROVIDER") or "qdrant_cloud").strip()

RERANK_MODEL = (os.getenv("RERANK_MODEL") or "cross-encoder/ms-marco-MiniLM-L6-v2").strip()

WEB_SEARCH_PRIMARY = "tavily"
WEB_SEARCH_FALLBACK = "keenable"

STT_MODEL = (os.getenv("WHISPER_MODEL") or "tiny").strip()
TTS_MODEL_PATH = os.getenv(
    "PIPER_MODEL", str(ROOT_DIR / "models" / "en_US-lessac-medium.onnx")
).strip()

# Full typed registry grouped by capability
MODEL_REGISTRY: dict[str, ModelConfig] = {
    "text_gen": ModelConfig(
        key="text_gen",
        task_type="text_generation",
        provider="openai_compatible",
        name=TEXT_GEN_MODEL,
        env_var="OPENAI_MODEL",
        notes="Default LLM for generation, chat, and structured extraction.",
    ),
    "blog_writer": ModelConfig(
        key="blog_writer",
        task_type="text_generation",
        provider="openai_compatible",
        name=BLOG_WRITER_MODEL,
        env_var="BLOG_WRITER_MODEL",
        notes="CampusX LangGraph Blog Writer (router, research, orchestrator, worker, reducer).",
    ),
    "router": ModelConfig(
        key="router",
        task_type="text_generation",
        provider="openai_compatible",
        name=ROUTER_MODEL,
        env_var="ROUTER_MODEL",
        notes="Fast routing model for tool/mode decisions.",
    ),
    "research": ModelConfig(
        key="research",
        task_type="text_generation",
        provider="openai_compatible",
        name=RESEARCH_MODEL,
        env_var="RESEARCH_MODEL",
        notes="Query decomposition and evidence synthesis.",
    ),
    "image_gen": ModelConfig(
        key="image_gen",
        task_type="image_generation",
        provider="cloudflare_workers_ai",
        name=IMAGE_GEN_MODEL,
        env_var="IMAGE_GEN_MODEL",
        notes="Remote FLUX image generation with a bounded daily allowance.",
    ),
    "embeddings": ModelConfig(
        key="embeddings",
        task_type="embedding",
        provider="sentence_transformers_or_api",
        name=EMBEDDING_MODEL,
        env_var="EMBEDDING_MODEL",
        notes="384-dim dense embeddings (planned).",
    ),
    "vector_store": ModelConfig(
        key="vector_store",
        task_type="vector_store",
        provider=VECTOR_STORE_PROVIDER,
        name=VECTOR_STORE_PROVIDER,
        env_var="VECTOR_STORE_PROVIDER",
        notes="Primary vector DB target: Qdrant Cloud (optional Pinecone adapter).",
    ),
    "reranking": ModelConfig(
        key="reranking",
        task_type="reranking",
        provider="cross_encoder_or_cohere",
        name=RERANK_MODEL,
        env_var="RERANK_MODEL",
        notes="Reranks top-30 RRF candidates down to top-6 (planned).",
    ),
    "web_search": ModelConfig(
        key="web_search",
        task_type="web_search",
        provider=f"{WEB_SEARCH_PRIMARY}->{WEB_SEARCH_FALLBACK}",
        name=WEB_SEARCH_PRIMARY,
        env_var="TAVILY_API_KEY",
        notes="Global default: capped Tavily primary when TAVILY_API_KEY is set, keyless Keenable fallback.",
    ),
    "stt": ModelConfig(
        key="stt",
        task_type="speech_to_text",
        provider="faster_whisper",
        name=STT_MODEL,
        env_var="WHISPER_MODEL",
        notes="Local CPU Whisper speech-to-text (int8, VAD filter).",
    ),
    "tts": ModelConfig(
        key="tts",
        task_type="text_to_speech",
        provider="piper_tts",
        name=Path(TTS_MODEL_PATH).name,
        env_var="PIPER_MODEL",
        notes="Local neural Piper TTS voice model.",
    ),
}

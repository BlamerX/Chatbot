"""Single source of truth for model names, multi-provider configs, and fallback chains."""

from __future__ import annotations

from dataclasses import dataclass, field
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


@dataclass(frozen=True)
class ProviderConfig:
    """OpenAI-compatible LLM provider configuration loaded strictly from environment."""

    key: str
    api_key_env: str
    base_url_env: str
    default_base_url: str
    model_env: str
    default_model: str
    signup_url: str
    role_models: dict[str, str] = field(default_factory=dict)
    notes: str = ""


def _normalize_base_url(raw: str) -> str:
    base = (raw or "").strip().rstrip("/")
    if base.startswith("http://127.0.0.1:") and not base.endswith("/v1"):
        return f"{base}/v1"
    return base


OPENAI_API_BASE = _normalize_base_url(
    os.getenv("OPENAI_API_BASE") or os.getenv("OPENAI_BASE_URL") or ""
)
_DEFAULT_OPENAI_MODEL = (
    "auto" if (OPENAI_API_BASE and "127.0.0.1" in OPENAI_API_BASE) else "gpt-4.1-mini"
)

# All OpenAI-compatible text-generation providers (any blank API key is skipped automatically).
LLM_PROVIDERS: dict[str, ProviderConfig] = {
    "gemini": ProviderConfig(
        key="gemini",
        api_key_env="GEMINI_API_KEY",
        base_url_env="GEMINI_API_BASE",
        default_base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        model_env="GEMINI_MODEL",
        default_model="gemini-3.5-flash-lite",
        signup_url="https://aistudio.google.com/apikey",
        role_models={
            "router": "gemini-3.5-flash-lite",
            "research": "gemini-3.5-flash-lite",
            "text_gen": "gemini-3.5-flash-lite",
            "blog_writer": "gemini-3.5-flash-lite",
        },
        notes="1M context, fast 0.8-1.1s latency, strong JSON schemas. Free tier trains on data outside EEA/UK/CH; billing required for EEA/UK/CH users.",
    ),
    "nvidia": ProviderConfig(
        key="nvidia",
        api_key_env="NVIDIA_API_KEY",
        base_url_env="NVIDIA_API_BASE",
        default_base_url="https://integrate.api.nvidia.com/v1",
        model_env="NVIDIA_MODEL",
        default_model="nvidia/nemotron-3-ultra-550b-a55b",
        signup_url="https://build.nvidia.com",
        notes="1M ctx NVFP4 MoE (55B active, MTP fast decode). Independent ~40 RPM dev pool; prototyping only.",
    ),
    "groq": ProviderConfig(
        key="groq",
        api_key_env="GROQ_API_KEY",
        base_url_env="GROQ_API_BASE",
        default_base_url="https://api.groq.com/openai/v1",
        model_env="GROQ_MODEL",
        default_model="openai/gpt-oss-120b",
        signup_url="https://console.groq.com/keys",
        role_models={
            "router": "qwen/qwen3.8-27b",
            "text_gen": "openai/gpt-oss-120b",
            "blog_writer": "openai/gpt-oss-120b",
            "research": "openai/gpt-oss-120b",
        },
        notes="Fast LPU, 131K ctx, but tight free cap (~10 RPM / 100 RPD / 8K TPM). Avoid as primary for big research prompts.",
    ),
    "openrouter": ProviderConfig(
        key="openrouter",
        api_key_env="OPENROUTER_API_KEY",
        base_url_env="OPENROUTER_API_BASE",
        default_base_url="https://openrouter.ai/api/v1",
        model_env="OPENROUTER_MODEL",
        default_model="openrouter/free",
        signup_url="https://openrouter.ai/keys",
        notes="Unified fallback router (20 RPM / 50 RPD free; 1,000 RPD after $10 lifetime credit). Rotating models; not for production.",
    ),
    "openai_compatible": ProviderConfig(
        key="openai_compatible",
        api_key_env="OPENAI_API_KEY",
        base_url_env="OPENAI_API_BASE",
        default_base_url="",
        model_env="OPENAI_MODEL",
        default_model=_DEFAULT_OPENAI_MODEL,
        signup_url="https://platform.openai.com/api-keys",
        notes="Optional local proxy (e.g. 127.0.0.1:31415), OpenAI API, or paid production override.",
    ),
}

# Dedicated per-task model/provider chains tuned from live benchmarks so tasks spread across
# separate free rate-limit pools instead of hammering one provider.
ROLE_FALLBACK_CHAINS: dict[str, tuple[str, ...]] = {
    "router": ("groq", "gemini", "nvidia", "openrouter", "openai_compatible"),       # qwen3.8-27b (~240ms)
    "research": ("gemini", "nvidia", "openrouter", "groq", "openai_compatible"),     # gemini-3.5-flash-lite (1M ctx, ~868ms)
    "blog_writer": ("nvidia", "gemini", "groq", "openrouter", "openai_compatible"),  # nemotron-3-ultra-550b (40 RPM, 1M ctx)
    "text_gen": ("groq", "nvidia", "gemini", "openrouter", "openai_compatible"),     # gpt-oss-120b (~569ms)
}


def resolve_provider_order(role: str = "text_gen") -> list[str]:
    """Return ordered provider keys for `role`, honoring optional LLM_FALLBACK_ORDER env override."""
    override = (os.getenv("LLM_FALLBACK_ORDER") or "").strip()
    if override:
        custom = [p.strip().lower() for p in override.split(",") if p.strip().lower() in LLM_PROVIDERS]
        if custom:
            return custom
    return list(ROLE_FALLBACK_CHAINS.get(role, ROLE_FALLBACK_CHAINS["text_gen"]))


def resolve_provider_credentials(
    provider_key: str,
    role: str = "text_gen",
    *,
    model_override: str | None = None,
) -> tuple[ProviderConfig, str, str, str] | None:
    """Return (config, api_key, base_url, model_name) if the provider has an API key set, else None."""
    cfg = LLM_PROVIDERS.get(provider_key)
    if cfg is None:
        return None
    api_key = (os.getenv(cfg.api_key_env) or "").strip()
    if not api_key:
        return None

    raw_base = os.getenv(cfg.base_url_env) or ""
    if provider_key == "openai_compatible" and not raw_base:
        raw_base = os.getenv("OPENAI_BASE_URL") or ""
    base_url = _normalize_base_url(raw_base or cfg.default_base_url)

    env_model = (os.getenv(cfg.model_env) or "").strip()
    role_env_map = {
        "text_gen": "TEXT_GEN_MODEL",
        "blog_writer": "BLOG_WRITER_MODEL",
        "router": "ROUTER_MODEL",
        "research": "RESEARCH_MODEL",
    }
    role_override = ""
    if provider_key == "openai_compatible":
        role_override = (os.getenv(role_env_map.get(role, "")) or "").strip()

    if model_override and model_override.strip():
        model_name = model_override.strip()
    elif env_model and env_model != cfg.default_model:
        model_name = env_model
    elif role_override:
        model_name = role_override
    else:
        model_name = cfg.role_models.get(role) or env_model or cfg.default_model
    return cfg, api_key, base_url, model_name


def get_configured_providers(
    role: str = "text_gen",
    *,
    model_override: str | None = None,
) -> list[tuple[ProviderConfig, str, str, str]]:
    """Return all configured providers for `role` in fallback priority order."""
    items: list[tuple[ProviderConfig, str, str, str]] = []
    for idx, key in enumerate(resolve_provider_order(role)):
        resolved = resolve_provider_credentials(
            key,
            role,
            model_override=model_override if idx == 0 else None,
        )
        if resolved is not None:
            items.append(resolved)
    return items


def _active_role_summary(role: str, fallback_name: str, fallback_provider: str = "openai_compatible") -> tuple[str, str]:
    configured = get_configured_providers(role)
    if configured:
        cfg, _, _, model_name = configured[0]
        return cfg.key, model_name
    return fallback_provider, fallback_name


# Named constants preserved for backward compatibility across all workflows.
TEXT_GEN_MODEL = (os.getenv("OPENAI_MODEL") or _DEFAULT_OPENAI_MODEL).strip()
BLOG_WRITER_MODEL = (os.getenv("BLOG_WRITER_MODEL") or TEXT_GEN_MODEL).strip()
ROUTER_MODEL = (os.getenv("ROUTER_MODEL") or TEXT_GEN_MODEL).strip()
RESEARCH_MODEL = (os.getenv("RESEARCH_MODEL") or TEXT_GEN_MODEL).strip()

IMAGE_GEN_MODEL = (os.getenv("IMAGE_GEN_MODEL") or "@cf/black-forest-labs/flux-1-schnell").strip()

EMBEDDING_PROVIDER = (os.getenv("EMBEDDING_PROVIDER") or "gemini").strip().lower()
EMBEDDING_MODEL = (
    (os.getenv("GEMINI_EMBED_MODEL") or "gemini-embedding-001")
    if EMBEDDING_PROVIDER == "gemini"
    else (
        (os.getenv("CLOUDFLARE_EMBED_MODEL") or "@cf/baai/bge-base-en-v1.5")
        if EMBEDDING_PROVIDER == "cloudflare"
        else (
            (os.getenv("NVIDIA_EMBED_MODEL") or "nvidia/nemotron-3.5-embed-1b")
            if EMBEDDING_PROVIDER == "nvidia"
            else (os.getenv("JINA_EMBED_MODEL") or "jina-embeddings-v3")
        )
    )
).strip()
EMBEDDING_DIMENSIONS = int(os.getenv("GEMINI_EMBED_DIMS", "768"))

VECTOR_STORE_PROVIDER = (os.getenv("VECTOR_STORE_PROVIDER") or "sqlite_local").strip()

RERANK_MODEL = (os.getenv("COHERE_RERANK_MODEL") or "rerank-v3.5").strip()

WEB_SEARCH_PRIMARY = "tavily"
WEB_SEARCH_FALLBACK = "keenable"

STT_MODEL = (os.getenv("WHISPER_MODEL") or "tiny").strip()
TTS_MODEL_PATH = os.getenv(
    "PIPER_MODEL", str(ROOT_DIR / "models" / "en_US-lessac-medium.onnx")
).strip()

_tg_prov, _tg_name = _active_role_summary("text_gen", TEXT_GEN_MODEL)
_bw_prov, _bw_name = _active_role_summary("blog_writer", BLOG_WRITER_MODEL)
_rt_prov, _rt_name = _active_role_summary("router", ROUTER_MODEL)
_rs_prov, _rs_name = _active_role_summary("research", RESEARCH_MODEL)

# Full typed registry grouped by capability
MODEL_REGISTRY: dict[str, ModelConfig] = {
    "text_gen": ModelConfig(
        key="text_gen",
        task_type="text_generation",
        provider=_tg_prov,
        name=_tg_name,
        env_var="GEMINI_API_KEY / NVIDIA_API_KEY / GROQ_API_KEY / OPENROUTER_API_KEY / OPENAI_API_KEY",
        notes="Default LLM with automatic multi-provider fallback chain.",
    ),
    "blog_writer": ModelConfig(
        key="blog_writer",
        task_type="text_generation",
        provider=_bw_prov,
        name=_bw_name,
        env_var="GEMINI_API_KEY / NVIDIA_API_KEY / GROQ_API_KEY / OPENROUTER_API_KEY / OPENAI_API_KEY",
        notes="CampusX LangGraph Blog Writer with automatic fallback chain.",
    ),
    "router": ModelConfig(
        key="router",
        task_type="text_generation",
        provider=_rt_prov,
        name=_rt_name,
        env_var="GEMINI_API_KEY / GROQ_API_KEY / NVIDIA_API_KEY / OPENROUTER_API_KEY / OPENAI_API_KEY",
        notes="Fast routing model for tool/mode decisions.",
    ),
    "research": ModelConfig(
        key="research",
        task_type="text_generation",
        provider=_rs_prov,
        name=_rs_name,
        env_var="GEMINI_API_KEY / NVIDIA_API_KEY / OPENROUTER_API_KEY / GROQ_API_KEY / OPENAI_API_KEY",
        notes="Long-context evidence extraction and synthesis.",
    ),
    "image_gen": ModelConfig(
        key="image_gen",
        task_type="image_generation",
        provider="cloudflare_workers_ai",
        name=IMAGE_GEN_MODEL,
        env_var="CLOUDFLARE_API_TOKEN",
        notes="Cloudflare Workers AI image generation (shares daily free Neurons with Cloudflare embeddings).",
    ),
    "embeddings": ModelConfig(
        key="embeddings",
        task_type="embedding",
        provider="gemini",
        name=EMBEDDING_MODEL,
        env_var="EMBEDDING_PROVIDER",
        notes="Zero-PyTorch hosted embeddings locked per collection (gemini | cloudflare | jina | nvidia).",
    ),
    "vector_store": ModelConfig(
        key="vector_store",
        task_type="vector_store",
        provider=VECTOR_STORE_PROVIDER,
        name=VECTOR_STORE_PROVIDER,
        env_var="VECTOR_STORE_PROVIDER",
        notes="Zero-card local SQLite vector DB (vectors.sqlite). Ephemeral on Render Free redeploys.",
    ),
    "reranking": ModelConfig(
        key="reranking",
        task_type="reranking",
        provider="cohere_or_jina",
        name=RERANK_MODEL,
        env_var="RERANK_ORDER",
        notes="Hosted reranker fallback chain (Cohere -> Jina -> raw RRF order).",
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

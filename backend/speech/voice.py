"""Local Whisper STT, Piper TTS, Cloudflare Aura-1 cloud TTS, and optional remote voice proxy."""

from io import BytesIO
import json
import logging
import os
from pathlib import Path
from threading import Lock
from typing import Tuple
from urllib.request import Request, urlopen
import wave

from fastapi.responses import Response

from backend.llm_apis.models import STT_MODEL, TTS_MODEL_PATH

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
logger = logging.getLogger(__name__)

VOICE_LOCK = Lock()
WHISPER_MODEL = None
PIPER_VOICE = None
CF_TTS_MODEL = os.getenv("CLOUDFLARE_TTS_MODEL", "@cf/deepgram/aura-1").strip()


def voice_proxy(route, content, content_type):
    """Forward voice requests to VOICE_SERVICE_URL when configured."""
    endpoint = os.getenv("VOICE_SERVICE_URL", "").strip().rstrip("/")
    if not endpoint:
        return None
    req = Request(endpoint + route, data=content, headers={"Content-Type": content_type})
    with urlopen(req, timeout=120) as upstream:
        return Response(content=upstream.read(), media_type=upstream.headers.get("Content-Type"))


def _cloudflare_tts_bytes(text: str, timeout: float = 25.0) -> Tuple[bytes, str]:
    """Synthesize speech MP3 via Cloudflare Workers AI Aura-1 (zero local RAM)."""
    acc = (os.getenv("CLOUDFLARE_ACCOUNT_ID") or "").strip()
    tok = (os.getenv("CLOUDFLARE_API_TOKEN") or "").strip()
    if not acc or not tok:
        raise RuntimeError("Cloudflare TTS credentials not configured.")
    url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{CF_TTS_MODEL}"
    req = Request(
        url,
        data=json.dumps({"text": text[:2000]}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {tok}",
            "Content-Type": "application/json",
            "User-Agent": "QueryLab/1.0",
        },
        method="POST",
    )
    with urlopen(req, timeout=timeout) as resp:
        data = resp.read()
        ctype = resp.headers.get("Content-Type") or "audio/mpeg"
    if not data:
        raise RuntimeError("Cloudflare TTS returned empty audio.")
    return data, ctype.split(";", 1)[0].strip() or "audio/mpeg"


def get_whisper():
    """Lazily load and cache the local faster-whisper CPU model."""
    global WHISPER_MODEL
    if WHISPER_MODEL is None:
        from faster_whisper import WhisperModel

        WHISPER_MODEL = WhisperModel(
            STT_MODEL, device="cpu", compute_type="int8", cpu_threads=2
        )
    return WHISPER_MODEL


def get_piper():
    """Lazily load and cache the local Piper TTS voice model."""
    global PIPER_VOICE
    if PIPER_VOICE is None:
        try:
            from piper_tts import PiperVoice
        except ImportError:
            from piper import PiperVoice
        path = Path(TTS_MODEL_PATH)
        if not path.is_absolute():
            path = ROOT_DIR / path
        if not path.is_file():
            raise FileNotFoundError("Piper voice model is not installed.")
        PIPER_VOICE = PiperVoice.load(str(path))
    return PIPER_VOICE


def transcribe_audio(content, content_type="application/octet-stream"):
    """Transcribe audio bytes via remote proxy or local Whisper."""
    proxy = voice_proxy("/api/voice/transcribe", content, content_type)
    if proxy is not None:
        return proxy
    with VOICE_LOCK:
        segments, _ = get_whisper().transcribe(BytesIO(content), beam_size=1, vad_filter=True)
        text = " ".join(segment.text.strip() for segment in segments).strip()
    return text


def synthesize_speech_with_type(text: str):
    """Synthesize speech via proxy -> local Piper TTS (default) -> Cloudflare Aura-1 TTS fallback.

    Set TTS_PROVIDER=cloudflare to prefer zero-RAM Cloudflare Aura-1 on Render Free.
    """
    proxy = voice_proxy("/api/voice/speak", json.dumps({"text": text}).encode(), "application/json")
    if proxy is not None:
        return proxy, (proxy.media_type or "audio/wav")

    prefer_cf = (os.getenv("TTS_PROVIDER") or "piper").strip().lower() == "cloudflare"
    has_cf = bool((os.getenv("CLOUDFLARE_ACCOUNT_ID") or "").strip() and (os.getenv("CLOUDFLARE_API_TOKEN") or "").strip())

    def _try_piper():
        output = BytesIO()
        with VOICE_LOCK:
            voice = get_piper()
            with wave.open(output, "wb") as wav_file:
                wav_file.setnchannels(1)
                wav_file.setsampwidth(2)
                wav_file.setframerate(int(getattr(getattr(voice, "config", None), "sample_rate", 22050)))
                voice.synthesize_wav(text, wav_file)
        return output.getvalue(), "audio/wav"

    order = ("cloudflare", "piper") if prefer_cf else ("piper", "cloudflare")
    last_exc = None
    for backend in order:
        if backend == "piper":
            try:
                return _try_piper()
            except Exception as exc:
                last_exc = exc
                logger.warning("Local Piper TTS unavailable (%s); trying next TTS backend", exc)
        elif backend == "cloudflare" and has_cf:
            try:
                return _cloudflare_tts_bytes(text)
            except Exception as exc:
                last_exc = exc
                logger.warning("Cloudflare Aura-1 TTS failed (%s); trying next TTS backend", exc)
    if last_exc is not None:
        raise last_exc
    raise FileNotFoundError("No TTS backend is available (install Piper model or configure Cloudflare).")


def synthesize_speech(text):
    """Backward-compatible wrapper returning Response or raw audio bytes."""
    data, _ = synthesize_speech_with_type(text)
    return data

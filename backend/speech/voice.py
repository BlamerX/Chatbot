"""Local Whisper STT, Piper TTS, and optional remote voice-service proxy."""

from io import BytesIO
import json
import os
from pathlib import Path
from threading import Lock
from urllib.request import Request, urlopen
import wave

from fastapi.responses import Response

from backend.llm_apis.models import STT_MODEL, TTS_MODEL_PATH

ROOT_DIR = Path(__file__).resolve().parent.parent.parent

VOICE_LOCK = Lock()
WHISPER_MODEL = None
PIPER_VOICE = None


def voice_proxy(route, content, content_type):
    """Forward voice requests to VOICE_SERVICE_URL when configured."""
    endpoint = os.getenv("VOICE_SERVICE_URL", "").strip().rstrip("/")
    if not endpoint:
        return None
    req = Request(endpoint + route, data=content, headers={"Content-Type": content_type})
    with urlopen(req, timeout=120) as upstream:
        return Response(content=upstream.read(), media_type=upstream.headers.get("Content-Type"))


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


def synthesize_speech(text):
    """Synthesize speech WAV bytes via remote proxy or local Piper."""
    proxy = voice_proxy("/api/voice/speak", json.dumps({"text": text}).encode(), "application/json")
    if proxy is not None:
        return proxy
    output = BytesIO()
    with VOICE_LOCK:
        with wave.open(output, "wb") as wav_file:
            get_piper().synthesize_wav(text, wav_file)
    return output.getvalue()

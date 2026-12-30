"""Speech pipeline for QueryLab (Whisper STT, Piper TTS, optional remote proxy)."""

from backend.speech.voice import get_piper, get_whisper, synthesize_speech, transcribe_audio, voice_proxy

__all__ = [
    "get_piper",
    "get_whisper",
    "synthesize_speech",
    "transcribe_audio",
    "voice_proxy",
]

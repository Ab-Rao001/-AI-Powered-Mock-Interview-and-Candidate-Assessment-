"""Server-side speech recognition with Whisper (faster-whisper, CTranslate2, CPU int8).

Audio is decoded and transcribed in memory and never stored. Besides the text, Whisper's
word timestamps give the speaking time and the silences between words, so pace and pauses
are measured from the actual recording rather than estimated.
"""
import io
import logging
import math
import threading

from app.config import settings

log = logging.getLogger("interviewai.speech")
LONG_PAUSE_SECONDS = 2.0
MAX_AUDIO_BYTES = 15 * 1024 * 1024  # ~10 minutes of compressed browser audio

_lock = threading.Lock()
_model = None
_failed = False


def _load():
    global _model, _failed
    if not settings.whisper_enabled or _failed:
        return None
    with _lock:
        if _model is None and not _failed:
            try:
                from faster_whisper import WhisperModel

                _model = WhisperModel(settings.whisper_model, device="cpu", compute_type="int8",
                                      download_root=str(settings.ml_cache_dir / "whisper"))
            except Exception as exc:  # missing package, no network on first run
                _failed = True
                log.warning("Whisper unavailable (%s)", type(exc).__name__)
    return _model


def status() -> dict:
    """Without loading the model (loading takes seconds)."""
    folder = settings.ml_cache_dir / "whisper" / f"models--Systran--faster-whisper-{settings.whisper_model}"
    return {"enabled": settings.whisper_enabled, "model": f"Whisper {settings.whisper_model}",
            "downloaded": folder.is_dir(), "loaded": _model is not None}


def available() -> bool:
    return settings.whisper_enabled and _load() is not None


PROMPT_CHARS = 600  # Whisper reads at most about 224 tokens of prompt; keep the end, nearest the new audio


def transcribe(audio: bytes, prompt: str = "") -> dict | None:
    """Transcript plus timing, or None if Whisper is unavailable. Raises ValueError for unreadable audio.
    ``prompt``: text that comes before this audio (the question, the answer so far): Whisper spells the subject's
    terms and continues the sentence the way the prompt does."""
    model = _load()
    if model is None:
        return None
    prompt = " ".join(prompt.split())[-PROMPT_CHARS:] or None
    with _lock:  # one transcription at a time: the CPU model is not shared safely across threads
        try:
            segments, info = model.transcribe(io.BytesIO(audio), language="en", vad_filter=True, word_timestamps=True, beam_size=1,
                                              initial_prompt=prompt)
            segments = list(segments)
        except Exception as exc:
            raise ValueError("The recording could not be decoded") from exc
    words = [w for s in segments for w in (s.words or [])]
    text = " ".join(s.text.strip() for s in segments).strip()
    pauses = [round(float(b.start - a.end), 2) for a, b in zip(words, words[1:]) if b.start - a.end >= 0.6]
    speaking = round(float(words[-1].end - words[0].start), 1) if words else 0.0
    confidence = (sum(math.exp(s.avg_logprob) for s in segments) / len(segments)) if segments else 0.0
    return {
        "text": text,
        "duration_seconds": round(float(info.duration), 1),
        "speaking_seconds": speaking,
        "pauses": pauses[:200],
        "long_pauses": sum(1 for p in pauses if p >= LONG_PAUSE_SECONDS),
        "confidence": round(min(1.0, max(0.0, confidence)), 2),
        "model": f"whisper-{settings.whisper_model}",
    }

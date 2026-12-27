"""Voice notes (PR #96): record audio, transcribe, then act.

Isaac confirmed the mic works but wants Kodra to RECORD his voice
like Muse/WhatsApp instead of typing a live transcript into the
composer. The browser records with MediaRecorder and sends the
audio base64 for this request only. It is validated in memory,
transcribed by an audio-capable provider (Gemini inline_data),
and never stored server-side or logged. If transcription fails
the caller refunds credits and shows VOICE_READ_ERROR - Kodra
never invents a transcript.
"""
import base64
import binascii
from typing import Any, Dict, Optional

MAX_AUDIO_BYTES = 6 * 1024 * 1024  # 6 MB decoded (~2 min voice note)
MAX_DURATION_SECONDS = 125  # client caps at 120s, small slack
ALLOWED_MIME_TYPES = ("audio/webm", "audio/mp4", "audio/wav",
                      "audio/ogg")

VOICE_READ_ERROR = (
    "Kodra couldn't hear that voice message this time. "
    "Your credits were not charged - record it again, "
    "or type your message instead."
)

_TRANSCRIBE_SYSTEM = (
    "You are Kodra's voice-note transcriber. Transcribe the "
    "attached audio exactly as spoken, in the speaker's own "
    "language (often Kinyarwanda or English). Reply with ONLY "
    "the transcript text - no explanation, no translation, no "
    "quotes. If the audio is silent or unintelligible, reply "
    "with exactly: [inaudible]"
)


class AudioValidationError(ValueError):
    """Friendly, user-safe validation failure (no base64 inside)."""


def _normalize_mime(raw: Any) -> str:
    mime = str(raw or "").strip().lower().split(";")[0].strip()
    if mime in ("audio/x-wav", "audio/wave"):
        mime = "audio/wav"
    if mime == "audio/m4a":
        mime = "audio/mp4"
    return mime


def _magic_ok(mime: str, decoded: bytes) -> bool:
    if mime == "audio/webm":
        return decoded.startswith(b"\x1a\x45\xdf\xa3")  # EBML
    if mime == "audio/mp4":
        return len(decoded) > 8 and decoded[4:8] == b"ftyp"
    if mime == "audio/wav":
        return decoded[:4] == b"RIFF" and decoded[8:12] == b"WAVE"
    if mime == "audio/ogg":
        return decoded.startswith(b"OggS")
    return False


def validate_audio(raw: Any) -> Optional[Dict[str, Any]]:
    """Validate one client-sent voice note, or None when absent.

    raw: {mime_type, data(base64), duration_seconds} or None.
    Raises AudioValidationError with a friendly message.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise AudioValidationError("Voice message was malformed.")
    mime = _normalize_mime(raw.get("mime_type") or raw.get("type"))
    if mime not in ALLOWED_MIME_TYPES:
        raise AudioValidationError(
            "That voice format can't be read. Record again in Kodra.")
    data = raw.get("data")
    if not isinstance(data, str) or not data:
        raise AudioValidationError("Voice message data is missing.")
    if data.startswith("data:"):
        _, _, data = data.partition(",")
    if len(data) > (MAX_AUDIO_BYTES * 4 // 3) + 1024:
        raise AudioValidationError(
            "Voice message is too long - keep it under 2 minutes.")
    try:
        decoded = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise AudioValidationError(
            "Voice message data is not valid base64.")
    if not decoded or len(decoded) > MAX_AUDIO_BYTES:
        raise AudioValidationError(
            "Voice message is too long - keep it under 2 minutes.")
    if not _magic_ok(mime, decoded):
        raise AudioValidationError(
            "Voice message contents do not match its audio format.")
    duration = raw.get("duration_seconds")
    try:
        duration = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        duration = None
    if duration is not None and duration > MAX_DURATION_SECONDS:
        raise AudioValidationError(
            "Voice message is too long - keep it under 2 minutes.")
    return {"mime_type": mime, "data": data,
            "duration_seconds": duration}


def transcribe_audio(provider: Any, audio: Dict[str, Any]) -> str:
    """Transcribe via an audio-capable provider. Raises the
    provider's ProviderError unchanged on failure; empty or
    [inaudible] also raises ValueError so the caller refunds
    and shows VOICE_READ_ERROR instead of acting on nothing."""
    text = provider.complete(_TRANSCRIBE_SYSTEM, [{
        "role": "user",
        "content": "Transcribe this voice message.",
        "audio": {"mime_type": audio["mime_type"],
                  "data": audio["data"]},
    }])
    transcript = str(text or "").strip()
    if not transcript or transcript.lower() == "[inaudible]":
        raise ValueError("inaudible")
    return transcript[:4000]

"""Configurable AI text-to-speech synthesis and audio duration probing."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

DEFAULT_TTS_API_URL = "https://api.openai.com/v1/audio/speech"
DEFAULT_TTS_MODEL = "tts-1"
DEFAULT_TTS_VOICE = "alloy"


class TTSError(RuntimeError):
    """Raised when TTS configuration is invalid or synthesis fails."""


def _redact_secret(message: str, secret: str) -> str:
    if secret and secret in message:
        return message.replace(secret, "[REDACTED]")
    return message


@dataclass(frozen=True)
class TTSSettings:
    api_key: str
    api_url: str = DEFAULT_TTS_API_URL
    model: str = DEFAULT_TTS_MODEL
    voice: str = DEFAULT_TTS_VOICE

    def __post_init__(self) -> None:
        if not self.api_key or not self.api_key.strip():
            raise TTSError(
                "Missing TTS_API_KEY. Set TTS_API_KEY in your environment to enable voice-over synthesis."
            )
        parsed = urlparse(self.api_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise TTSError(
                f"Invalid TTS_API_URL '{self.api_url}'. Provide a valid http:// or https:// endpoint."
            )
        if not self.model or not self.model.strip():
            raise TTSError("Invalid TTS_MODEL. Provide a non-empty TTS model name.")
        if not self.voice or not self.voice.strip():
            raise TTSError("Invalid TTS_VOICE. Provide a non-empty TTS voice name.")

    def __repr__(self) -> str:
        return (
            f"TTSSettings(api_key='[REDACTED]', api_url={self.api_url!r}, "
            f"model={self.model!r}, voice={self.voice!r})"
        )

    @classmethod
    def from_env(cls) -> "TTSSettings":
        api_key = (
            os.environ.get("TTS_API_KEY", "").strip()
            or os.environ.get("OPENAI_API_KEY", "").strip()
        )
        if not api_key:
            raise TTSError(
                "Missing TTS_API_KEY. Set TTS_API_KEY (or OPENAI_API_KEY) in your environment to enable voice-over synthesis."
            )
        api_url = os.environ.get("TTS_API_URL", DEFAULT_TTS_API_URL).strip() or DEFAULT_TTS_API_URL
        model = os.environ.get("TTS_MODEL", DEFAULT_TTS_MODEL).strip() or DEFAULT_TTS_MODEL
        voice = os.environ.get("TTS_VOICE", DEFAULT_TTS_VOICE).strip() or DEFAULT_TTS_VOICE
        return cls(api_key=api_key, api_url=api_url, model=model, voice=voice)


def synthesize_speech(text: str, output_path: str | Path, settings: TTSSettings) -> Path:
    """Synthesize narration text into an audio file via the configured TTS endpoint."""
    if not text or not text.strip():
        raise TTSError("Cannot synthesize empty narration text.")
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({
        "model": settings.model,
        "voice": settings.voice,
        "input": text,
    }).encode("utf-8")
    request = Request(
        settings.api_url,
        data=payload,
        headers={
            "Authorization": f"Bearer {settings.api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=90) as response:
            audio_bytes = response.read()
    except HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace").strip()
        except OSError:
            detail = ""
        detail = _redact_secret(detail, settings.api_key)
        suffix = f": {detail[:240]}" if detail else ""
        raise TTSError(
            f"TTS service returned HTTP {exc.code} from {settings.api_url}. "
            f"Check TTS_API_KEY, TTS_API_URL, TTS_MODEL, and TTS_VOICE{suffix}"
        ) from None
    except (URLError, TimeoutError, OSError) as exc:
        reason = _redact_secret(str(exc), settings.api_key)
        raise TTSError(f"TTS request failed: {reason}") from None

    if not audio_bytes:
        raise TTSError("TTS service returned an empty audio response.")
    dest.write_bytes(audio_bytes)
    return dest


def probe_audio_duration(audio_path: str | Path) -> float:
    """Return audio duration in seconds using ffprobe."""
    path = Path(audio_path)
    if not path.is_file():
        raise TTSError(f"Audio file not found for duration probing: {path}")
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        err = result.stderr.strip() or "ffprobe failed"
        raise TTSError(f"Failed to probe audio duration for {path.name}: {err}")
    try:
        duration = float(result.stdout.strip())
    except ValueError as exc:
        raise TTSError(f"Invalid duration returned by ffprobe for {path.name}: {result.stdout!r}") from exc
    if duration <= 0:
        raise TTSError(f"Audio file {path.name} has non-positive duration ({duration}s).")
    return duration

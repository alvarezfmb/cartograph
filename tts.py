"""Configurable AI text-to-speech synthesis and audio duration probing."""

from __future__ import annotations

import base64
import io
import json
import os
import re
import subprocess
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

DEFAULT_GEMINI_TTS_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_GEMINI_TTS_MODEL = "gemini-3.8-flash-lite-tts"
DEFAULT_GEMINI_TTS_VOICE = "Kore"
DEFAULT_GEMINI_TTS_STYLE = "clear, calm, informative software engineering narrator"

DEFAULT_TTS_API_URL = f"{DEFAULT_GEMINI_TTS_BASE_URL}/models/{DEFAULT_GEMINI_TTS_MODEL}:generateContent"
DEFAULT_TTS_MODEL = DEFAULT_GEMINI_TTS_MODEL
DEFAULT_TTS_VOICE = DEFAULT_GEMINI_TTS_VOICE

DEFAULT_OPENAI_TTS_API_URL = "https://api.openai.com/v1/audio/speech"
DEFAULT_OPENAI_TTS_MODEL = "tts-1"
DEFAULT_OPENAI_TTS_VOICE = "alloy"


class TTSError(RuntimeError):
    """Raised when TTS configuration is invalid or synthesis fails."""


def _redact_secret(message: str, secret: str) -> str:
    if secret and secret in message:
        return message.replace(secret, "[REDACTED]")
    return message


def _is_gemini_tts_url(url: str) -> bool:
    return "generativelanguage.googleapis.com" in url or ":generateContent" in url


def _normalize_gemini_tts_url(url: str, model: str) -> str:
    clean = url.rstrip("/")
    if clean.endswith(":generateContent"):
        return clean
    if "/models/" in clean:
        return f"{clean}:generateContent"
    return f"{clean}/models/{model}:generateContent"


def _pcm_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_bytes)
    return buf.getvalue()


def _extract_gemini_audio(response_bytes: bytes) -> bytes:
    try:
        payload = json.loads(response_bytes.decode("utf-8"))
        candidates = payload["candidates"]
        parts = candidates[0]["content"]["parts"]
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
        raise TTSError(f"Gemini TTS returned an unexpected response payload: {exc}") from exc

    for part in parts:
        if not isinstance(part, dict):
            continue
        inline = part.get("inlineData") or part.get("inline_data")
        if not isinstance(inline, dict) or not inline.get("data"):
            continue
        try:
            audio_bytes = base64.b64decode(inline["data"])
        except (ValueError, TypeError) as exc:
            raise TTSError(f"Gemini TTS returned invalid base64 audio data: {exc}") from exc
        if not audio_bytes:
            continue
        mime = str(inline.get("mimeType") or inline.get("mime_type") or "")
        if audio_bytes.startswith(b"RIFF") or "wav" in mime.lower():
            return audio_bytes
        rate_match = re.search(r"rate=(\d+)", mime)
        sample_rate = int(rate_match.group(1)) if rate_match else 24000
        return _pcm_to_wav_bytes(audio_bytes, sample_rate=sample_rate)

    raise TTSError("Gemini TTS response contained no audio inlineData.")


@dataclass(frozen=True)
class TTSSettings:
    api_key: str
    api_url: str = DEFAULT_TTS_API_URL
    model: str = DEFAULT_TTS_MODEL
    voice: str = DEFAULT_TTS_VOICE
    style: str = DEFAULT_GEMINI_TTS_STYLE

    def __post_init__(self) -> None:
        if not self.api_key or not self.api_key.strip():
            raise TTSError(
                "Missing GEMINI_API_KEY or TTS_API_KEY. Set GEMINI_API_KEY (or TTS_API_KEY) in your environment to enable voice-over synthesis."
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

    @property
    def is_gemini(self) -> bool:
        return _is_gemini_tts_url(self.api_url)

    @property
    def resolved_url(self) -> str:
        if self.is_gemini and self.api_url == DEFAULT_TTS_API_URL:
            return f"{DEFAULT_GEMINI_TTS_BASE_URL}/models/{self.model}:generateContent"
        if self.is_gemini:
            return _normalize_gemini_tts_url(self.api_url, self.model)
        return self.api_url

    def __repr__(self) -> str:
        return (
            f"TTSSettings(api_key='[REDACTED]', api_url={self.api_url!r}, "
            f"model={self.model!r}, voice={self.voice!r})"
        )

    @classmethod
    def from_env(cls) -> "TTSSettings":
        tts_key = os.environ.get("TTS_API_KEY", "").strip()
        gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
        openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
        api_key = tts_key or gemini_key or openai_key
        if not api_key:
            raise TTSError(
                "Missing GEMINI_API_KEY or TTS_API_KEY. Set GEMINI_API_KEY (or TTS_API_KEY) in your environment to enable voice-over synthesis."
            )

        explicit_url = os.environ.get("TTS_API_URL", "").strip()
        explicit_model = os.environ.get("TTS_MODEL", "").strip()
        explicit_voice = os.environ.get("TTS_VOICE", "").strip()
        style = os.environ.get("TTS_STYLE", DEFAULT_GEMINI_TTS_STYLE).strip() or DEFAULT_GEMINI_TTS_STYLE

        if explicit_url and not _is_gemini_tts_url(explicit_url):
            return cls(
                api_key=api_key,
                api_url=explicit_url,
                model=explicit_model or DEFAULT_OPENAI_TTS_MODEL,
                voice=explicit_voice or DEFAULT_OPENAI_TTS_VOICE,
                style=style,
            )

        if not explicit_url and not tts_key and not gemini_key and openai_key:
            return cls(
                api_key=api_key,
                api_url=DEFAULT_OPENAI_TTS_API_URL,
                model=explicit_model or DEFAULT_OPENAI_TTS_MODEL,
                voice=explicit_voice or DEFAULT_OPENAI_TTS_VOICE,
                style=style,
            )

        model = explicit_model or DEFAULT_GEMINI_TTS_MODEL
        voice = explicit_voice or DEFAULT_GEMINI_TTS_VOICE
        api_url = _normalize_gemini_tts_url(explicit_url, model) if explicit_url else f"{DEFAULT_GEMINI_TTS_BASE_URL}/models/{model}:generateContent"
        return cls(api_key=api_key, api_url=api_url, model=model, voice=voice, style=style)


def synthesize_speech(text: str, output_path: str | Path, settings: TTSSettings) -> Path:
    """Synthesize narration text into an audio file via the configured TTS endpoint."""
    if not text or not text.strip():
        raise TTSError("Cannot synthesize empty narration text.")
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    target_url = settings.resolved_url

    if settings.is_gemini:
        body: dict[str, object] = {
            "contents": [{
                "role": "user",
                "parts": [{
                    "text": text,
                    "speech_metadata": {"style": settings.style},
                }],
            }],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "voice": settings.voice,
                    }
                },
            },
        }
        headers = {
            "x-goog-api-key": settings.api_key,
            "Content-Type": "application/json",
        }
    else:
        body = {
            "model": settings.model,
            "voice": settings.voice,
            "input": text,
        }
        headers = {
            "Authorization": f"Bearer {settings.api_key}",
            "Content-Type": "application/json",
        }

    encoded_body = json.dumps(body).encode("utf-8")
    response_bytes = b""
    max_attempts = 4
    for attempt in range(max_attempts):
        request = Request(
            target_url,
            data=encoded_body,
            headers=headers,
            method="POST",
        )
        try:
            with urlopen(request, timeout=90) as response:
                response_bytes = response.read()
            break
        except HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace").strip()
            except OSError:
                detail = ""
            if exc.code in (429, 503) and attempt < max_attempts - 1:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                try:
                    wait_sec = min(30.0, max(1.0, float(retry_after))) if retry_after else float(4 * (attempt + 1))
                except ValueError:
                    wait_sec = float(4 * (attempt + 1))
                time.sleep(wait_sec)
                continue
            detail = _redact_secret(detail, settings.api_key)
            suffix = f": {detail[:240]}" if detail else ""
            raise TTSError(
                f"TTS service returned HTTP {exc.code} from {target_url}. "
                f"Check GEMINI_API_KEY / TTS_API_KEY, TTS_API_URL, TTS_MODEL, and TTS_VOICE{suffix}"
            ) from None
        except (URLError, TimeoutError, OSError) as exc:
            reason = _redact_secret(str(exc), settings.api_key)
            raise TTSError(f"TTS request failed: {reason}") from None

    if not response_bytes:
        raise TTSError("TTS service returned an empty audio response.")

    audio_bytes = _extract_gemini_audio(response_bytes) if settings.is_gemini else response_bytes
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

"""Turns a voice note into text.

Off unless SPEECH=groq: a recording holds a real person's voice, and with Groq it leaves this
computer, so use it for test chats only. A local model can take its place later by offering the
same ``model`` and ``transcribe``.
"""

from __future__ import annotations

import logging
from typing import Protocol

import httpx

from app.config import Settings
from app.schemas import AUDIO_TYPES

log = logging.getLogger(__name__)
URL = "https://api.groq.com/openai/v1/audio/transcriptions"
MAX_CHARS = 4000


class Speech(Protocol):
    model: str

    def transcribe(self, data: bytes, mime: str) -> str | None: ...


class GroqSpeech:
    def __init__(self, model: str, api_key: str, *, timeout_s: float = 30, transport: httpx.BaseTransport | None = None) -> None:
        self.model = model
        self._http = httpx.Client(headers={"Authorization": f"Bearer {api_key}"}, timeout=timeout_s, transport=transport)

    def transcribe(self, data: bytes, mime: str) -> str | None:
        """None when nothing was said or the model could not be reached. The message goes on without
        a transcript, so this never raises. The log gets no more than the status: answers can quote the key."""
        try:
            resp = self._http.post(URL, data={"model": self.model, "response_format": "verbose_json", "temperature": "0"},
                                   files={"file": (f"voice.{AUDIO_TYPES[mime]}", data, mime)})
        except httpx.HTTPError as exc:
            log.warning("a voice note was not written down: %s", type(exc).__name__)
            return None
        if resp.status_code != 200:
            log.warning("a voice note was not written down: Groq answered HTTP %s", resp.status_code)
            return None
        try:
            heard = [s["text"].strip() for s in resp.json()["segments"] if not _made_up(s)]
        except (ValueError, KeyError, TypeError, AttributeError):
            log.warning("a voice note was not written down: Groq sent an unexpected answer")
            return None
        return " ".join(filter(None, heard))[:MAX_CHARS] or None


def _made_up(segment: dict) -> bool:
    """Whisper writes phrases such as "Thank you" over silence. Both numbers are Whisper's own defaults."""
    return segment.get("no_speech_prob", 0) > 0.6 and segment.get("avg_logprob", 0) < -1


def make_speech(settings: Settings) -> Speech | None:
    if settings.speech == "off":
        return None
    key = settings.groq_api_key.get_secret_value()
    if not key:
        raise ValueError("SPEECH=groq needs GROQ_API_KEY in backend/.env")
    return GroqSpeech(settings.groq_speech_model, key)

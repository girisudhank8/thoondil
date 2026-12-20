"""Reply drafters. ``StubDrafter`` needs no model (light laptops, demos, tests);
``OllamaDrafter`` runs Qwen3 locally through Ollama (LLM-capable laptops)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Protocol

import ollama

from thoondil_conversation.config import Settings
from thoondil_conversation.prompts import PERSONA_DEFAULT, Turn, build_messages


class DrafterError(RuntimeError):
    """The drafter could not produce a reply (model down, timeout, empty output)."""


class Drafter(Protocol):
    model_name: str

    def draft(self, turns: Sequence[Turn]) -> str: ...
    def check_ready(self) -> None: ...


STUB_REPLIES = (
    "Hello, who is this? How did you get my number?",
    "Sari, what is this job exactly? Enna velai?",
    "How much do I have to pay first, and to whom?",
    "Ok wait, let me check with my family and tell you.",
)


class StubDrafter:
    """Canned replies cycled by the number of suspect turns. Drafts are labelled
    ``stub`` so the console never passes them off as model output."""

    model_name = "stub"

    def draft(self, turns: Sequence[Turn]) -> str:
        n = sum(1 for t in turns if t["role"] == "suspect")
        return STUB_REPLIES[(n - 1) % len(STUB_REPLIES)]

    def check_ready(self) -> None:
        return None


_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL)
_THINK_OPEN = re.compile(r"<think>.*\Z", re.DOTALL)


def strip_think(text: str) -> str:
    text = _THINK_BLOCK.sub("", text)
    text = _THINK_OPEN.sub("", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


class OllamaDrafter:
    def __init__(self, model: str, base_url: str, timeout_s: float, persona: str = PERSONA_DEFAULT) -> None:
        self.model_name = model
        self._base_url = base_url
        self._persona = persona
        self._client = ollama.Client(host=base_url, timeout=timeout_s)

    def draft(self, turns: Sequence[Turn]) -> str:
        try:
            resp = self._client.chat(
                model=self.model_name,
                messages=build_messages(turns, self._persona),
                think=False,
                options={"temperature": 0.7, "num_predict": 256},
            )
            text = strip_think(resp.message.content or "")
        except Exception as exc:  # network, timeout, model errors: all retryable
            raise DrafterError(f"{self.model_name} at {self._base_url} failed: {exc}") from exc
        if not text:
            raise DrafterError(f"{self.model_name} returned an empty reply")
        return text

    def check_ready(self) -> None:
        try:
            self._client.show(self.model_name)
        except Exception as exc:
            raise DrafterError(
                f"model {self.model_name} not available at {self._base_url}; "
                "run: docker compose --profile llm up -d"
            ) from exc


def make_drafter(settings: Settings) -> Drafter:
    if settings.drafter == "stub":
        return StubDrafter()
    return OllamaDrafter(settings.llm_model, settings.ollama_base_url, settings.llm_timeout_s)

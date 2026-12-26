"""Reply drafters. ``StubDrafter`` needs no model (demos, tests); ``GroqDrafter``
calls a model hosted by Groq, so suspect text leaves this machine (test
conversations only); ``OllamaDrafter`` runs a model locally through Ollama."""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Sequence
from typing import Any, Protocol

import httpx
import ollama

from app.config import Settings
from app.modules.agent.personas import persona_prompt
from app.modules.agent.planner import TurnPlan
from app.modules.agent.prompts import PERSONA_DEFAULT, Turn, build_messages, reply_language, turn_hint


class DrafterError(RuntimeError):
    """The drafter could not produce a reply (model down, timeout, empty output).
    ``retry_after_s``: when the model's host says to try again, if it said so."""

    def __init__(self, message: str, retry_after_s: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s


class Drafter(Protocol):
    model_name: str

    def draft(self, turns: Sequence[Turn], missing: Sequence[str] | None = None,
              persona: str | None = None, plan: TurnPlan | None = None) -> str: ...
    def check_ready(self) -> None: ...


STUB_REPLIES = (
    "Hello, who is this? How did you get my number?",
    "Sari, what is this job exactly? Enna velai?",
    "How much do I have to pay first, and to whom?",
    "Ok wait, let me check with my family and tell you.",
)
STUB_OPENER = "Hello, who is this? How did you get my number?"
STUB_SLOT_REPLIES = {
    "payment_identifier": "How much do I have to pay first, and to whom?",
    "alternate_contact": "Is there any other number I can call you on?",
    "platform_or_website": "Which website or app is this? I want to check it once.",
    "operator_names": "What is your good name, and which company is this?",
    "claimed_location": "Where is your office? Chennai ah?",
}
STUB_DONE = "Ok wait, let me check with my family and tell you."
STUB_ACTION_REPLIES = {
    "hand_over": "Are you ok? Please talk to someone at home.",
    "stay_in_character": "What? I did not understand. You only messaged me first.",
    "probe_contradiction": "Wait, earlier you told a different place no? I am confused.",
    "engage": "Ok ok, I am listening. Tell me slowly.",
}
STUB_DEFLECT_REPLIES = {
    "OTP": "OTP? My phone is not showing any message, network problem here.",
    "ID": "My ID card is with my brother, he will come at night only.",
    "remote": "My phone has no space to install any app.",
    "video": "Video call is not possible now, people are at home.",
}


class StubDrafter:
    """Canned replies. Without a ledger they cycle by the number of suspect turns;
    with one they ask for the first missing slot. Drafts are labelled ``stub`` so
    the console never passes them off as model output."""

    model_name = "stub"

    def draft(self, turns: Sequence[Turn], missing: Sequence[str] | None = None,
              persona: str | None = None, plan: TurnPlan | None = None) -> str:
        text = self._reply(turns, missing, plan)
        return f"{plan.detail}. {text}" if plan is not None and plan.detail else text

    def _reply(self, turns: Sequence[Turn], missing: Sequence[str] | None, plan: TurnPlan | None) -> str:
        taught = next((x.better for x in plan.lessons if x.better), None) if plan is not None else None
        if taught:
            return taught
        n = sum(1 for t in turns if t["role"] == "suspect")
        if missing is None:
            return STUB_REPLIES[(n - 1) % len(STUB_REPLIES)]
        if plan is not None and plan.action == "deflect":
            return next(text for word, text in STUB_DEFLECT_REPLIES.items() if word in plan.reason)
        if plan is not None and plan.action in STUB_ACTION_REPLIES:
            return STUB_ACTION_REPLIES[plan.action]
        if n <= 1:
            return STUB_OPENER
        return STUB_SLOT_REPLIES[missing[0]] if missing else STUB_DONE

    def check_ready(self) -> None:
        return None


_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL)
_THINK_OPEN = re.compile(r"<think>.*\Z", re.DOTALL)


def strip_think(text: str) -> str:
    text = _THINK_BLOCK.sub("", text)
    text = _THINK_OPEN.sub("", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


_TYPED = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2026": "..."})


def phone_text(text: str) -> str:
    """Swap typeset punctuation, which gives away a machine, for what a phone keyboard types,
    and drop the second half of a reply that says everything twice."""
    text = re.sub(r"\s*[\u2013\u2014]\s*", ", ", text.translate(_TYPED)).strip()
    half = len(text) // 2
    first = text[:half].strip()
    return first if len(first) >= 20 and first == text[half:].strip() else text


class OllamaDrafter:
    def __init__(self, model: str, base_url: str, timeout_s: float, persona: str = PERSONA_DEFAULT) -> None:
        self.model_name = model
        self._base_url = base_url
        self._persona = persona
        self._client = ollama.Client(host=base_url, timeout=timeout_s)

    def draft(self, turns: Sequence[Turn], missing: Sequence[str] | None = None,
              persona: str | None = None, plan: TurnPlan | None = None) -> str:
        system = persona_prompt(persona) if persona else self._persona
        try:
            resp = self._client.chat(
                model=self.model_name,
                messages=build_messages(turns, system, turn_hint(missing, plan, reply_language(turns))),
                think=False,
                options={"temperature": 0.7, "num_predict": 256},
            )
            text = phone_text(strip_think(resp.message.content or ""))
        except Exception as exc:  # network, timeout, model errors: all retryable
            raise DrafterError(f"{self.model_name} at {self._base_url} failed: {exc}") from exc
        if resp.done_reason == "length":  # thinking-only models ignore think=False and never reach the reply
            raise DrafterError(f"{self.model_name} was cut off before it finished the reply")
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


GROQ_BASE_URL = "https://api.groq.com/openai/v1"
GROQ_MAX_WAIT_S = 30  # wait out a per-minute limit; a daily limit fails instead
GROQ_MAX_RETRIES = 2


def _groq_reasoning(model: str) -> dict[str, Any]:
    """Keep hidden reasoning short, and out of the reply. Groq answers 400 to a
    value the model does not support, so unknown models get no setting."""
    if model.startswith("openai/gpt-oss"):
        return {"reasoning_effort": "low", "include_reasoning": False}
    if model.startswith("qwen/"):
        return {"reasoning_effort": "none"}
    return {}


class GroqDrafter:
    def __init__(self, model: str, api_key: str, timeout_s: float, persona: str = PERSONA_DEFAULT, *,
                 max_wait_s: float = GROQ_MAX_WAIT_S,
                 transport: httpx.BaseTransport | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.model_name = model
        self._has_key = bool(api_key)
        self._persona = persona
        self._max_wait_s = max_wait_s
        self._sleep = sleep
        self._client = httpx.Client(headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
                                    timeout=timeout_s, transport=transport)

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        # Error texts never quote the response or the key: they end up in logs.
        if not self._has_key:
            raise DrafterError("GROQ_API_KEY is not set; add it to backend/.env")
        for attempt in range(GROQ_MAX_RETRIES + 1):
            try:
                resp = self._client.request(method, GROQ_BASE_URL + path, json=body)
            except httpx.HTTPError as exc:
                raise DrafterError(f"Groq request failed: {exc}") from exc
            if resp.status_code != 429:
                break
            try:
                wait = float(resp.headers.get("retry-after", ""))
            except ValueError:
                wait = GROQ_MAX_WAIT_S
            if wait > self._max_wait_s or attempt == GROQ_MAX_RETRIES:
                raise DrafterError(f"Groq rate limit reached for {self.model_name}; retry after {wait:.0f} s", wait)
            self._sleep(wait)
        if resp.status_code in (401, 403):
            raise DrafterError(f"Groq refused the key (HTTP {resp.status_code}); check GROQ_API_KEY in backend/.env")
        if resp.status_code != 200:
            raise DrafterError(f"Groq answered HTTP {resp.status_code} for {self.model_name}")
        try:
            return resp.json()
        except ValueError as exc:
            raise DrafterError("Groq sent an answer that is not JSON") from exc

    def draft(self, turns: Sequence[Turn], missing: Sequence[str] | None = None,
              persona: str | None = None, plan: TurnPlan | None = None) -> str:
        system = persona_prompt(persona) if persona else self._persona
        return self.complete(build_messages(turns, system, turn_hint(missing, plan, reply_language(turns))))

    def complete(self, messages: list[dict[str, str]]) -> str:
        data = self._request("POST", "/chat/completions", {
            "model": self.model_name,
            "messages": messages,
            "temperature": 0.7,
            "max_completion_tokens": 1024,  # includes the hidden reasoning
            **_groq_reasoning(self.model_name),
        })
        try:
            choice = data["choices"][0]
            text = phone_text(strip_think(choice["message"]["content"] or ""))
        except (KeyError, IndexError, TypeError) as exc:
            raise DrafterError(f"{self.model_name} sent an unexpected answer") from exc
        if choice.get("finish_reason") == "length":
            raise DrafterError(f"{self.model_name} was cut off before it finished the reply")
        if not text:
            raise DrafterError(f"{self.model_name} returned an empty reply")
        return text

    def check_ready(self) -> None:
        data = self._request("GET", "/models")
        try:
            ids = {m["id"] for m in data["data"]}
        except (KeyError, TypeError) as exc:
            raise DrafterError("Groq sent an unexpected model list") from exc
        if self.model_name not in ids:
            raise DrafterError(f"Groq does not offer {self.model_name}; set GROQ_MODEL to one of: "
                               + ", ".join(sorted(ids)))


def make_drafter(settings: Settings, *, wait_out_limits: bool = True) -> Drafter:
    """``wait_out_limits=False`` for the live agent: its runner retries a message later,
    while a wait here would hold up approvals and every other chat."""
    if settings.drafter == "stub":
        return StubDrafter()
    if settings.drafter == "groq":
        return GroqDrafter(settings.groq_model, settings.groq_api_key.get_secret_value(), settings.groq_timeout_s,
                           max_wait_s=GROQ_MAX_WAIT_S if wait_out_limits else 0)
    return OllamaDrafter(settings.llm_model, settings.ollama_base_url, settings.llm_timeout_s)

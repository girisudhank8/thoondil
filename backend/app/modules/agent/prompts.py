"""Persona prompt and chat-message assembly for the drafter."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal, TypedDict

from app.modules.agent.personas import DEFAULT_PERSONA, persona_prompt


class Turn(TypedDict):
    role: Literal["suspect", "ai", "investigator"]
    text: str
    message_id: str


# The "default" persona; the others are in personas.py.
PERSONA_DEFAULT = persona_prompt(DEFAULT_PERSONA)

_ROLE = {"suspect": "user", "ai": "assistant", "investigator": "assistant"}


SLOT_PHRASES = {
    "payment_identifier": "how and where they want the payment (UPI ID, bank account or QR)",
    "alternate_contact": "another number, WhatsApp or Telegram ID to reach them",
    "platform_or_website": "the website or app they are using",
    "operator_names": "their name and the company or agency they claim",
    "claimed_location": "where they say they are based",
}


def objectives_hint(missing: Sequence[str]) -> str | None:
    """System-prompt line steering the reply toward the first unknown ledger slot."""
    if not missing:
        return None
    phrases = "; ".join(SLOT_PHRASES[m] for m in missing)
    return (f"You still do not know: {phrases}. If it fits naturally, steer toward the "
            "first one. Ask for only one thing at a time.")


def build_messages(turns: Sequence[Turn], persona: str, hint: str | None = None) -> list[dict[str, str]]:
    system = persona if hint is None else f"{persona}\n\n{hint}"
    return [{"role": "system", "content": system}] + [
        {"role": _ROLE[t["role"]], "content": t["text"]} for t in turns
    ]

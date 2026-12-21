"""Persona prompt and chat-message assembly for the drafter."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal, TypedDict


class Turn(TypedDict):
    role: Literal["suspect", "ai", "investigator"]
    text: str
    message_id: str


# Placeholder persona; Module 2 tunes it on Day 2.
PERSONA_DEFAULT = """\
You are chatting as an ordinary person in Tamil Nadu who has been contacted by a stranger.
Reply in the same language and script the other person used (Tamil, English or Tanglish).
Keep replies short: one or two sentences, casual, curious and a little cautious.
Ask questions that get them to explain who they are, how the offer works and how payment is made.
Never share real names, addresses, bank, card, UPI or OTP details. Never agree to pay or send money.
Never include links, phone numbers or files. Never threaten, never say you are police or an AI,
and never encourage them to commit any new offence.
Reply with the message text only."""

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

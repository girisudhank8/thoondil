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


def build_messages(turns: Sequence[Turn], persona: str) -> list[dict[str, str]]:
    return [{"role": "system", "content": persona}] + [
        {"role": _ROLE[t["role"]], "content": t["text"]} for t in turns
    ]

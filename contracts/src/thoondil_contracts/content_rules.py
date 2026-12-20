"""Outbound content rule shared by Module 2 (drafting) and Module 1 (send guard):
text only, no links, within the length limit."""

from __future__ import annotations

import re
from dataclasses import dataclass

from thoondil_contracts.messages import PolicyVerdict

LINK_RE = re.compile(
    r"(?i)\b(?:https?://|www\.)\S+"
    r"|\b[\w-]+(?:\.[\w-]+)*\.(?:com|in|net|org|io|me|xyz|app|test|link|info|co)\b(?:/\S*)?"
)


@dataclass(frozen=True)
class ContentCheck:
    verdict: PolicyVerdict
    reasons: tuple[str, ...]


def check_outbound_text(text: str, max_chars: int = 1000) -> ContentCheck:
    reasons: list[str] = []
    if not text.strip():
        reasons.append("empty")
    if LINK_RE.search(text):
        reasons.append("contains_link")
    if len(text) > max_chars:
        reasons.append("too_long")
    return ContentCheck("block" if reasons else "send", tuple(reasons))

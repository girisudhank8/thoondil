"""DEV ONLY: a stand-in for Module 3's detector pass, so the objectives ledger
can be demonstrated on a light laptop without Module 3.

Every indicator it emits has a detector name starting ``dev-stub.``, and the
console marks those DEV. It finds UPI IDs, emails, Indian mobile numbers,
WhatsApp and Telegram links and other links; nothing else. Module 3 replaces it.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from datetime import datetime

from thoondil_contracts import (
    LINK_RE,
    Indicator,
    IndicatorsExtracted,
    NormalizedMessage,
    decode,
    sha256_hex,
    topics,
)
from thoondil_conversation.ports import Publisher

EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
UPI_RE = re.compile(r"\b[\w.-]{2,256}@[A-Za-z]{2,64}\b(?![.\w])")
PHONE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")
WHATSAPP_RE = re.compile(r"wa\.me/\+?\d+")
TELEGRAM_RE = re.compile(r"t\.me/[\w+]+")

Span = tuple[int, int]


def _inside(span: Span, taken: list[Span]) -> bool:
    return any(a <= span[0] and span[1] <= b for a, b in taken)


def _overlaps(span: Span, taken: list[Span]) -> bool:
    return any(span[0] < b and a < span[1] for a, b in taken)


def _find(text: str) -> list[tuple[str, str, Span]]:
    out: list[tuple[str, str, Span]] = []
    emails = [m.span() for m in EMAIL_RE.finditer(text)]
    out += [("email", text[a:b], (a, b)) for a, b in emails]
    out += [("upi_id", m.group(), m.span()) for m in UPI_RE.finditer(text)
            if not _overlaps(m.span(), emails)]
    out += [("phone", m.group(), m.span()) for m in PHONE_RE.finditer(text)]
    chat_links = []
    for typ, rx in (("whatsapp_link", WHATSAPP_RE), ("telegram_link", TELEGRAM_RE)):
        for m in rx.finditer(text):
            chat_links.append(m.span())
            out.append((typ, m.group(), m.span()))
    out += [("url", m.group(), m.span()) for m in LINK_RE.finditer(text)
            if not _overlaps(m.span(), chat_links) and not _inside(m.span(), emails)
            and not _overlaps(m.span(), emails)]
    # a phone number inside a WhatsApp link is the link's, not a separate phone
    return [f for f in out if f[0] != "phone" or not _inside(f[2], chat_links)]


def extract(msg: NormalizedMessage,
            clock: Callable[[], datetime] | None = None) -> IndicatorsExtracted | None:
    if msg.case_ref is None or not msg.text:
        return None
    source = sha256_hex(msg.text)
    indicators = []
    for typ, value, span in sorted(_find(msg.text), key=lambda f: f[2]):
        norm = value.lower()
        indicators.append(Indicator(
            # stable per message and value, so a redelivered message is not double-counted
            indicator_id="ind_dev_" + sha256_hex(f"{msg.message_id}|{typ}|{norm}")[:20],
            case_ref=msg.case_ref, conversation_id=msg.conversation_id,
            source_message_id=msg.message_id, source_sha256=source, type=typ, value=value,
            value_norm=norm, cls="observed", span=span, detector=f"dev-stub.{typ}",
            valid_format=True, confidence=0.5, pass_="detectors",
        ))
    if not indicators:
        return None
    return IndicatorsExtracted(message_id=msg.message_id, case_ref=msg.case_ref,
                               conversation_id=msg.conversation_id, pass_="detectors",
                               indicators=indicators)


class DevExtractor:
    def __init__(self, publisher: Publisher) -> None:
        self._publisher = publisher

    def handle(self, stream: str, fields: Mapping) -> str:
        msg = decode(fields, NormalizedMessage)
        if msg.direction != "inbound" or msg.author_role != "suspect":
            return "extracted:0"
        ev = extract(msg)
        if ev is None:
            return "extracted:0"
        self._publisher.publish(topics.INDICATORS_EXTRACTED, ev)
        return f"extracted:{len(ev.indicators)}"

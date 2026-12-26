"""What a message carries besides its text, in words: one version for the officer, one for the model."""

from __future__ import annotations

import re

from app.schemas import Attachment, NormalizedMessage

NOTE_RE = re.compile(r"\[sent [^\]\n]{1,40}\]")
"""Our own notes in a turn. They are English whatever the suspect writes."""


def for_officer(msg: NormalizedMessage) -> list[str]:
    if not msg.attachments and not msg.text.strip():
        return ["No text: a sticker, voice note or other file"]
    return [f"Photo with a QR code: {', '.join(a.qr)}" if a.qr else "Photo" for a in msg.attachments]


def for_model(msg: NormalizedMessage) -> str:
    """The text of the suspect's turn. What a QR code says is left out: it is the suspect's
    text in a place nobody reads, so it could carry instructions for the model."""
    notes = [_note(a) for a in msg.attachments]
    if not notes and not msg.text.strip():
        notes = ["[sent something without text]"]
    return "\n".join([msg.text, *notes] if msg.text.strip() else notes)


def _note(a: Attachment) -> str:
    if any(q.lower().startswith("upi:") for q in a.qr):
        return "[sent a payment QR code]"
    return "[sent a picture with a QR code]" if a.qr else "[sent a picture]"

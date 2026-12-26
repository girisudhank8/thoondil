"""What a message carries besides its text, in words: one version for the officer, one for the model."""

from __future__ import annotations

import re

from app.modules.profiling.extract import is_payment_code
from app.schemas import Attachment, NormalizedMessage

VOICE = "[sent a voice note]"
NOTE_RE = re.compile(r"\[sent [^\]\n]{1,40}\]")
"""Our own notes in a turn. They are English whatever the suspect writes."""


def for_officer(msg: NormalizedMessage) -> list[str]:
    lost = [f"{'Voice note' if kind == 'voice' else 'Photo'} that could not be saved" for kind in msg.not_kept]
    if not msg.attachments and not lost and not msg.text.strip():
        return ["No text: a sticker or other file"]
    return [_label(a) for a in msg.attachments] + lost


def _label(a: Attachment) -> str:
    if a.type == "voice":
        return f'Voice note, written down by software: "{a.transcript}"' if a.transcript else "Voice note, not written down"
    return f"Photo with a QR code: {', '.join(a.qr)}" if a.qr else "Photo"


def said(msg: NormalizedMessage) -> str:
    """Everything the suspect said, typed or spoken, for the rules that read a message."""
    return "\n".join(filter(None, [msg.text.strip(), *(a.transcript for a in msg.attachments)]))


def for_model(msg: NormalizedMessage) -> str:
    """The text of the suspect's turn. What a QR code says is left out: it is the suspect's
    text in a place nobody reads, so it could carry instructions for the model."""
    notes = [_note(a) for a in msg.attachments] + [VOICE if kind == "voice" else "[sent a picture]" for kind in msg.not_kept]
    if not notes and not msg.text.strip():
        notes = ["[sent something without text]"]
    return "\n".join([msg.text, *notes] if msg.text.strip() else notes)


def _note(a: Attachment) -> str:
    if a.type == "voice":
        return f"{VOICE} {a.transcript}" if a.transcript else VOICE
    if any(is_payment_code(q) for q in a.qr):
        return "[sent a payment QR code]"
    return "[sent a picture with a QR code]" if a.qr else "[sent a picture]"

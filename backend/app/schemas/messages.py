"""NormalizedMessage v1 (Module 1 owns the schema; reconciled with Modules 2 and 4)."""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, Field

from app.schemas._base import Sha256Hex, WireModel

Direction = Literal["inbound", "outbound"]
AuthorRole = Literal["suspect", "ai", "investigator", "system"]
Origin = Literal["ai_approved", "human_manual"]
PolicyVerdict = Literal["send", "hold", "block"]
# the recordings we keep, and their file extensions
AUDIO_TYPES = {"audio/ogg": "ogg", "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/wav": "wav", "audio/x-wav": "wav"}


class Sender(WireModel):
    platform_user_id: str
    handle: str | None = None
    display_name: str | None = None


class Attachment(WireModel):
    type: str
    mime: str
    size: int = Field(alias="bytes", ge=0)
    ref: str
    sha256: Sha256Hex
    qr: list[str] = []  # the text of each QR code in the picture, exactly as read
    transcript: str | None = None  # what a speech model heard in a recording; it can be wrong
    transcribed_by: str | None = None  # that model


class NormalizedMessage(WireModel):
    schema_: Literal["normalized_message/1"] = Field("normalized_message/1", alias="schema")
    message_id: str
    case_ref: str | None = None  # None while the conversation is Unassigned
    engagement_id: str | None = None
    conversation_id: str
    platform: str
    channel: str | None = None
    account_id: str
    platform_conversation_id: str | None = None
    direction: Direction
    author_role: AuthorRole
    origin: Origin | None = None  # outbound only
    sender: Sender
    platform_message_id: str | None = None
    reply_to_platform_message_id: str | None = None
    sent_at: AwareDatetime | None = None
    received_at: AwareDatetime
    text: str = ""
    links: list[str] = []
    attachments: list[Attachment] = []
    not_kept: list[Literal["photo", "voice"]] = []  # files they sent that we could not save
    raw_ref: str | None = None
    raw_sha256: Sha256Hex | None = None
    chain_seq: int | None = None
    simulated: bool = False

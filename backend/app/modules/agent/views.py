"""Read-side views over the Redis streams the console shows.

Redis entry IDs (``<ms>-<seq>``) are ordered only *within* one stream: two
streams written in the same millisecond both get ``<ms>-0``. So drafts are
compared with drafts, inbound with inbound, and a cross-stream transcript is
ordered by message timestamp. IDs are compared numerically, never as strings.
"""

from __future__ import annotations

import logging
from datetime import datetime
from collections.abc import Collection
from typing import Literal, TypeVar

import redis
from pydantic import BaseModel

from app.modules.agent.attachments import for_officer
from app.schemas import (
    ContractError,
    DeliveryReceipt,
    DraftDecision,
    DraftPending,
    NormalizedMessage,
    OutboundRequest,
    WireModel,
    decode,
)

log = logging.getLogger(__name__)

T = TypeVar("T", bound=WireModel)
DraftStatus = Literal["pending", "decided", "superseded", "cancelled"]


def entry_key(entry_id: str) -> tuple[int, int]:
    ms, _, seq = entry_id.partition("-")
    return int(ms), int(seq or 0)


def read_topic(r: redis.Redis, topic: str, model: type[T]) -> list[tuple[str, T]]:
    out: list[tuple[str, T]] = []
    for entry_id, fields in r.xrange(topic):
        try:
            out.append((entry_id, decode(fields, model)))
        except ContractError as exc:
            log.warning("skipping undecodable %s entry %s: %s", topic, entry_id, exc)
    return out


def classify_drafts(
    drafts: list[tuple[str, DraftPending]],
    decisions: list[DraftDecision],
    inbound: list[tuple[str, NormalizedMessage]],
    cancelled: Collection[str] = (),
) -> dict[str, DraftStatus]:
    """A draft is decided once any decision names it. Otherwise it is superseded
    when a later draft exists for its conversation (draft stream order) or a
    suspect message arrived after the one it replies to (inbound stream order),
    which is when the agent discards it too. A draft that case.control cancelled
    (a ``cancelled`` outcome) is ``cancelled``."""
    decided = {d.draft_id for d in decisions}

    latest_draft: dict[str, tuple[int, int]] = {}
    for entry_id, draft in drafts:
        key = entry_key(entry_id)
        latest_draft[draft.conversation_id] = max(latest_draft.get(draft.conversation_id, key), key)

    inbound_key: dict[str, tuple[int, int]] = {}
    latest_inbound: dict[str, tuple[int, int]] = {}
    for entry_id, msg in inbound:
        if msg.author_role != "suspect":
            continue
        key = entry_key(entry_id)
        inbound_key[msg.message_id] = key
        latest_inbound[msg.conversation_id] = max(latest_inbound.get(msg.conversation_id, key), key)

    status: dict[str, DraftStatus] = {}
    for entry_id, draft in drafts:
        replied = inbound_key.get(draft.in_reply_to_message_id)
        newer_inbound = (
            replied is not None
            and latest_inbound.get(draft.conversation_id, replied) > replied
        )
        if draft.draft_id in decided:
            status[draft.draft_id] = "decided"
        elif draft.draft_id in cancelled:
            status[draft.draft_id] = "cancelled"
        elif latest_draft[draft.conversation_id] > entry_key(entry_id) or newer_inbound:
            status[draft.draft_id] = "superseded"
        else:
            status[draft.draft_id] = "pending"
    return status


class TranscriptItem(BaseModel):
    kind: Literal["suspect", "ai", "investigator"]  # investigator: officer typed it (take-over)
    message_id: str
    text: str
    at: datetime
    simulated: bool = False
    attached: list[str] = []  # pictures and other things besides the text, in words
    voice: list[str] = []  # the SHA-256 of each recording, to listen to it
    approved_by: str | None = None
    delivery_status: str | None = None  # last msg.delivery receipt for this request
    delivery_reason: str | None = None


def transcript(
    conversation_id: str,
    inbound: list[tuple[str, NormalizedMessage]],
    outbound: list[tuple[str, OutboundRequest]],
    receipts: list[tuple[str, DeliveryReceipt]] = (),
) -> list[TranscriptItem]:
    last_receipt = {rec.request_id: rec for _, rec in receipts}  # stream order: last wins
    items: list[tuple[datetime, tuple[int, int], TranscriptItem]] = []
    for entry_id, msg in inbound:
        if msg.conversation_id == conversation_id and msg.author_role == "suspect":
            items.append((msg.received_at, entry_key(entry_id), TranscriptItem(
                kind="suspect", message_id=msg.message_id, text=msg.text,
                at=msg.received_at, simulated=msg.simulated, attached=for_officer(msg),
                voice=[a.sha256 for a in msg.attachments if a.type == "voice"],
            )))
    for entry_id, req in outbound:
        if req.conversation_id == conversation_id:
            rec = last_receipt.get(req.request_id)
            items.append((req.not_before, entry_key(entry_id), TranscriptItem(
                kind="investigator" if req.origin == "human_manual" else "ai",
                message_id=req.request_id, text=req.text,
                at=req.not_before, approved_by=req.approved_by,
                delivery_status=rec.status if rec else None,
                delivery_reason=rec.reason if rec else None,
            )))
    items.sort(key=lambda triple: (triple[0], triple[1]))
    return [item for _, _, item in items]


class ConversationSummary(BaseModel):
    conversation_id: str
    engagement_id: str | None
    case_ref: str | None
    last_text: str
    last_at: datetime
    pending_draft_id: str | None = None


def conversations(
    inbound: list[tuple[str, NormalizedMessage]],
    statuses: dict[str, DraftStatus],
    drafts: list[tuple[str, DraftPending]],
) -> list[ConversationSummary]:
    latest: dict[str, tuple[tuple[int, int], NormalizedMessage]] = {}
    for entry_id, msg in inbound:
        if msg.author_role != "suspect":
            continue
        key = entry_key(entry_id)
        if msg.conversation_id not in latest or key > latest[msg.conversation_id][0]:
            latest[msg.conversation_id] = (key, msg)
    pending = {d.conversation_id: d.draft_id for _, d in drafts if statuses.get(d.draft_id) == "pending"}
    ordered = sorted(latest.values(), key=lambda pair: pair[0], reverse=True)
    return [
        ConversationSummary(
            conversation_id=msg.conversation_id, engagement_id=msg.engagement_id,
            case_ref=msg.case_ref, last_text=msg.text.strip() or ", ".join(for_officer(msg)), last_at=msg.received_at,
            pending_draft_id=pending.get(msg.conversation_id),
        )
        for _, msg in ordered
    ]

"""Conversations: list, transcript, case notes, officer take-over replies, and
the "send as suspect" simulator."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, StringConstraints

from app.api.deps import Console, OfficerId, get_console
from app.modules.agent.evidence import kept_file
from app.modules.agent.views import ConversationSummary, TranscriptItem, conversations, read_topic, transcript
from app.schemas import (
    AUDIO_TYPES,
    DeliveryReceipt,
    EngagementState,
    NormalizedMessage,
    OutboundRequest,
    Sender,
    check_outbound_text,
    encode,
    free_text_allowed,
    new_id,
    topics,
)

router = APIRouter(prefix="/api", tags=["conversations"])
ConsoleDep = Annotated[Console, Depends(get_console)]


class ReplyIn(BaseModel):
    officer_id: OfficerId
    text: Annotated[str, StringConstraints(min_length=1, max_length=1000)]


class SimulateIn(BaseModel):
    conversation_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:-]{1,64}$")]
    engagement_id: str
    text: Annotated[str, StringConstraints(min_length=1, max_length=2000)]


@router.get("/conversations")
def list_conversations(c: ConsoleDep) -> list[ConversationSummary]:
    drafts, statuses, inbound = c.drafts_and_status()
    return conversations(inbound, statuses, drafts)


@router.get("/conversations/{conversation_id}/transcript")
def get_transcript(conversation_id: str, c: ConsoleDep) -> list[TranscriptItem]:
    inbound = read_topic(c.r, topics.MSG_INBOUND, NormalizedMessage)
    outbound = read_topic(c.r, topics.MSG_OUTBOUND_REQUEST, OutboundRequest)
    receipts = read_topic(c.r, topics.MSG_DELIVERY, DeliveryReceipt)
    return transcript(conversation_id, inbound, outbound, receipts)


@router.get("/conversations/{conversation_id}/voice/{sha256}")
def get_voice(conversation_id: str, sha256: str, c: ConsoleDep) -> Response:
    """A voice note as received, so an officer can check what the software wrote down."""
    for _, m in read_topic(c.r, topics.MSG_INBOUND, NormalizedMessage):
        for a in m.attachments if m.conversation_id == conversation_id else ():
            if a.type == "voice" and a.sha256 == sha256 and a.mime in AUDIO_TYPES and (data := kept_file(c.r, a)):
                return Response(data, media_type=a.mime, headers={"X-Content-Type-Options": "nosniff"})
    raise HTTPException(404, "no such voice note")


@router.get("/conversations/{conversation_id}/context")
def get_context(conversation_id: str, c: ConsoleDep) -> dict[str, Any]:
    cap = c.capabilities.get(conversation_id)
    if cap is None:
        window = "unknown"
    else:
        window = "open" if free_text_allowed(cap, c.clock()) else "closed"
    return {
        "ledger": [e.model_dump(mode="json") for e in c.ledger.entries(conversation_id)],
        "missing": c.ledger.missing(conversation_id),
        "capability": None if cap is None else cap.model_dump(mode="json", by_alias=True),
        "window": window,
    }


@router.post("/conversations/{conversation_id}/reply", status_code=202)
def manual_reply(conversation_id: str, body: ReplyIn, c: ConsoleDep) -> dict[str, str]:
    latest = None
    for _, msg in read_topic(c.r, topics.MSG_INBOUND, NormalizedMessage):
        if (msg.conversation_id == conversation_id and msg.author_role == "suspect"
                and msg.engagement_id and msg.case_ref):
            latest = msg
    if latest is None:
        raise HTTPException(404, "unknown conversation")
    row = c.repo.get(latest.engagement_id)
    if row is None:
        raise HTTPException(404, "unknown engagement")
    if row.state != EngagementState.TAKEN_OVER:
        raise HTTPException(409, f"engagement is {row.state.value}; take over first")
    check = check_outbound_text(body.text)
    if check.verdict == "block":
        raise HTTPException(422, {"reasons": list(check.reasons)})
    request = OutboundRequest(
        request_id=new_id("req"), case_ref=row.case_ref, engagement_id=row.id,
        conversation_id=conversation_id, platform=latest.platform, text=body.text,
        not_before=c.clock(),
        origin="human_manual", decision_trace_id=None, approved_by=body.officer_id,
        policy_verdict="send",
    )
    c.r.xadd(topics.MSG_OUTBOUND_REQUEST, encode(request))
    return {"request_id": request.request_id}


@router.post("/simulate/inbound", status_code=202)
def simulate_inbound(body: SimulateIn, c: ConsoleDep) -> dict[str, str]:
    row = c.repo.get(body.engagement_id)
    if row is None:
        raise HTTPException(404, "unknown engagement")
    now = c.clock()
    msg = NormalizedMessage(
        message_id=new_id("msg"), case_ref=row.case_ref, engagement_id=row.id,
        conversation_id=body.conversation_id, platform="simulator", account_id="acct_sim",
        direction="inbound", author_role="suspect",
        sender=Sender(platform_user_id=body.conversation_id),
        sent_at=now, received_at=now, text=body.text, simulated=True,
    )
    c.r.xadd(topics.MSG_INBOUND, encode(msg))
    return {"message_id": msg.message_id}

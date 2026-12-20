"""Officer console API and static front end.

The console reads the Redis streams directly and writes only four things:
``draft.decision`` (approve / edit / reject), ``case.control`` plus the
engagement state (pause / resume / take over / terminate), officer-typed
replies on ``msg.outbound.request`` while an engagement is taken over, and
simulated suspect messages on ``msg.inbound`` for testing without a platform.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any

import fakeredis
import redis
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints, ValidationError

from thoondil_contracts import (
    CaseControl,
    ControlCommand,
    DeliveryReceipt,
    DraftAction,
    DraftDecision,
    DraftOutcome,
    DraftPending,
    EngagementState,
    InvalidTransition,
    NormalizedMessage,
    OutboundRequest,
    Sender,
    allowed_commands,
    apply_command,
    check_outbound_text,
    encode,
    free_text_allowed,
    new_id,
    sha256_hex,
    topics,
)
from thoondil_conversation.engagements import (
    EngagementRepo,
    EngagementRow,
    InMemoryEngagementRepo,
)
from thoondil_conversation.stores import RedisCapabilityStore, RedisLedgerStore
from thoondil_conversation.web.streams import (
    ConversationSummary,
    TranscriptItem,
    classify_drafts,
    conversations,
    read_topic,
    transcript,
)

STATIC_DIR = Path(__file__).parent / "static"

OfficerId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DecisionIn(BaseModel):
    action: DraftAction
    officer_id: OfficerId
    edited_text: str | None = None
    reason: str | None = Field(default=None, max_length=500)


class ReplyIn(BaseModel):
    officer_id: OfficerId
    text: Annotated[str, StringConstraints(min_length=1, max_length=1000)]


class ControlIn(BaseModel):
    command: ControlCommand
    officer_id: OfficerId
    reason: str | None = Field(default=None, max_length=500)


class SimulateIn(BaseModel):
    conversation_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:-]{1,64}$")]
    engagement_id: str
    text: Annotated[str, StringConstraints(min_length=1, max_length=2000)]


def _engagement_json(row: EngagementRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "case_ref": row.case_ref,
        "state": row.state.value,
        "target": row.target,
        "platform": row.platform,
        "allowed_commands": [c.value for c in allowed_commands(row.state)],
    }


def create_app(
    r: redis.Redis,
    repo: EngagementRepo,
    *,
    meta: dict[str, str],
    clock: Callable[[], datetime] = utcnow,
) -> FastAPI:
    app = FastAPI(title="Thoondil conversation console", docs_url="/api/docs", redoc_url=None)
    ledger = RedisLedgerStore(r)
    capabilities = RedisCapabilityStore(r)

    def drafts_and_status():
        drafts = read_topic(r, topics.DRAFT_PENDING, DraftPending)
        decisions = [d for _, d in read_topic(r, topics.DRAFT_DECISION, DraftDecision)]
        inbound = read_topic(r, topics.MSG_INBOUND, NormalizedMessage)
        return drafts, classify_drafts(drafts, decisions, inbound), inbound

    @app.get("/api/meta")
    def get_meta() -> dict[str, str]:
        return meta

    @app.get("/api/engagements")
    def list_engagements() -> list[dict[str, Any]]:
        return [_engagement_json(row) for row in repo.list_all()]

    @app.post("/api/engagements/{engagement_id}/control")
    def control_engagement(engagement_id: str, body: ControlIn) -> dict[str, Any]:
        row = repo.get(engagement_id)
        if row is None:
            raise HTTPException(404, "unknown engagement")
        try:
            new_state = apply_command(row.state, body.command)
            row = repo.set_state(engagement_id, new_state)
        except InvalidTransition as exc:
            raise HTTPException(409, str(exc)) from exc
        r.xadd(topics.CASE_CONTROL, encode(CaseControl(
            command_id=new_id("cmd"), case_ref=row.case_ref, engagement_id=row.id,
            command=body.command, issued_by=body.officer_id, issued_at=clock(),
            reason=body.reason,
        )))
        return _engagement_json(row)

    @app.get("/api/conversations")
    def list_conversations() -> list[ConversationSummary]:
        drafts, statuses, inbound = drafts_and_status()
        return conversations(inbound, statuses, drafts)

    @app.get("/api/conversations/{conversation_id}/transcript")
    def get_transcript(conversation_id: str) -> list[TranscriptItem]:
        inbound = read_topic(r, topics.MSG_INBOUND, NormalizedMessage)
        outbound = read_topic(r, topics.MSG_OUTBOUND_REQUEST, OutboundRequest)
        receipts = read_topic(r, topics.MSG_DELIVERY, DeliveryReceipt)
        return transcript(conversation_id, inbound, outbound, receipts)

    @app.get("/api/conversations/{conversation_id}/context")
    def get_context(conversation_id: str) -> dict[str, Any]:
        cap = capabilities.get(conversation_id)
        if cap is None:
            window = "unknown"
        else:
            window = "open" if free_text_allowed(cap, clock()) else "closed"
        return {
            "ledger": [e.model_dump(mode="json") for e in ledger.entries(conversation_id)],
            "missing": ledger.missing(conversation_id),
            "capability": None if cap is None else cap.model_dump(mode="json", by_alias=True),
            "window": window,
        }

    @app.get("/api/drafts/pending")
    def list_pending_drafts() -> list[dict[str, Any]]:
        drafts, statuses, _ = drafts_and_status()
        return [
            d.model_dump(mode="json", by_alias=True)
            for _, d in drafts
            if statuses[d.draft_id] == "pending"
        ]

    @app.get("/api/drafts/{draft_id}")
    def get_draft_status(draft_id: str) -> dict[str, Any]:
        drafts, statuses, _ = drafts_and_status()
        if draft_id not in statuses:
            raise HTTPException(404, "unknown draft")
        last = None
        for _, o in read_topic(r, topics.DRAFT_OUTCOME, DraftOutcome):
            if o.draft_id == draft_id:
                last = o
        return {
            "draft_id": draft_id,
            "status": statuses[draft_id],
            "outcome": None if last is None else last.model_dump(mode="json", by_alias=True),
        }

    @app.post("/api/drafts/{draft_id}/decision", status_code=202)
    def decide_draft(draft_id: str, body: DecisionIn) -> dict[str, str]:
        drafts, statuses, _ = drafts_and_status()
        draft = next((d for _, d in drafts if d.draft_id == draft_id), None)
        if draft is None:
            raise HTTPException(404, "unknown draft")
        if statuses[draft_id] != "pending":
            raise HTTPException(409, statuses[draft_id])
        if body.action == "edit" and (body.edited_text or "").strip():
            check = check_outbound_text(body.edited_text)
            if check.verdict == "block":
                raise HTTPException(422, {"reasons": list(check.reasons)})
        try:
            decision = DraftDecision(
                draft_id=draft_id, conversation_id=draft.conversation_id,
                action=body.action, officer_id=body.officer_id,
                edited_text=body.edited_text if body.action == "edit" else None,
                reason=body.reason, decided_at=clock(),
            )
        except ValidationError as exc:
            raise HTTPException(422, [e["msg"] for e in exc.errors()]) from exc
        r.xadd(topics.DRAFT_DECISION, encode(decision))
        return {"draft_id": draft_id, "action": body.action}

    @app.post("/api/conversations/{conversation_id}/reply", status_code=202)
    def manual_reply(conversation_id: str, body: ReplyIn) -> dict[str, str]:
        latest = None
        for _, msg in read_topic(r, topics.MSG_INBOUND, NormalizedMessage):
            if (msg.conversation_id == conversation_id and msg.author_role == "suspect"
                    and msg.engagement_id and msg.case_ref):
                latest = msg
        if latest is None:
            raise HTTPException(404, "unknown conversation")
        row = repo.get(latest.engagement_id)
        if row is None:
            raise HTTPException(404, "unknown engagement")
        if row.state != EngagementState.TAKEN_OVER:
            raise HTTPException(409, f"engagement is {row.state.value}; take over first")
        check = check_outbound_text(body.text)
        if check.verdict == "block":
            raise HTTPException(422, {"reasons": list(check.reasons)})
        request = OutboundRequest(
            request_id=new_id("req"), case_ref=row.case_ref, engagement_id=row.id,
            conversation_id=conversation_id, text=body.text, not_before=clock(),
            origin="human_manual", decision_trace_id=None, approved_by=body.officer_id,
            policy_verdict="send",
        )
        r.xadd(topics.MSG_OUTBOUND_REQUEST, encode(request))
        return {"request_id": request.request_id}

    @app.post("/api/simulate/inbound", status_code=202)
    def simulate_inbound(body: SimulateIn) -> dict[str, str]:
        row = repo.get(body.engagement_id)
        if row is None:
            raise HTTPException(404, "unknown engagement")
        now = clock()
        msg = NormalizedMessage(
            message_id=new_id("msg"), case_ref=row.case_ref, engagement_id=row.id,
            conversation_id=body.conversation_id, platform="simulator", account_id="acct_sim",
            direction="inbound", author_role="suspect",
            sender=Sender(platform_user_id=body.conversation_id),
            sent_at=now, received_at=now, text=body.text, simulated=True,
        )
        r.xadd(topics.MSG_INBOUND, encode(msg))
        return {"message_id": msg.message_id}

    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app


DEMO_ENGAGEMENT = EngagementRow(
    "eng_demo", "TNCCPS/2026/DEMO", EngagementState.ACTIVE,
    target="demo suspect", platform="simulator",
)


def create_dev_app(seed_demo: bool = True) -> FastAPI:
    """Console over an in-memory Redis and engagement list: no Docker needed."""
    r = fakeredis.FakeRedis(server=fakeredis.FakeServer(), decode_responses=True)
    repo = InMemoryEngagementRepo([DEMO_ENGAGEMENT])
    app = create_app(r, repo, meta={"mode": "dev", "drafter": "stub"})
    app.state.redis = r
    app.state.repo = repo
    if seed_demo:
        _seed_demo(r)
    return app


def seed_demo_inbound(r: redis.Redis) -> NormalizedMessage:
    """Publish one simulated suspect message for the demo engagement."""
    now = utcnow()
    msg = NormalizedMessage(
        message_id=new_id("msg"), case_ref=DEMO_ENGAGEMENT.case_ref,
        engagement_id=DEMO_ENGAGEMENT.id, conversation_id="conv_demo_1",
        platform="simulator", account_id="acct_sim", direction="inbound",
        author_role="suspect", sender=Sender(platform_user_id="conv_demo_1"),
        sent_at=now, received_at=now,
        text="Hi sis, part time job iruku. Daily 500 rs earn pannalam, interested ah?",
        simulated=True,
    )
    r.xadd(topics.MSG_INBOUND, encode(msg))
    return msg


def _seed_demo(r: redis.Redis) -> None:
    msg = seed_demo_inbound(r)
    text = "Hello, who is this? How did you get my number?"
    check = check_outbound_text(text)
    r.xadd(topics.DRAFT_PENDING, encode(DraftPending(
        draft_id=new_id("drf"), case_ref=msg.case_ref, engagement_id=DEMO_ENGAGEMENT.id,
        conversation_id=msg.conversation_id, in_reply_to_message_id=msg.message_id,
        text=text, text_sha256=sha256_hex(text), policy_verdict=check.verdict,
        policy_reasons=list(check.reasons), model="stub", created_at=msg.received_at,
    )))

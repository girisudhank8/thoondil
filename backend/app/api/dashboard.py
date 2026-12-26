"""Investigator dashboard (Module 4): one read that returns everything the charts
draw, and the officer's verdict on a match. The browser does the filtering and
counting, so every chart on the page works from the same records.

Officers sign in with their ID and the team's access code (DASHBOARD_ACCESS_CODE).
shortcut: one shared code, so an ID is claimed and not proven; give each officer
their own credentials when roles are added. Only the routes in this file ask for
the sign-in: the Module 2 console and its API stay open to this computer."""

from __future__ import annotations

import secrets
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.api.deps import Console, OfficerId, get_console
from app.api.engagements import list_engagements
from app.modules.agent.views import read_topic, transcript
from app.schemas import (
    CorrelationHit,
    DeliveryReceipt,
    DraftDecision,
    IndicatorsExtracted,
    MatchDecision,
    OutboundRequest,
    encode,
    slot_for,
    topics,
)

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])
ConsoleDep = Annotated[Console, Depends(get_console)]

COOKIE = "thoondil_session"
SESSION_S = 8 * 3600
MAX_WRONG = 5  # wrong codes a minute, across everyone
SessionCookie = Annotated[str | None, Cookie(alias=COOKIE)]


class DashboardSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_prefix="DASHBOARD_")

    access_code: SecretStr = SecretStr("")


class SignIn(BaseModel):
    officer_id: OfficerId
    access_code: str = Field(max_length=200)


def signed_in_officer(c: ConsoleDep, token: SessionCookie = None) -> str:
    officer = c.r.get(f"dashboard:session:{token}") if token else None
    if officer is None:
        raise HTTPException(401, "sign in first")
    return officer.decode() if isinstance(officer, bytes) else officer


Officer = Annotated[str, Depends(signed_in_officer)]


class MatchDecisionIn(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str | None = Field(default=None, max_length=500)


@router.post("/session")
def sign_in(body: SignIn, c: ConsoleDep, response: Response) -> dict[str, str]:
    code = DashboardSettings().access_code.get_secret_value()
    if not code:
        raise HTTPException(503, "no access code is set on the server")
    if int(c.r.get("dashboard:wrong_codes") or 0) >= MAX_WRONG:
        raise HTTPException(429, "too many wrong codes; wait a minute")
    if not secrets.compare_digest(body.access_code.encode(), code.encode()):
        c.r.set("dashboard:wrong_codes", 0, ex=60, nx=True)
        c.r.incr("dashboard:wrong_codes")
        raise HTTPException(401, "that access code is not right")
    token = secrets.token_urlsafe(32)
    c.r.set(f"dashboard:session:{token}", body.officer_id, ex=SESSION_S)
    response.set_cookie(COOKIE, token, max_age=SESSION_S, httponly=True, samesite="strict")
    return {"officer_id": body.officer_id}


@router.get("/session")
def current_session(officer: Officer) -> dict[str, str]:
    return {"officer_id": officer}


@router.delete("/session", status_code=204)
def sign_out(c: ConsoleDep, response: Response, token: SessionCookie = None) -> None:
    if token:
        c.r.delete(f"dashboard:session:{token}")
    response.delete_cookie(COOKIE)


@router.get("")
def get_dashboard(c: ConsoleDep, officer: Officer) -> dict[str, Any]:
    drafts, statuses, inbound = c.drafts_and_status()
    # a connector may publish the same message twice; keep one of each id
    inbound = list({m.message_id: (key, m) for key, m in inbound
                    if m.author_role == "suspect"}.values())
    outbound = read_topic(c.r, topics.MSG_OUTBOUND_REQUEST, OutboundRequest)
    receipts = read_topic(c.r, topics.MSG_DELIVERY, DeliveryReceipt)
    actions = {d.draft_id: d.action for _, d in
               read_topic(c.r, topics.DRAFT_DECISION, DraftDecision)}
    verdicts = {d.hit_id: d for _, d in read_topic(c.r, topics.MATCH_DECISION, MatchDecision)}
    hits = {h.hit_id: h for _, h in read_topic(c.r, topics.CORRELATION_HIT, CorrelationHit)}

    first = {}
    for _, m in inbound:
        first.setdefault(m.conversation_id, m)
    received = {m.message_id: m.received_at for _, m in inbound}

    indicators = {}
    for _, event in read_topic(c.r, topics.INDICATORS_EXTRACTED, IndicatorsExtracted):
        for ind in event.indicators:
            if ind.source_message_id in received:
                indicators[ind.indicator_id] = {
                    **ind.model_dump(mode="json", by_alias=True, include={
                        "indicator_id", "conversation_id", "source_message_id", "type", "value",
                        "value_norm", "cls", "span", "confidence", "detector"}),
                    "slot": slot_for(ind.type), "at": received[ind.source_message_id],
                }

    return {
        "generated_at": c.clock(),
        "meta": c.meta,
        "engagements": list_engagements(c),
        "conversations": [{
            "conversation_id": cid, "engagement_id": m.engagement_id, "case_ref": m.case_ref,
            "platform": m.platform, "simulated": m.simulated,
            "account": m.sender.display_name or m.sender.handle or m.sender.platform_user_id,
        } for cid, m in first.items()],
        "messages": [{"conversation_id": cid, **item.model_dump(mode="json")}
                     for cid in first for item in transcript(cid, inbound, outbound, receipts)],
        "indicators": list(indicators.values()),
        "drafts": [{"draft_id": d.draft_id, "conversation_id": d.conversation_id,
                    "at": d.created_at, "status": statuses[d.draft_id],
                    "action": actions.get(d.draft_id)} for _, d in drafts],
        "matches": [{
            **hit.model_dump(mode="json", by_alias=True),
            "decision": verdicts[hid].decision if hid in verdicts else hit.decision,
            "decided_by": verdicts[hid].officer_id if hid in verdicts else None,
            "note": verdicts[hid].note if hid in verdicts else None,
        } for hid, hit in hits.items()],
    }


@router.post("/matches/{hit_id}/decision", status_code=202)
def decide_match(hit_id: str, body: MatchDecisionIn, c: ConsoleDep, officer: Officer) -> dict[str, str]:
    if all(h.hit_id != hit_id for _, h in read_topic(c.r, topics.CORRELATION_HIT, CorrelationHit)):
        raise HTTPException(404, "unknown match")
    c.r.xadd(topics.MATCH_DECISION, encode(MatchDecision(
        hit_id=hit_id, decision=body.decision, officer_id=officer, note=body.note,
        decided_at=c.clock(),
    )))
    return {"hit_id": hit_id, "decision": body.decision}

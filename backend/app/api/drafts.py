"""Draft review: pending drafts, a draft's status and outcome, officer decisions."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError

from app.api.deps import Console, OfficerId, get_console
from app.modules.agent.views import read_topic
from app.schemas import DraftAction, DraftDecision, DraftOutcome, check_outbound_text, encode, topics

router = APIRouter(prefix="/api/drafts", tags=["drafts"])
ConsoleDep = Annotated[Console, Depends(get_console)]


class DecisionIn(BaseModel):
    action: DraftAction
    officer_id: OfficerId
    edited_text: str | None = None
    reason: str | None = Field(default=None, max_length=500)


# Declared before /{draft_id}, so "pending" is never read as a draft id.
@router.get("/pending")
def list_pending_drafts(c: ConsoleDep) -> list[dict[str, Any]]:
    drafts, statuses, _ = c.drafts_and_status()
    return [
        d.model_dump(mode="json", by_alias=True)
        for _, d in drafts
        if statuses[d.draft_id] == "pending"
    ]


@router.get("/{draft_id}")
def get_draft_status(draft_id: str, c: ConsoleDep) -> dict[str, Any]:
    _, statuses, _ = c.drafts_and_status()
    if draft_id not in statuses:
        raise HTTPException(404, "unknown draft")
    last = None
    for _, o in read_topic(c.r, topics.DRAFT_OUTCOME, DraftOutcome):
        if o.draft_id == draft_id:
            last = o
    return {
        "draft_id": draft_id,
        "status": statuses[draft_id],
        "outcome": None if last is None else last.model_dump(mode="json", by_alias=True),
    }


@router.post("/{draft_id}/decision", status_code=202)
def decide_draft(draft_id: str, body: DecisionIn, c: ConsoleDep) -> dict[str, str]:
    drafts, statuses, _ = c.drafts_and_status()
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
            reason=body.reason, decided_at=c.clock(),
        )
    except ValidationError as exc:
        raise HTTPException(422, [e["msg"] for e in exc.errors()]) from exc
    c.r.xadd(topics.DRAFT_DECISION, encode(decision))
    return {"draft_id": draft_id, "action": body.action}

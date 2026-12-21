"""Engagements: list them; pause / resume / take over / terminate; pick the persona."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import Console, OfficerId, get_console
from app.models.engagement import EngagementRow
from app.modules.agent.personas import PERSONAS
from app.schemas import (
    CaseControl,
    ControlCommand,
    InvalidTransition,
    allowed_commands,
    apply_command,
    encode,
    new_id,
    topics,
)

router = APIRouter(prefix="/api/engagements", tags=["engagements"])
ConsoleDep = Annotated[Console, Depends(get_console)]


class ControlIn(BaseModel):
    command: ControlCommand
    officer_id: OfficerId
    reason: str | None = Field(default=None, max_length=500)


class PersonaIn(BaseModel):
    persona: str
    officer_id: OfficerId


def engagement_json(row: EngagementRow, persona: str) -> dict[str, Any]:
    return {
        "id": row.id,
        "case_ref": row.case_ref,
        "state": row.state.value,
        "target": row.target,
        "platform": row.platform,
        "persona": persona,
        "allowed_commands": [c.value for c in allowed_commands(row.state)],
    }


@router.get("")
def list_engagements(c: ConsoleDep) -> list[dict[str, Any]]:
    return [engagement_json(row, c.personas.get(row.id)) for row in c.repo.list_all()]


@router.post("/{engagement_id}/control")
def control_engagement(engagement_id: str, body: ControlIn, c: ConsoleDep) -> dict[str, Any]:
    row = c.repo.get(engagement_id)
    if row is None:
        raise HTTPException(404, "unknown engagement")
    try:
        new_state = apply_command(row.state, body.command)
        row = c.repo.set_state(engagement_id, new_state)
    except InvalidTransition as exc:
        raise HTTPException(409, str(exc)) from exc
    c.r.xadd(topics.CASE_CONTROL, encode(CaseControl(
        command_id=new_id("cmd"), case_ref=row.case_ref, engagement_id=row.id,
        command=body.command, issued_by=body.officer_id, issued_at=c.clock(),
        reason=body.reason,
    )))
    return engagement_json(row, c.personas.get(row.id))


@router.put("/{engagement_id}/persona")
def set_persona(engagement_id: str, body: PersonaIn, c: ConsoleDep) -> dict[str, Any]:
    """New conversations use it; a conversation already under way keeps its persona."""
    row = c.repo.get(engagement_id)
    if row is None:
        raise HTTPException(404, "unknown engagement")
    if body.persona not in PERSONAS:
        raise HTTPException(422, f"unknown persona {body.persona!r}")
    c.personas.set(engagement_id, body.persona)
    return engagement_json(row, body.persona)

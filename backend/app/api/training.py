"""``/api/dashboard/training``: an officer practises on the simulated scammer. The browser sends
all of its replies each time and nothing is stored, so no one can look up an officer's score."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints, field_validator

from app.api.dashboard import Officer
from app.modules.agent.personas import DEFAULT_PERSONA, PERSONAS
from app.modules.agent.simulator import load_scripts
from app.modules.agent.training import MAX_REPLIES, TrainingChat, play

router = APIRouter(prefix="/api/dashboard/training", tags=["dashboard"])


class TrainingIn(BaseModel):
    script: str
    seed: int = Field(default=0, ge=0, le=9999)
    persona: str = DEFAULT_PERSONA
    replies: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]] = Field(max_length=MAX_REPLIES)
    finish: bool = False  # the officer ends the chat

    @field_validator("persona")
    @classmethod
    def _known(cls, value: str) -> str:
        if value not in PERSONAS:
            raise ValueError("unknown persona")
        return value


@router.get("")
def choices(officer: Officer) -> dict[str, Any]:
    return {"scripts": [{"id": s.id, "label": s.label, "language": s.language} for s in load_scripts().values()],
            "personas": [{"id": p.id, "label": p.label, "facts": p.facts} for p in PERSONAS.values()],
            "max_replies": MAX_REPLIES}


@router.post("")
def train(body: TrainingIn, officer: Officer) -> TrainingChat:
    script = load_scripts().get(body.script)
    if script is None:
        raise HTTPException(404, "unknown script")
    try:
        return play(script, body.replies, seed=body.seed, persona=body.persona, finish=body.finish)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc

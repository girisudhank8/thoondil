"""``/api/practice``: one practice chat between the agent and a simulated scammer, with its
score. It uses placeholder replies and its own in-memory space, so it is free and instant."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.modules.agent.drafter import StubDrafter
from app.modules.agent.personas import DEFAULT_PERSONA, PERSONAS
from app.modules.agent.simulator import load_scripts, run_chat

router = APIRouter(prefix="/api/practice", tags=["practice"])


class PracticeIn(BaseModel):
    script: str
    seed: int = Field(default=0, ge=0, le=9999)
    persona: str = DEFAULT_PERSONA

    @field_validator("persona")
    @classmethod
    def _known(cls, value: str) -> str:
        if value not in PERSONAS:
            raise ValueError("unknown persona")
        return value


@router.get("/scripts")
def list_scripts() -> list[dict[str, str]]:
    return [{"id": s.id, "label": s.label, "language": s.language} for s in load_scripts().values()]


@router.post("")
def practice(body: PracticeIn) -> dict[str, Any]:
    script = load_scripts().get(body.script)
    if script is None:
        raise HTTPException(404, "unknown script")
    return run_chat(script, StubDrafter(), seed=body.seed, persona=body.persona).model_dump(mode="json")

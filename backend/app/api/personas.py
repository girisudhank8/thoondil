"""``/api/personas``: the victim personas an officer can pick for an engagement."""

from __future__ import annotations

from fastapi import APIRouter

from app.modules.agent.personas import PERSONAS

router = APIRouter(prefix="/api", tags=["personas"])


@router.get("/personas")
def list_personas() -> list[dict[str, str]]:
    return [{"id": p.id, "label": p.label, "sketch": p.sketch} for p in PERSONAS.values()]

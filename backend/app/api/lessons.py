"""``/api/lessons``: what officers taught the agent. Test a lesson on simulated scammers,
then switch it on or off."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.deps import Console, OfficerId, get_console
from app.modules.agent.experiments import try_lesson

router = APIRouter(prefix="/api/lessons", tags=["lessons"])
ConsoleDep = Annotated[Console, Depends(get_console)]


class StatusIn(BaseModel):
    status: Literal["active", "off"]
    officer_id: OfficerId


@router.get("")
def list_lessons(c: ConsoleDep) -> list[dict[str, Any]]:
    return [x.model_dump(mode="json") for x in c.lessons.all()]


@router.post("/{lesson_id}/test")
def test_lesson(lesson_id: str, c: ConsoleDep) -> dict[str, Any]:
    lesson = c.lessons.get(lesson_id)
    if lesson is None:
        raise HTTPException(404, "unknown lesson")
    return c.lessons.save_test(lesson_id, try_lesson(lesson, c.clock())).model_dump(mode="json")


@router.post("/{lesson_id}/status")
def set_lesson_status(lesson_id: str, body: StatusIn, c: ConsoleDep) -> dict[str, Any]:
    try:
        return c.lessons.set_status(lesson_id, body.status, body.officer_id, c.clock()).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(404, "unknown lesson") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc

"""``/api/dashboard/warnings``: suggested warnings for the public, and the ones an officer
approved. Uses the dashboard's sign-in."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api.dashboard import ConsoleDep, Officer
from app.modules.agent.public_warnings import (
    FOOTER, PublicWarning, Scope, WarningText, approve, approved_warnings, suggestions,
)

router = APIRouter(prefix="/api/dashboard/warnings", tags=["warnings"])


class ApproveIn(Scope):
    en: WarningText
    ta: WarningText


@router.get("")
def list_warnings(c: ConsoleDep, officer: Officer) -> dict[str, Any]:
    return {"suggestions": suggestions(c.r), "approved": approved_warnings(c.r), "footer": FOOTER}


@router.post("", status_code=201)
def approve_warning(body: ApproveIn, c: ConsoleDep, officer: Officer) -> PublicWarning:
    try:
        return approve(c.r, Scope(**body.model_dump(include=set(Scope.model_fields))), en=body.en, ta=body.ta,
                       officer_id=officer, at=c.clock())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None

"""``/api/check``: is this message a scam? Public, so it takes only the text: no sign-in, no
Redis, nothing stored."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, StringConstraints

from app.modules.agent.public_check import CheckResult, check_message

router = APIRouter(prefix="/api/check", tags=["public"])


class CheckIn(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000)]


@router.post("")
def check(body: CheckIn) -> CheckResult:
    return check_message(body.text)

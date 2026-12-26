"""``/api/dashboard/roles``: which accounts seem to recruit, collect money or threaten."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.dashboard import ConsoleDep, Officer
from app.modules.agent.gang_roles import Gang, gangs

router = APIRouter(prefix="/api/dashboard/roles", tags=["dashboard"])


@router.get("")
def list_gangs(c: ConsoleDep, officer: Officer) -> list[Gang]:
    return gangs(c.r)

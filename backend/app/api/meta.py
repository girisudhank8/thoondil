"""``/api/meta``: which mode the console runs in (dev or live, stub or model)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import Console, get_console

router = APIRouter(prefix="/api", tags=["meta"])


@router.get("/meta")
def get_meta(c: Annotated[Console, Depends(get_console)]) -> dict[str, str]:
    return c.meta

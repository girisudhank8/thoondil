"""``/api/dashboard/evidence``: make an evidence pack of one conversation, list the packs
made, and check whether a pack was changed. Uses the dashboard's sign-in."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.api.dashboard import ConsoleDep, Officer
from app.modules.agent.evidence import MAX_UNPACKED, PackCheck, PackInfo, check_pack, issued_packs, make_pack

router = APIRouter(prefix="/api/dashboard/evidence", tags=["evidence"])
MAX_UPLOAD = MAX_UNPACKED


async def _upload(request: Request, officer: Officer) -> bytes:  # signed in before anything is read
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, f"that file is larger than {MAX_UPLOAD // 1_000_000} MB")
    return bytes(data)


@router.get("")
def list_packs(c: ConsoleDep, officer: Officer) -> list[PackInfo]:
    return issued_packs(c.r)


@router.post("/conversations/{conversation_id}")
def create_pack(conversation_id: str, c: ConsoleDep, officer: Officer) -> Response:
    try:
        pack = make_pack(c.r, conversation_id, officer_id=officer, at=c.clock())
    except KeyError:
        raise HTTPException(404, "unknown conversation") from None
    except ValueError as exc:
        raise HTTPException(413, str(exc)) from None
    return Response(pack.data, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="evidence-{pack.info.pack_id}.zip"'})


@router.post("/check")
def check(data: Annotated[bytes, Depends(_upload)], c: ConsoleDep) -> PackCheck:
    try:
        return check_pack(c.r, data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None

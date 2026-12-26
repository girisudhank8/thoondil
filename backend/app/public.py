"""The public check as a site of its own: ``python -m app check``.

The officer console has no login and must stay on this computer. This app has the check page
and its one route, no database and no Redis, so it can be opened to other people.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import check

DIST = Path(__file__).parents[2] / "frontend" / "dist"


def create_public_app(dist: Path = DIST) -> FastAPI:
    page = dist / "check.html"
    if not page.is_file():
        raise FileNotFoundError(f"{page} is missing. Run `npm run build` in frontend/ first.")
    app = FastAPI(title="Is this a scam?", docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(check.router)
    app.add_api_route("/", lambda: FileResponse(page), methods=["GET"])
    app.mount("/assets", StaticFiles(directory=dist / "assets"))
    return app

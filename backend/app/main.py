"""FastAPI app: mounts the API routers and the Module 2 officer console.

The console reads the Redis streams directly and writes only four things:
``draft.decision`` (approve / edit / reject), ``case.control`` plus the
engagement state (pause / resume / take over / terminate), officer-typed
replies on ``msg.outbound.request`` while an engagement is taken over, and
simulated suspect messages on ``msg.inbound`` for testing without a platform.

Build it with ``create_app``; ``python -m app dev`` and ``python -m app console``
do that for you (see app/modules/agent/cli.py).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import redis
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import (
    check, conversations, dashboard, drafts, engagements, evidence, lessons, personas, practice, roles, suspects, training, warnings,
)
from app.api import meta as meta_api
from app.api.deps import Console, utcnow
from app.models.engagement import EngagementRepo
from app.modules.agent.stores import RedisCapabilityStore, RedisLedgerStore, RedisLessonStore, RedisPersonaStore

CONSOLE_DIR = Path(__file__).parent / "modules" / "agent" / "console"


def create_app(
    r: redis.Redis,
    repo: EngagementRepo,
    *,
    meta: dict[str, str],
    clock: Callable[[], datetime] = utcnow,
) -> FastAPI:
    app = FastAPI(title="Thoondil", docs_url="/api/docs", redoc_url=None)
    app.state.console = Console(
        r=r, repo=repo, meta=meta, clock=clock,
        ledger=RedisLedgerStore(r), capabilities=RedisCapabilityStore(r),
        personas=RedisPersonaStore(r), lessons=RedisLessonStore(r),
    )
    for module in (meta_api, engagements, personas, conversations, drafts, lessons, practice, suspects, dashboard,
                   evidence, warnings, training, roles, check):
        app.include_router(module.router)
    app.mount("/", StaticFiles(directory=CONSOLE_DIR, html=True), name="console")
    return app


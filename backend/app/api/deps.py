"""What every console route needs, shared through ``app.state.console``."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Annotated

import redis
from fastapi import Request
from pydantic import StringConstraints

from app.models.engagement import EngagementRepo
from app.modules.agent.stores import RedisCapabilityStore, RedisLedgerStore, RedisLessonStore, RedisPersonaStore
from app.modules.agent.views import DraftStatus, classify_drafts, read_topic
from app.schemas import DraftDecision, DraftOutcome, DraftPending, NormalizedMessage, topics

OfficerId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Console:
    r: redis.Redis
    repo: EngagementRepo
    meta: dict[str, str]
    clock: Callable[[], datetime]
    ledger: RedisLedgerStore
    capabilities: RedisCapabilityStore
    personas: RedisPersonaStore
    lessons: RedisLessonStore

    def drafts_and_status(
        self,
    ) -> tuple[list[tuple[str, DraftPending]], dict[str, DraftStatus], list[tuple[str, NormalizedMessage]]]:
        drafts = read_topic(self.r, topics.DRAFT_PENDING, DraftPending)
        decisions = [d for _, d in read_topic(self.r, topics.DRAFT_DECISION, DraftDecision)]
        inbound = read_topic(self.r, topics.MSG_INBOUND, NormalizedMessage)
        cancelled = {o.draft_id for _, o in read_topic(self.r, topics.DRAFT_OUTCOME, DraftOutcome)
                     if o.outcome == "cancelled"}
        return drafts, classify_drafts(drafts, decisions, inbound, cancelled), inbound


def get_console(request: Request) -> Console:
    return request.app.state.console

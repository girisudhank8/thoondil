"""Dev mode: the console over an in-memory Redis and engagement list, with one
demo engagement. No Docker, no LLM. ``python -m app dev`` wires the agent to it."""

from __future__ import annotations

import fakeredis
import redis
from fastapi import FastAPI

from app.api.deps import utcnow
from app.main import create_app
from app.models.engagement import EngagementRow, InMemoryEngagementRepo
from app.schemas import (
    DraftPending,
    EngagementState,
    NormalizedMessage,
    Sender,
    check_outbound_text,
    encode,
    new_id,
    sha256_hex,
    topics,
)

DEMO_ENGAGEMENT = EngagementRow(
    "eng_demo", "TNCCPS/2026/DEMO", EngagementState.ACTIVE,
    target="demo suspect", platform="simulator",
)


def create_dev_app(seed_demo: bool = True) -> FastAPI:
    """Console over an in-memory Redis and engagement list: no Docker needed."""
    r = fakeredis.FakeRedis(server=fakeredis.FakeServer(), decode_responses=True)
    repo = InMemoryEngagementRepo([DEMO_ENGAGEMENT])
    app = create_app(r, repo, meta={"mode": "dev", "drafter": "stub"})
    app.state.redis = r
    app.state.repo = repo
    if seed_demo:
        _seed_demo(r)
    return app


def seed_demo_inbound(r: redis.Redis) -> NormalizedMessage:
    """Publish one simulated suspect message for the demo engagement."""
    now = utcnow()
    msg = NormalizedMessage(
        message_id=new_id("msg"), case_ref=DEMO_ENGAGEMENT.case_ref,
        engagement_id=DEMO_ENGAGEMENT.id, conversation_id="conv_demo_1",
        platform="simulator", account_id="acct_sim", direction="inbound",
        author_role="suspect", sender=Sender(platform_user_id="conv_demo_1"),
        sent_at=now, received_at=now,
        text="Hi sis, part time job iruku. Daily 500 rs earn pannalam, interested ah?",
        simulated=True,
    )
    r.xadd(topics.MSG_INBOUND, encode(msg))
    return msg


def _seed_demo(r: redis.Redis) -> None:
    msg = seed_demo_inbound(r)
    text = "Hello, who is this? How did you get my number?"
    check = check_outbound_text(text)
    r.xadd(topics.DRAFT_PENDING, encode(DraftPending(
        draft_id=new_id("drf"), case_ref=msg.case_ref, engagement_id=DEMO_ENGAGEMENT.id,
        conversation_id=msg.conversation_id, in_reply_to_message_id=msg.message_id,
        text=text, text_sha256=sha256_hex(text), policy_verdict=check.verdict,
        policy_reasons=list(check.reasons), model="stub", created_at=msg.received_at,
    )))

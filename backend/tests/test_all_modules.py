"""TEAMWORK.md's path through all four modules, on an in-memory Redis with the stub drafter.
Telegram is a fake Bot API, and the shop's message is published as Module 4 would."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.deps import utcnow
from app.config import Settings
from app.models.engagement import EngagementRow
from app.modules.agent.cli import build_dev
from app.modules.agent.runner import DEADLETTER, Runner
from app.modules.connectors.outbox import Outbox
from app.modules.connectors.telegram import PLATFORM, BotApi, TelegramConnector
from app.modules.profiling.correlate import Index
from app.modules.profiling.service import ProfilingService
from app.schemas import CorrelationHit, EngagementState, IndicatorsExtracted, decode, topics
from factories import make_msg, xadd

CASE = "TNCCPS/2026/0001"
SUSPECT = {"id": 555, "is_bot": False, "first_name": "HR", "last_name": "Priya"}


def telegram_update(n, text):
    return {"update_id": n, "message": {"message_id": n, "date": 1766570400, "text": text,
                                        "chat": {"id": 555, "type": "private"}, "from": SUSPECT}}


def test_telegram_reply_then_a_match_with_the_shop_that_an_officer_approves(monkeypatch):
    monkeypatch.setenv("DASHBOARD_ACCESS_CODE", "code")
    app, agent, _ = build_dev(seed=False)
    r, client = app.state.redis, TestClient(app)
    row = EngagementRow("eng_1", CASE, EngagementState.ACTIVE, platform=PLATFORM)
    app.state.repo.upsert(row)
    app.state.repo.upsert(EngagementRow("eng_web", CASE, EngagementState.ACTIVE, platform="website"))

    updates, sent = [telegram_update(1, "Hi sis, part time job iruku")], []

    def bot_api(request):

        body, method = json.loads(request.content or b"{}"), request.url.path.rsplit("/", 1)[-1]
        if method == "sendMessage":
            sent.append(body)
        result = {"getMe": {"id": 99}, "sendMessage": {"message_id": 50},
                  "getUpdates": [u for u in updates if u["update_id"] >= body.get("offset", 0)]}[method]
        return httpx.Response(200, json={"ok": True, "result": result})

    api = BotApi("TOKEN", httpx.Client(transport=httpx.MockTransport(bot_api)))
    telegram = TelegramConnector(r, api, row, clock=utcnow)
    outbox = Outbox(r, app.state.repo, PLATFORM, send=telegram.send, knows=telegram.knows, clock=utcnow)
    settings = Settings(_env_file=None, block_ms=None)

    def runner(handle, stream, group):
        made = Runner(r, handle, (stream,), settings.model_copy(update={"consumer_group": group}))
        made.ensure_groups()
        return made

    runners = [agent, runner(ProfilingService(r, Index()).handle, topics.MSG_INBOUND, "profiling"),
               runner(outbox.handle, topics.MSG_OUTBOUND_REQUEST, "connector-telegram")]

    def settle():
        while sum(x.run_once() for x in runners):
            pass

    telegram.poll()
    settle()
    [draft] = client.get("/api/drafts/pending").json()
    assert sent == []  # nothing goes out before the officer approves
    assert client.post(f"/api/drafts/{draft['draft_id']}/decision",
                       json={"action": "approve", "officer_id": "OFC-1"}).status_code == 202
    settle()
    assert [m["chat_id"] for m in sent] == [555]

    updates.append(telegram_update(2, "Pay 500 to QuickDeals@OKAXIS"))
    telegram.poll()
    xadd(r, topics.MSG_INBOUND, make_msg("msg_web_1", "UPI: quickdeals@okaxis", "web_1", "eng_web", CASE,
                                         platform="website", simulated=False))
    settle()

    assert client.post("/api/dashboard/session",
                       json={"officer_id": "OFC-1", "access_code": "code"}).status_code == 200
    board = client.get("/api/dashboard").json()
    [match] = board["matches"]
    assert {match["a"]["conversation_id"], match["b"]["conversation_id"]} == {"tg_99_555", "web_1"}
    assert "HR Priya" in (match["a"]["account"], match["b"]["account"])
    assert len(match["shared"][0]["indicator_ids"]) == 2 and match["caveat"]
    assert client.post(f"/api/dashboard/matches/{match['hit_id']}/decision",
                       json={"decision": "approved"}).status_code == 202
    assert client.get("/api/dashboard").json()["matches"][0]["decision"] == "approved"
    assert not r.exists(DEADLETTER)


@pytest.mark.parametrize("text", ["Pay a.b@ybl, call 9 8 7 6 5 4 3 2 1 0", "wa.me/919876543210"])
def test_a_repeated_message_keeps_its_ids(r, text):
    service = ProfilingService(r, Index())
    for message_id, conversation in (("m1", "c1"), ("m2", "c2"), ("m2", "c2")):
        xadd(r, topics.MSG_INBOUND, make_msg(message_id, text, conversation))
    for _, fields in r.xrange(topics.MSG_INBOUND):
        service.handle(topics.MSG_INBOUND, fields)
    events = [decode(f, IndicatorsExtracted) for _, f in r.xrange(topics.INDICATORS_EXTRACTED)]
    assert events[1] == events[2]
    hits = [decode(f, CorrelationHit) for _, f in r.xrange(topics.CORRELATION_HIT)]
    assert len(hits) == 4 and len({h.hit_id for h in hits}) == 2

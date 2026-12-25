"""The sample case behind the demo dashboard: valid, simulated, and linked."""

import pytest
from fastapi.testclient import TestClient

from app.modules.browser_agent.demo_case import build_demo
from app.schemas import OutboundRequest, check_outbound_text, decode, topics


@pytest.fixture(scope="module")
def demo():
    return build_demo()


@pytest.fixture(scope="module")
def board(demo):
    client = TestClient(demo[0])
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DASHBOARD_ACCESS_CODE", "code")
        client.post("/api/dashboard/session", json={"officer_id": "OFC-1", "access_code": "code"})
    return client.get("/api/dashboard").json()


def test_everything_is_marked_simulated_and_in_the_past(board):
    assert board["conversations"] and all(c["simulated"] for c in board["conversations"])
    assert all(m["at"] < board["generated_at"] for m in board["messages"])


def test_same_upi_links_telegram_to_the_website(board):
    platform = {c["conversation_id"]: c["platform"] for c in board["conversations"]}
    pairs = [{platform[m["a"]["conversation_id"]], platform[m["b"]["conversation_id"]]}
             for m in board["matches"] if m["shared"][0]["value"] == "quickdeals@okaxis"]
    assert {"telegram", "website"} in pairs


def test_demo_replies_obey_the_outbound_rule(demo):
    texts = [decode(f, OutboundRequest).text
             for _, f in demo[0].state.redis.xrange(topics.MSG_OUTBOUND_REQUEST)]
    assert texts and all(check_outbound_text(t).verdict == "send" for t in texts)


def test_browser_agent_does_not_pick_up_the_sample_requests(demo):
    r = demo[0].state.redis
    new = r.xreadgroup("agent-website", "test", {topics.MSG_OUTBOUND_REQUEST: ">"})
    assert not new


def test_agent_ignores_the_history_but_answers_a_new_message(demo):
    app, agent, extractor = demo
    r = app.state.redis
    before = r.xlen(topics.DRAFT_PENDING)
    agent.run_once()
    extractor.run_once()
    assert r.xlen(topics.DRAFT_PENDING) == before
    TestClient(app).post("/api/simulate/inbound", json={
        "conversation_id": "live_1", "engagement_id": "eng_jobs", "text": "Pay to new@okaxis"})
    agent.run_once()
    assert r.xlen(topics.DRAFT_PENDING) == before + 1

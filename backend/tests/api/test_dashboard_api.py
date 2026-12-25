"""/api/dashboard: everything the investigator dashboard draws, from the streams."""

from datetime import timedelta

import pytest

from app.schemas import CorrelationHit, DeliveryReceipt, MatchDecision, decode, encode, topics
from factories import T0, make_decision, make_draft, make_indicators, make_msg, make_outbound, xadd


CODE = "correct-code"


def sign_in(client, code=CODE, officer_id="OFC-1"):
    return client.post("/api/dashboard/session", json={"officer_id": officer_id, "access_code": code})


@pytest.fixture
def signed_out(client):
    client.cookies.clear()
    return client


@pytest.fixture
def client(client, monkeypatch):  # conftest's console client, signed in to the dashboard
    monkeypatch.setenv("DASHBOARD_ACCESS_CODE", CODE)
    assert sign_in(client).status_code == 200
    return client


def make_hit(hit_id="hit_1", a="conv_1", b="conv_2", value="quickdeals@okaxis"):
    return CorrelationHit(
        hit_id=hit_id, case_ref="TNCCPS/2026/0001", a={"conversation_id": a, "account": a},
        b={"conversation_id": b, "account": b}, strength="exact", meaning="same_payee",
        shared=[{"type": "upi_id", "value": value, "indicator_ids": ["ind_1"], "specificity": 0.9}],
        score=0.9, caveat="A lead, not proof of identity.",
    )


def test_empty_streams_give_empty_lists(client):
    body = client.get("/api/dashboard").json()
    assert [e["id"] for e in body["engagements"]] == ["eng_1"]
    for key in ("conversations", "messages", "indicators", "drafts", "matches"):
        assert body[key] == []


def test_messages_from_both_sides_with_delivery(client, r):
    xadd(r, topics.MSG_INBOUND, make_msg())
    xadd(r, topics.MSG_OUTBOUND_REQUEST, make_outbound())
    xadd(r, topics.MSG_DELIVERY, DeliveryReceipt(
        request_id="req_1", status="failed", reason="captcha", at=T0))
    body = client.get("/api/dashboard").json()
    assert [(m["kind"], m["conversation_id"]) for m in body["messages"]] == [
        ("suspect", "conv_1"), ("ai", "conv_1")]
    assert body["messages"][1]["delivery_reason"] == "captcha"
    conv = body["conversations"][0]
    assert (conv["platform"], conv["account"], conv["simulated"]) == ("simulator", "conv_1", True)


def test_indicator_is_dated_by_its_message_and_not_counted_twice(client, r):
    xadd(r, topics.MSG_INBOUND, make_msg(received_at=T0 + timedelta(minutes=7)))
    event = make_indicators([("ind_1", "upi_id", "QuickDeals@okaxis")])
    xadd(r, topics.INDICATORS_EXTRACTED, event)
    xadd(r, topics.INDICATORS_EXTRACTED, event)
    [ind] = client.get("/api/dashboard").json()["indicators"]
    assert ind["at"].startswith("2026-12-20T10:07")
    assert (ind["value_norm"], ind["slot"]) == ("quickdeals@okaxis", "payment_identifier")


def test_redelivered_message_is_shown_once(client, r):
    xadd(r, topics.MSG_INBOUND, make_msg())
    xadd(r, topics.MSG_INBOUND, make_msg())
    assert len(client.get("/api/dashboard").json()["messages"]) == 1


def test_draft_carries_status_and_action(client, r):
    xadd(r, topics.MSG_INBOUND, make_msg())
    xadd(r, topics.DRAFT_PENDING, make_draft())
    xadd(r, topics.DRAFT_DECISION, make_decision(action="reject"))
    [draft] = client.get("/api/dashboard").json()["drafts"]
    assert (draft["status"], draft["action"]) == ("decided", "reject")


def test_officer_decision_is_published_and_newest_wins(client, r):
    xadd(r, topics.CORRELATION_HIT, make_hit())
    assert client.get("/api/dashboard").json()["matches"][0]["decision"] == "pending"
    for decision in ("rejected", "approved"):
        resp = client.post("/api/dashboard/matches/hit_1/decision",
                           json={"decision": decision, "note": "same payee"})
        assert resp.status_code == 202
    [match] = client.get("/api/dashboard").json()["matches"]
    assert (match["decision"], match["decided_by"]) == ("approved", "OFC-1")
    sent = [decode(f, MatchDecision).decision for _, f in r.xrange(topics.MATCH_DECISION)]
    assert sent == ["rejected", "approved"]
    assert decode(r.xrange(topics.CORRELATION_HIT)[0][1], CorrelationHit).decision == "pending"


def test_decision_on_unknown_match_is_refused(client, r):
    resp = client.post("/api/dashboard/matches/nope/decision", json={"decision": "approved"})
    assert resp.status_code == 404
    assert r.xlen(topics.MATCH_DECISION) == 0


def test_nothing_is_readable_or_writable_signed_out(signed_out, r):
    xadd(r, topics.CORRELATION_HIT, make_hit())
    assert signed_out.get("/api/dashboard").status_code == 401
    assert signed_out.post("/api/dashboard/matches/hit_1/decision",
                           json={"decision": "approved"}).status_code == 401
    assert r.xlen(topics.MATCH_DECISION) == 0


def test_wrong_code_and_blank_officer_are_refused(signed_out):
    assert sign_in(signed_out, code="wrong").status_code == 401
    assert sign_in(signed_out, officer_id="  ").status_code == 422
    assert signed_out.get("/api/dashboard").status_code == 401


def test_no_configured_code_means_nobody_gets_in(signed_out, monkeypatch):
    monkeypatch.setenv("DASHBOARD_ACCESS_CODE", "")
    assert sign_in(signed_out, code="").status_code == 503


def test_guessing_is_slowed_down(signed_out):
    for _ in range(5):
        assert sign_in(signed_out, code="wrong").status_code == 401
    assert sign_in(signed_out).status_code == 429


def test_sign_out_ends_the_session_on_the_server(client):
    cookie = dict(client.cookies)
    assert client.get("/api/dashboard/session").json() == {"officer_id": "OFC-1"}
    assert client.delete("/api/dashboard/session").status_code == 204
    assert client.get("/api/dashboard", cookies=cookie).status_code == 401

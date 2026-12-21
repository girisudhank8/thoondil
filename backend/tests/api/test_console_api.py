import json
from pathlib import Path

from app.schemas import CaseControl, DraftDecision, NormalizedMessage, decode, topics

from datetime import timedelta

from factories import T0, make_draft, make_msg, make_outbound, xadd

from app.main import CONSOLE_DIR as STATIC  # noqa: E402


def entries(r, topic, model):
    return [decode(fields, model) for _, fields in r.xrange(topic)]


def test_meta(client):
    assert client.get("/api/meta").json() == {"mode": "test", "drafter": "stub"}


def test_simulate_inbound_publishes_simulated_message(client, r):
    resp = client.post("/api/simulate/inbound",
                       json={"conversation_id": "conv_9", "engagement_id": "eng_1", "text": "Hi sis"})
    assert resp.status_code == 202
    [m] = entries(r, topics.MSG_INBOUND, NormalizedMessage)
    assert m.message_id == resp.json()["message_id"]
    assert m.simulated and m.author_role == "suspect" and m.direction == "inbound"
    assert m.case_ref == "TNCCPS/2026/0001" and m.conversation_id == "conv_9"


def test_simulate_unknown_engagement_404(client):
    resp = client.post("/api/simulate/inbound",
                       json={"conversation_id": "conv_9", "engagement_id": "eng_x", "text": "Hi"})
    assert resp.status_code == 404


def test_simulate_rejects_bad_conversation_id(client):
    resp = client.post("/api/simulate/inbound",
                       json={"conversation_id": "bad id!", "engagement_id": "eng_1", "text": "Hi"})
    assert resp.status_code == 422


def test_pending_lists_latest_undecided_draft(client, r):
    xadd(r, topics.DRAFT_PENDING, make_draft("drf_1"))
    xadd(r, topics.DRAFT_PENDING, make_draft("drf_2"))
    xadd(r, topics.DRAFT_PENDING, make_draft("drf_3", conversation_id="conv_2"))
    ids = [d["draft_id"] for d in client.get("/api/drafts/pending").json()]
    assert sorted(ids) == ["drf_2", "drf_3"]
    assert client.get("/api/drafts/pending").json()[0]["schema"] == "draft_pending/1"


def test_decision_approve_publishes_draft_decision(client, r):
    xadd(r, topics.DRAFT_PENDING, make_draft("drf_1"))
    resp = client.post("/api/drafts/drf_1/decision", json={"action": "approve", "officer_id": "OFC-7"})
    assert resp.status_code == 202
    [d] = entries(r, topics.DRAFT_DECISION, DraftDecision)
    assert d.officer_id == "OFC-7" and d.action == "approve" and d.conversation_id == "conv_1"
    assert client.get("/api/drafts/pending").json() == []


def test_decision_twice_conflicts(client, r):
    xadd(r, topics.DRAFT_PENDING, make_draft("drf_1"))
    body = {"action": "approve", "officer_id": "OFC-7"}
    assert client.post("/api/drafts/drf_1/decision", json=body).status_code == 202
    resp = client.post("/api/drafts/drf_1/decision", json=body)
    assert resp.status_code == 409 and resp.json()["detail"] == "decided"
    assert r.xlen(topics.DRAFT_DECISION) == 1


def test_decision_on_superseded_draft_conflicts(client, r):
    xadd(r, topics.DRAFT_PENDING, make_draft("drf_1"))
    xadd(r, topics.DRAFT_PENDING, make_draft("drf_2"))           # newer draft, same conversation
    xadd(r, topics.MSG_INBOUND, make_msg("msg_3", conversation_id="conv_3"))
    xadd(r, topics.DRAFT_PENDING, make_draft("drf_3", conversation_id="conv_3", in_reply_to_message_id="msg_3"))
    xadd(r, topics.MSG_INBOUND, make_msg("msg_9", conversation_id="conv_3"))  # newer suspect message
    body = {"action": "approve", "officer_id": "OFC-7"}
    for draft_id in ("drf_1", "drf_3"):
        resp = client.post(f"/api/drafts/{draft_id}/decision", json=body)
        assert resp.status_code == 409 and resp.json()["detail"] == "superseded"
    assert r.xlen(topics.DRAFT_DECISION) == 0


def test_edit_with_link_rejected_422(client, r):
    xadd(r, topics.DRAFT_PENDING, make_draft("drf_1"))
    resp = client.post("/api/drafts/drf_1/decision",
                       json={"action": "edit", "officer_id": "OFC-7", "edited_text": "see wa.me/9198"})
    assert resp.status_code == 422
    assert "contains_link" in resp.json()["detail"]["reasons"]
    assert r.xlen(topics.DRAFT_DECISION) == 0


def test_edit_without_text_422(client, r):
    xadd(r, topics.DRAFT_PENDING, make_draft("drf_1"))
    resp = client.post("/api/drafts/drf_1/decision", json={"action": "edit", "officer_id": "OFC-7"})
    assert resp.status_code == 422
    assert r.xlen(topics.DRAFT_DECISION) == 0


def test_edit_publishes_edited_text(client, r):
    xadd(r, topics.DRAFT_PENDING, make_draft("drf_1"))
    resp = client.post("/api/drafts/drf_1/decision",
                       json={"action": "edit", "officer_id": "OFC-7", "edited_text": "Yaaru neenga?"})
    assert resp.status_code == 202
    [d] = entries(r, topics.DRAFT_DECISION, DraftDecision)
    assert d.action == "edit" and d.edited_text == "Yaaru neenga?"


def test_blank_officer_422(client, r):
    xadd(r, topics.DRAFT_PENDING, make_draft("drf_1"))
    resp = client.post("/api/drafts/drf_1/decision", json={"action": "approve", "officer_id": "   "})
    assert resp.status_code == 422


def test_unknown_draft_404(client):
    resp = client.post("/api/drafts/drf_nope/decision", json={"action": "approve", "officer_id": "OFC-7"})
    assert resp.status_code == 404


def test_transcript_merges_inbound_and_outbound_in_order(client, r):
    # Ordered by timestamp: entry IDs from two different streams are not comparable.
    xadd(r, topics.MSG_INBOUND, make_msg("msg_1", "first", received_at=T0))
    xadd(r, topics.MSG_OUTBOUND_REQUEST, make_outbound("req_1", text="reply one", minutes=1))
    xadd(r, topics.MSG_INBOUND, make_msg("msg_2", "second", received_at=T0 + timedelta(minutes=2)))
    xadd(r, topics.MSG_INBOUND, make_msg("msg_x", "other conv", conversation_id="conv_2"))
    items = client.get("/api/conversations/conv_1/transcript").json()
    assert [(i["kind"], i["text"]) for i in items] == [
        ("suspect", "first"), ("ai", "reply one"), ("suspect", "second")]
    assert items[1]["approved_by"] == "OFC-1" and items[0]["simulated"] is True


def test_conversations_summary(client, r):
    xadd(r, topics.MSG_INBOUND, make_msg("msg_1", "first"))
    xadd(r, topics.MSG_INBOUND, make_msg("msg_2", "hello", conversation_id="conv_2"))
    xadd(r, topics.DRAFT_PENDING, make_draft("drf_2", conversation_id="conv_2", in_reply_to_message_id="msg_2"))
    convs = client.get("/api/conversations").json()
    assert [c["conversation_id"] for c in convs] == ["conv_2", "conv_1"]
    assert convs[0]["pending_draft_id"] == "drf_2" and convs[1]["pending_draft_id"] is None
    assert convs[0]["last_text"] == "hello"


def test_control_pause_then_resume(client, r, repo):
    resp = client.post("/api/engagements/eng_1/control", json={"command": "pause", "officer_id": "OFC-7"})
    assert resp.status_code == 200 and resp.json()["state"] == "paused"
    assert resp.json()["allowed_commands"] == ["resume", "takeover", "terminate"]
    client.post("/api/engagements/eng_1/control", json={"command": "resume", "officer_id": "OFC-7"})
    assert repo.get_state("eng_1").value == "active"
    cmds = entries(r, topics.CASE_CONTROL, CaseControl)
    assert [c.command.value for c in cmds] == ["pause", "resume"]
    assert cmds[0].issued_by == "OFC-7" and cmds[0].case_ref == "TNCCPS/2026/0001"


def test_control_invalid_transition_409(client, r):
    client.post("/api/engagements/eng_1/control", json={"command": "terminate", "officer_id": "OFC-7"})
    resp = client.post("/api/engagements/eng_1/control", json={"command": "resume", "officer_id": "OFC-7"})
    assert resp.status_code == 409
    assert r.xlen(topics.CASE_CONTROL) == 1


def test_control_unknown_engagement_404(client):
    resp = client.post("/api/engagements/eng_x/control", json={"command": "pause", "officer_id": "OFC-7"})
    assert resp.status_code == 404


def test_engagements_list_allowed_commands(client):
    [row] = client.get("/api/engagements").json()
    assert row["id"] == "eng_1" and row["state"] == "active"
    assert row["allowed_commands"] == ["pause", "takeover", "terminate"]


def test_suspect_html_returned_verbatim(client, r):
    evil = "<img src=x onerror=alert(1)>"
    client.post("/api/simulate/inbound", json={"conversation_id": "conv_1", "engagement_id": "eng_1", "text": evil})
    [item] = client.get("/api/conversations/conv_1/transcript").json()
    assert item["text"] == evil


def test_static_js_never_uses_innerHTML():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert banned not in js


def test_index_served(client):
    resp = client.get("/")
    assert resp.status_code == 200 and "Conversation console" in resp.text


def test_dev_app_has_demo_draft():
    from fastapi.testclient import TestClient

    from app.modules.agent.dev import create_dev_app

    c = TestClient(create_dev_app())
    [draft] = c.get("/api/drafts/pending").json()
    assert draft["model"] == "stub" and draft["conversation_id"] == "conv_demo_1"
    assert c.get("/api/meta").json()["mode"] == "dev"


def test_cancelled_draft_leaves_the_pending_list(client, r):
    from app.schemas import DraftOutcome
    from factories import make_draft, xadd

    xadd(r, topics.DRAFT_PENDING, make_draft("drf_1"))
    assert [d["draft_id"] for d in client.get("/api/drafts/pending").json()] == ["drf_1"]
    xadd(r, topics.DRAFT_OUTCOME, DraftOutcome(
        draft_id="drf_1", conversation_id="conv_1", outcome="cancelled", officer_id="OFC-9", at=T0))
    assert client.get("/api/drafts/pending").json() == []
    assert client.get("/api/drafts/drf_1").json()["status"] == "cancelled"

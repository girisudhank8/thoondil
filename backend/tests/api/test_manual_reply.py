import pytest

from app.schemas import EngagementState as S, OutboundRequest, decode, topics

from factories import T0, make_msg, make_outbound, xadd


@pytest.fixture
def taken_over(repo):
    repo.set_state("eng_1", S.TAKEN_OVER)


def reply(client, text="Sari, naan yosichu solren", officer="OFC-4", cid="conv_1"):
    return client.post(f"/api/conversations/{cid}/reply", json={"officer_id": officer, "text": text})


def requests(r):
    return [decode(f, OutboundRequest) for _, f in r.xrange(topics.MSG_OUTBOUND_REQUEST)]


def test_manual_reply_publishes_request(client, r, taken_over):
    xadd(r, topics.MSG_INBOUND, make_msg("msg_1", "hello?", platform="telegram"))
    resp = reply(client)
    assert resp.status_code == 202
    [req] = requests(r)
    assert resp.json() == {"request_id": req.request_id}
    assert (req.origin, req.approved_by, req.text) == ("human_manual", "OFC-4", "Sari, naan yosichu solren")
    assert (req.case_ref, req.engagement_id, req.conversation_id) == ("TNCCPS/2026/0001", "eng_1", "conv_1")
    assert req.platform == "telegram"
    assert req.decision_trace_id is None and req.policy_verdict == "send" and req.not_before == T0


def test_manual_reply_requires_taken_over(client, r):
    xadd(r, topics.MSG_INBOUND, make_msg("msg_1", "hello?"))
    resp = reply(client)
    assert resp.status_code == 409 and "take over first" in resp.json()["detail"]
    assert requests(r) == []


def test_manual_reply_unknown_conversation_404(client, r, taken_over):
    assert reply(client, cid="conv_nope").status_code == 404
    assert requests(r) == []


def test_manual_reply_blocks_links(client, r, taken_over):
    xadd(r, topics.MSG_INBOUND, make_msg("msg_1", "hello?"))
    resp = reply(client, text="see growfast.test")
    assert resp.status_code == 422 and resp.json()["detail"]["reasons"] == ["contains_link"]
    assert reply(client, text="x" * 1001).status_code == 422
    assert requests(r) == []


def test_manual_reply_needs_officer(client, r, taken_over):
    xadd(r, topics.MSG_INBOUND, make_msg("msg_1", "hello?"))
    assert reply(client, officer="  ").status_code == 422
    assert reply(client, text="").status_code == 422
    assert requests(r) == []


def test_transcript_marks_investigator_messages(client, r):
    xadd(r, topics.MSG_OUTBOUND_REQUEST, make_outbound("req_ai"))
    manual = make_outbound("req_man", minutes=2).model_copy(
        update={"origin": "human_manual", "decision_trace_id": None, "approved_by": "OFC-4"})
    xadd(r, topics.MSG_OUTBOUND_REQUEST, manual)
    items = client.get("/api/conversations/conv_1/transcript").json()
    assert [(i["kind"], i["approved_by"]) for i in items] == [("ai", "OFC-1"), ("investigator", "OFC-4")]

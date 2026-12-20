from datetime import timedelta

from thoondil_contracts import DeliveryReceipt, DraftOutcome, topics
from thoondil_conversation.stores import RedisCapabilityStore, RedisLedgerStore

from factories import T0, make_capability, make_draft, make_indicators, make_outbound, xadd


def outcome(draft_id, kind, request_id=None):
    return DraftOutcome(draft_id=draft_id, conversation_id="conv_1", outcome=kind,
                        officer_id="OFC-1", request_id=request_id, at=T0)


def test_draft_status_includes_outcome(client, r):
    xadd(r, topics.DRAFT_PENDING, make_draft("drf_1"))
    body = client.get("/api/drafts/drf_1").json()
    assert body == {"draft_id": "drf_1", "status": "pending", "outcome": None}

    xadd(r, topics.DRAFT_OUTCOME, outcome("drf_1", "stale_decision"))
    xadd(r, topics.DRAFT_OUTCOME, outcome("drf_1", "window_closed"))  # the last one wins
    xadd(r, topics.DRAFT_OUTCOME, outcome("drf_other", "rejected"))
    got = client.get("/api/drafts/drf_1").json()["outcome"]
    assert got["outcome"] == "window_closed" and got["officer_id"] == "OFC-1"


def test_draft_status_unknown_404(client):
    assert client.get("/api/drafts/drf_nope").status_code == 404


def test_context_lists_ledger_and_missing(client, r):
    RedisLedgerStore(r).add(make_indicators([
        ("ind_1", "upi_id", "quickdeals@okaxis"),
        ("ind_2", "claimed_location", "Kolkata", "claim"),
    ]))
    body = client.get("/api/conversations/conv_1/context").json()
    assert [(e["slot"], e["value"], e["cls"]) for e in body["ledger"]] == [
        ("payment_identifier", "quickdeals@okaxis", "observed"),
        ("claimed_location", "Kolkata", "claim"),
    ]
    assert body["missing"] == ["alternate_contact", "platform_or_website", "operator_names"]
    assert body["capability"] is None and body["window"] == "unknown"


def test_context_window_states(client, r):
    caps = RedisCapabilityStore(r)
    caps.put(make_capability(closes_in_minutes=30))
    body = client.get("/api/conversations/conv_1/context").json()
    assert body["window"] == "open"
    assert body["capability"]["window_closes_at"].startswith("2026-12-20T10:30")
    caps.put(make_capability(observed_minutes=1, closes_in_minutes=-1))
    assert client.get("/api/conversations/conv_1/context").json()["window"] == "closed"


def test_transcript_shows_latest_delivery_status(client, r):
    xadd(r, topics.MSG_OUTBOUND_REQUEST, make_outbound("req_1"))
    [item] = client.get("/api/conversations/conv_1/transcript").json()
    assert item["delivery_status"] is None and item["delivery_reason"] is None

    for status, minutes in (("queued", 1), ("rejected_by_guard", 2)):
        xadd(r, topics.MSG_DELIVERY, DeliveryReceipt(
            request_id="req_1", status=status, at=T0 + timedelta(minutes=minutes),
            reason="engagement_not_active" if status == "rejected_by_guard" else None))
    xadd(r, topics.MSG_DELIVERY, DeliveryReceipt(request_id="req_other", status="read", at=T0))
    [item] = client.get("/api/conversations/conv_1/transcript").json()
    assert item["delivery_status"] == "rejected_by_guard"
    assert item["delivery_reason"] == "engagement_not_active"

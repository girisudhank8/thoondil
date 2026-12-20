import json
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from thoondil_contracts import decode, encode, topics
from thoondil_contracts.capability import PlatformCapability, free_text_allowed
from thoondil_contracts.delivery import DeliveryReceipt
from thoondil_contracts.drafts import DraftOutcome
from thoondil_contracts.ledger import INDICATOR_SLOT, SLOTS, slot_for

T0 = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)


def outcome(**kw):
    base = dict(draft_id="drf_1", conversation_id="conv_1", outcome="rejected",
                officer_id="OFC-1", at=T0)
    base.update(kw)
    return DraftOutcome(**base)


def cap(**kw):
    base = dict(conversation_id="conv_1", platform="telegram", can_send_free_text=True,
                observed_at=T0)
    base.update(kw)
    return PlatformCapability(**base)


def test_outcome_sent_requires_request_id():
    with pytest.raises(ValidationError):
        outcome(outcome="sent")
    assert outcome(outcome="sent", request_id="req_1").request_id == "req_1"
    with pytest.raises(ValidationError):
        outcome(outcome="rejected", request_id="req_1")
    with pytest.raises(ValidationError):
        outcome(outcome="exploded")


def test_outcome_roundtrip():
    o = outcome(outcome="window_closed")
    wire = o.to_wire()
    assert json.loads(wire)["schema"] == "draft_outcome/1"
    assert DraftOutcome.from_wire(wire) == o


def test_free_text_allowed_rules():
    assert free_text_allowed(cap(window_closes_at=T0 + timedelta(hours=1)), T0)
    assert not free_text_allowed(cap(window_closes_at=T0 - timedelta(seconds=1)), T0)
    assert not free_text_allowed(cap(window_closes_at=T0), T0)  # closes exactly now
    assert not free_text_allowed(cap(can_send_free_text=False), T0)
    assert not free_text_allowed(cap(template_required=True), T0)
    assert free_text_allowed(cap(window_closes_at=None), T0)


def test_capability_roundtrip():
    c = cap(window_closes_at=T0, rate_budget_left=3)
    assert json.loads(c.to_wire())["schema"] == "platform_capability/1"
    assert PlatformCapability.from_wire(c.to_wire()) == c


def test_delivery_roundtrip():
    d = DeliveryReceipt(request_id="req_1", status="rejected_by_guard",
                        reason="engagement_not_active", at=T0)
    wire = d.to_wire()
    assert json.loads(wire)["schema"] == "delivery_receipt/1"
    assert DeliveryReceipt.from_wire(wire) == d
    with pytest.raises(ValidationError):
        DeliveryReceipt(request_id="req_1", status="teleported", at=T0)


def test_slot_map():
    assert slot_for("upi_id") == "payment_identifier"
    assert slot_for("phone") == "alternate_contact"
    assert slot_for("domain") == "platform_or_website"
    assert slot_for("company") == "operator_names"
    assert slot_for("claimed_location") == "claimed_location"
    assert slot_for("weird") is None
    assert set(INDICATOR_SLOT.values()) == set(SLOTS)


def test_slots_priority_order():
    assert SLOTS == ("payment_identifier", "alternate_contact", "platform_or_website",
                     "operator_names", "claimed_location")


def test_topic_models_day2():
    assert topics.DRAFT_OUTCOME == "draft.outcome"
    assert topics.TOPIC_MODEL[topics.DRAFT_OUTCOME] is DraftOutcome
    assert topics.TOPIC_MODEL[topics.PLATFORM_CAPABILITY] is PlatformCapability
    assert topics.TOPIC_MODEL[topics.MSG_DELIVERY] is DeliveryReceipt
    o = outcome()
    assert decode(encode(o), DraftOutcome) == o


def test_outcome_rate_limited_valid():
    assert outcome(outcome="rate_limited").outcome == "rate_limited"

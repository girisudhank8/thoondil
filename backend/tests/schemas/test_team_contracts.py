"""Contracts the four modules agreed on for parallel work (see TEAMWORK.md)."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.schemas import EngagementState, MatchDecision, OutboundRequest, decode, encode, may_send, topics

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)


def test_match_decision_roundtrips_on_its_topic():
    decision = MatchDecision(hit_id="hit_1", decision="approved", officer_id="OFC-1", decided_at=T0)
    assert decode(encode(decision), topics.TOPIC_MODEL[topics.MATCH_DECISION]) == decision


@pytest.mark.parametrize("bad", [{"decision": "pending"}, {"officer_id": " "}])
def test_match_decision_needs_a_verdict_and_an_officer(bad):
    with pytest.raises(ValidationError):
        MatchDecision(**{"hit_id": "hit_1", "decision": "rejected", "officer_id": "OFC-1",
                         "decided_at": T0, **bad})


@pytest.mark.parametrize("state", list(EngagementState))
def test_ai_sends_only_while_active_and_officers_only_while_taken_over(state):
    assert may_send(state, "ai_approved") is (state is EngagementState.ACTIVE)
    assert may_send(state, "human_manual") is (state is EngagementState.TAKEN_OVER)


def test_outbound_request_must_name_its_platform():
    with pytest.raises(ValidationError, match="platform"):
        OutboundRequest(
            request_id="req_1", case_ref="C", engagement_id="eng_1", conversation_id="conv_1",
            text="hi", not_before=T0, origin="ai_approved", approved_by="OFC-1",
            policy_verdict="send",
        )

import pytest
from pydantic import ValidationError

from app.schemas.outbound import OutboundRequest

from datetime import datetime, timezone

T0 = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)


def make_req(**kw):
    base = dict(
        request_id="req_1",
        case_ref="TNCCPS/2026/0142",
        engagement_id="eng_1",
        conversation_id="conv_1",
        platform="simulator",
        text="Sari, eppadi pay pannanum?",
        not_before=T0,
        origin="ai_approved",
        decision_trace_id="drf_1",
        approved_by="OFC-1",
        policy_verdict="send",
    )
    base.update(kw)
    return OutboundRequest(**base)


def test_send_requires_approver():
    with pytest.raises(ValidationError):
        make_req(approved_by=None)
    with pytest.raises(ValidationError):
        make_req(approved_by="  ")
    assert make_req(policy_verdict="hold", approved_by=None).approved_by is None


def test_outbound_wire_schema():
    assert '"schema":"outbound_request/1"' in make_req().to_wire()

import json
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from thoondil_contracts.control import (
    CaseControl,
    ControlCommand as C,
    allowed_commands,
    apply_command,
)
from thoondil_contracts.engagement import EngagementState as S, InvalidTransition


def make_cc(**kw):
    base = dict(
        command_id="cmd_1",
        case_ref="TNCCPS/2026/0142",
        engagement_id="eng_1",
        command=C.PAUSE,
        issued_by="OFC-1",
        issued_at=datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc),
    )
    base.update(kw)
    return CaseControl(**base)


def test_resume_from_taken_over():
    assert apply_command(S.TAKEN_OVER, C.RESUME) is S.ACTIVE


def test_pause_from_completed_raises():
    with pytest.raises(InvalidTransition):
        apply_command(S.COMPLETED, C.PAUSE)


@pytest.mark.parametrize(
    "state", [S.DRAFT, S.PENDING_APPROVAL, S.ACTIVE, S.PAUSED, S.TAKEN_OVER]
)
def test_terminate_from_every_non_terminal_state(state):
    assert apply_command(state, C.TERMINATE) is S.TERMINATED


def test_allowed_commands_for_active():
    assert allowed_commands(S.ACTIVE) == [C.PAUSE, C.TAKEOVER, C.TERMINATE]


def test_allowed_commands_for_terminated_empty():
    assert allowed_commands(S.TERMINATED) == []


def test_case_control_wire_roundtrip():
    cc = make_cc(reason="suspect asked for OTP")
    wire = cc.to_wire()
    assert json.loads(wire)["schema"] == "case_control/1"
    assert json.loads(wire)["command"] == "pause"
    assert CaseControl.from_wire(wire) == cc


def test_case_control_rejects_naive_datetime():
    with pytest.raises(ValidationError):
        make_cc(issued_at=datetime(2026, 12, 20, 10, 0))

import pytest

from thoondil_contracts.engagement import (
    TERMINAL_STATES,
    TRANSITIONS,
    EngagementState as S,
    InvalidTransition,
    ai_may_send,
    transition,
)


def test_only_active_may_send():
    assert [s for s in S if ai_may_send(s)] == [S.ACTIVE]


def test_terminal_states_have_no_exits():
    assert TERMINAL_STATES == {S.COMPLETED, S.TERMINATED}
    for s in TERMINAL_STATES:
        assert TRANSITIONS[s] == frozenset()
        for target in S:
            with pytest.raises(InvalidTransition):
                transition(s, target)


def test_every_state_has_a_transition_row():
    assert set(TRANSITIONS) == set(S)


def test_allowed_transition_returns_target():
    assert transition(S.PENDING_APPROVAL, S.ACTIVE) is S.ACTIVE


def test_disallowed_transition_raises():
    with pytest.raises(InvalidTransition):
        transition(S.DRAFT, S.ACTIVE)  # must pass through pending_approval

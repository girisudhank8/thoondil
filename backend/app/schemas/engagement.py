"""Engagement lifecycle (Module 4): Draft -> Pending approval -> Active <-> Paused
-> Taken over -> Completed / Terminated. The AI may send only while Active.

Module 1's send guard calls the taken-over state "Manual".
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

from app.schemas.messages import Origin


class EngagementState(StrEnum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    ACTIVE = "active"
    PAUSED = "paused"
    TAKEN_OVER = "taken_over"
    COMPLETED = "completed"
    TERMINATED = "terminated"


_S = EngagementState

TERMINAL_STATES: frozenset[EngagementState] = frozenset({_S.COMPLETED, _S.TERMINATED})

TRANSITIONS: Mapping[EngagementState, frozenset[EngagementState]] = {
    _S.DRAFT: frozenset({_S.PENDING_APPROVAL, _S.TERMINATED}),
    _S.PENDING_APPROVAL: frozenset({_S.ACTIVE, _S.DRAFT, _S.TERMINATED}),
    _S.ACTIVE: frozenset({_S.PAUSED, _S.TAKEN_OVER, _S.COMPLETED, _S.TERMINATED}),
    _S.PAUSED: frozenset({_S.ACTIVE, _S.TAKEN_OVER, _S.COMPLETED, _S.TERMINATED}),
    _S.TAKEN_OVER: frozenset({_S.ACTIVE, _S.PAUSED, _S.COMPLETED, _S.TERMINATED}),
    _S.COMPLETED: frozenset(),
    _S.TERMINATED: frozenset(),
}


class InvalidTransition(ValueError):
    """The engagement cannot move from its current state to the requested one."""


def transition(current: EngagementState, target: EngagementState) -> EngagementState:
    if target not in TRANSITIONS[current]:
        raise InvalidTransition(f"{current.value} -> {target.value} is not allowed")
    return target


def ai_may_send(state: EngagementState) -> bool:
    return state is EngagementState.ACTIVE


def may_send(state: EngagementState, origin: Origin) -> bool:
    """Every connector's send guard: AI replies while active, officer replies while taken over."""
    if origin == "human_manual":
        return state is EngagementState.TAKEN_OVER
    return ai_may_send(state)

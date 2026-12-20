"""``case.control`` commands (Module 4 -> Modules 1 and 2)."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, Field

from thoondil_contracts._base import WireModel
from thoondil_contracts.engagement import TRANSITIONS, EngagementState, transition


class ControlCommand(StrEnum):
    PAUSE = "pause"
    RESUME = "resume"
    TAKEOVER = "takeover"
    TERMINATE = "terminate"


COMMAND_TARGET: dict[ControlCommand, EngagementState] = {
    ControlCommand.PAUSE: EngagementState.PAUSED,
    ControlCommand.RESUME: EngagementState.ACTIVE,
    ControlCommand.TAKEOVER: EngagementState.TAKEN_OVER,
    ControlCommand.TERMINATE: EngagementState.TERMINATED,
}


class CaseControl(WireModel):
    schema_: Literal["case_control/1"] = Field("case_control/1", alias="schema")
    command_id: str
    case_ref: str
    engagement_id: str
    command: ControlCommand
    issued_by: str
    issued_at: AwareDatetime
    reason: str | None = None


def apply_command(current: EngagementState, command: ControlCommand) -> EngagementState:
    return transition(current, COMMAND_TARGET[command])


def allowed_commands(current: EngagementState) -> list[ControlCommand]:
    return [c for c in ControlCommand if COMMAND_TARGET[c] in TRANSITIONS[current]]

"""OutboundRequest (Module 2 -> Module 1 on ``msg.outbound.request``)."""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from app.schemas._base import WireModel
from app.schemas.messages import Origin, PolicyVerdict


class OutboundRequest(WireModel):
    schema_: Literal["outbound_request/1"] = Field("outbound_request/1", alias="schema")
    request_id: str
    case_ref: str
    engagement_id: str
    conversation_id: str
    platform: str  # copied from the suspect's message; each connector sends only its own
    text: str
    not_before: AwareDatetime
    origin: Origin
    decision_trace_id: str | None = None
    approved_by: str | None = None
    policy_verdict: PolicyVerdict

    @model_validator(mode="after")
    def _send_needs_approver(self) -> OutboundRequest:
        if self.policy_verdict == "send" and not (self.approved_by or "").strip():
            raise ValueError("policy_verdict 'send' requires approved_by")
        return self

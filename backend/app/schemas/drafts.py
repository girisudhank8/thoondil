"""Draft review messages: ``draft.pending`` (Module 2 -> console / Module 4) and
``draft.decision`` (console / Module 4 -> Module 2). Proposed on Day 1.
``draft.outcome`` (Module 2 -> console / Module 4) proposed on Day 2."""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from app.schemas._base import Sha256Hex, WireModel
from app.schemas.hashing import sha256_hex
from app.schemas.insight import DraftInsight
from app.schemas.messages import PolicyVerdict

DraftAction = Literal["approve", "edit", "reject"]
DraftOutcomeKind = Literal[
    "sent",
    "rejected",
    "blocked_by_policy",
    "engagement_inactive_at_dispatch",
    "window_closed",
    "rate_limited",
    "stale_decision",
    "cancelled",  # case.control stopped the AI before an officer decided
]


class DraftPending(WireModel):
    schema_: Literal["draft_pending/1"] = Field("draft_pending/1", alias="schema")
    draft_id: str
    case_ref: str
    engagement_id: str
    conversation_id: str
    in_reply_to_message_id: str
    text: str
    text_sha256: Sha256Hex
    policy_verdict: PolicyVerdict
    policy_reasons: list[str] = []
    model: str
    created_at: AwareDatetime
    persona: str | None = None  # Module 2 persona id the reply was written as
    insight: DraftInsight | None = None  # alerts, and why the agent chose this reply

    @model_validator(mode="after")
    def _hash_matches_text(self) -> DraftPending:
        if self.text_sha256 != sha256_hex(self.text):
            raise ValueError("text_sha256 does not match text")
        return self


class DraftDecision(WireModel):
    schema_: Literal["draft_decision/1"] = Field("draft_decision/1", alias="schema")
    draft_id: str
    conversation_id: str
    action: DraftAction
    officer_id: str = Field(min_length=1)
    edited_text: str | None = None
    reason: str | None = None
    decided_at: AwareDatetime

    @model_validator(mode="after")
    def _edit_text_rules(self) -> DraftDecision:
        if self.action == "edit":
            if not (self.edited_text or "").strip():
                raise ValueError("action 'edit' requires non-blank edited_text")
        elif self.edited_text is not None:
            raise ValueError(f"action {self.action!r} must not carry edited_text")
        return self


class DraftOutcome(WireModel):
    """``draft.outcome`` (Module 2 -> console / Module 4): what the agent did with a decision."""

    schema_: Literal["draft_outcome/1"] = Field("draft_outcome/1", alias="schema")
    draft_id: str
    conversation_id: str
    outcome: DraftOutcomeKind
    officer_id: str
    request_id: str | None = None
    at: AwareDatetime

    @model_validator(mode="after")
    def _request_id_iff_sent(self) -> DraftOutcome:
        if (self.outcome == "sent") != (self.request_id is not None):
            raise ValueError("request_id is required for 'sent' and forbidden otherwise")
        return self

"""Draft review messages: ``draft.pending`` (Module 2 -> console / Module 4) and
``draft.decision`` (console / Module 4 -> Module 2). Proposed on Day 1."""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from thoondil_contracts._base import Sha256Hex, WireModel
from thoondil_contracts.hashing import sha256_hex
from thoondil_contracts.messages import PolicyVerdict

DraftAction = Literal["approve", "edit", "reject"]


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

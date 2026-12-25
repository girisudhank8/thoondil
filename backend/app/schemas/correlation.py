"""Correlation hits (Module 3 -> Modules 2 and 4 on ``correlation.hit``).

Module 3's JSON example names the review field ``decision``; its model draft
says ``state``. ``decision`` is used here, to be confirmed by the team.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints

from app.schemas._base import WireModel


class Endpoint(WireModel):
    conversation_id: str
    account: str


class SharedItem(WireModel):
    type: str
    value: str
    indicator_ids: list[str]
    specificity: float


class CorrelationHit(WireModel):
    schema_: Literal["correlation_hit/1"] = Field("correlation_hit/1", alias="schema")
    hit_id: str
    case_ref: str
    a: Endpoint
    b: Endpoint
    strength: Literal["exact", "weak"]
    meaning: Literal["same_channel", "same_payee", "same_service", "same_campaign"]
    shared: list[SharedItem]
    score: float
    caveat: str
    decision: Literal["pending", "approved", "rejected"] = "pending"


class MatchDecision(WireModel):
    """An officer's verdict on a hit (dashboard -> Module 3 on ``match.decision``).
    The newest decision for a ``hit_id`` wins; the hit itself is never rewritten."""

    schema_: Literal["match_decision/1"] = Field("match_decision/1", alias="schema")
    hit_id: str
    decision: Literal["approved", "rejected"]
    officer_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    note: str | None = None
    decided_at: AwareDatetime

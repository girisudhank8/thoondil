"""What Module 2 noticed in the suspect's messages and why it chose its next move.
Carried on ``draft.pending`` so the officer sees it beside the draft. These are
leads for the officer, never findings about a person."""

from __future__ import annotations

from typing import Literal

from app.schemas._base import WireModel
from app.schemas.ledger import LedgerSlot

ScamType = Literal["task_job", "investment", "digital_arrest", "loan_app", "kyc_utility",
                   "parcel_fee", "unknown"]
ScamStage = Literal["contact", "pressure", "payment"]
AlertKind = Literal["marked_detail", "person_at_risk", "otp_request", "id_document", "remote_access", "video_call",
                    "identity_challenge", "new_contact", "payment_demand", "link", "threat"]
PlanAction = Literal["hand_over", "deflect", "stay_in_character", "probe_contradiction", "ask",
                     "engage", "wrap_up"]


class Alert(WireModel):
    kind: AlertKind
    critical: bool
    message: str  # what the officer should know
    evidence: str  # the suspect's words that raised it
    message_id: str


class Contradiction(WireModel):
    topic: Literal["location"]
    earlier: str
    latest: str
    earlier_message_id: str
    latest_message_id: str


class TurnAnalysis(WireModel):
    scam_type: ScamType = "unknown"
    stage: ScamStage = "contact"
    alerts: list[Alert] = []
    contradictions: list[Contradiction] = []


class MarkedDetailNote(WireModel):
    """The invented detail that only this conversation is told (Module 2's ``decoys``)."""

    text: str  # in English, for the officer
    status: Literal["in_this_reply", "given_earlier"]


class DraftInsight(TurnAnalysis):
    action: PlanAction
    objective: LedgerSlot | None = None
    reason: str
    marked_detail: MarkedDetailNote | None = None
    lessons_used: list[str] = []  # officer lessons this reply follows
    persona_conflicts: list[str] = []  # where the draft contradicts the persona's fixed card

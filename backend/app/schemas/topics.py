"""Redis Streams topic names shared by all modules."""

from __future__ import annotations

from collections.abc import Mapping

from app.schemas._base import WireModel
from app.schemas.capability import PlatformCapability
from app.schemas.control import CaseControl
from app.schemas.correlation import CorrelationHit, MatchDecision
from app.schemas.delivery import DeliveryReceipt
from app.schemas.drafts import DraftDecision, DraftOutcome, DraftPending
from app.schemas.indicators import IndicatorsExtracted
from app.schemas.messages import NormalizedMessage
from app.schemas.outbound import OutboundRequest

MSG_INBOUND = "msg.inbound"
MSG_OUTBOUND_REQUEST = "msg.outbound.request"
MSG_OUTBOUND_RECORDED = "msg.outbound.recorded"
MSG_DELIVERY = "msg.delivery"
PLATFORM_CAPABILITY = "platform.capability"
CASE_CONTROL = "case.control"
INDICATORS_EXTRACTED = "indicators.extracted"
CORRELATION_HIT = "correlation.hit"
MATCH_DECISION = "match.decision"
DRAFT_PENDING = "draft.pending"
DRAFT_DECISION = "draft.decision"
DRAFT_OUTCOME = "draft.outcome"
AUDIT_EVENT = "audit.event"

TOPIC_MODEL: Mapping[str, type[WireModel]] = {
    MSG_INBOUND: NormalizedMessage,
    MSG_OUTBOUND_REQUEST: OutboundRequest,
    MSG_OUTBOUND_RECORDED: NormalizedMessage,
    CASE_CONTROL: CaseControl,
    INDICATORS_EXTRACTED: IndicatorsExtracted,
    CORRELATION_HIT: CorrelationHit,
    MATCH_DECISION: MatchDecision,
    DRAFT_PENDING: DraftPending,
    DRAFT_DECISION: DraftDecision,
    DRAFT_OUTCOME: DraftOutcome,
    PLATFORM_CAPABILITY: PlatformCapability,
    MSG_DELIVERY: DeliveryReceipt,
}

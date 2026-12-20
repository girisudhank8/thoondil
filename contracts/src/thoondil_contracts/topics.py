"""Redis Streams topic names shared by all modules."""

from __future__ import annotations

from collections.abc import Mapping

from thoondil_contracts._base import WireModel
from thoondil_contracts.capability import PlatformCapability
from thoondil_contracts.control import CaseControl
from thoondil_contracts.correlation import CorrelationHit
from thoondil_contracts.delivery import DeliveryReceipt
from thoondil_contracts.drafts import DraftDecision, DraftOutcome, DraftPending
from thoondil_contracts.indicators import IndicatorsExtracted
from thoondil_contracts.messages import NormalizedMessage
from thoondil_contracts.outbound import OutboundRequest

MSG_INBOUND = "msg.inbound"
MSG_OUTBOUND_REQUEST = "msg.outbound.request"
MSG_OUTBOUND_RECORDED = "msg.outbound.recorded"
MSG_DELIVERY = "msg.delivery"
PLATFORM_CAPABILITY = "platform.capability"
CASE_CONTROL = "case.control"
INDICATORS_EXTRACTED = "indicators.extracted"
CORRELATION_HIT = "correlation.hit"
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
    DRAFT_PENDING: DraftPending,
    DRAFT_DECISION: DraftDecision,
    DRAFT_OUTCOME: DraftOutcome,
    PLATFORM_CAPABILITY: PlatformCapability,
    MSG_DELIVERY: DeliveryReceipt,
}

"""Shared message contracts for the Thoondil honeypot modules."""

from app.schemas import topics
from app.schemas._base import ContractError, Sha256Hex, WireModel
from app.schemas.bus import PAYLOAD_FIELD, decode, encode
from app.schemas.capability import PlatformCapability, free_text_allowed
from app.schemas.content_rules import LINK_RE, ContentCheck, check_outbound_text
from app.schemas.control import (
    COMMAND_TARGET,
    CaseControl,
    ControlCommand,
    allowed_commands,
    apply_command,
)
from app.schemas.correlation import CorrelationHit, Endpoint, MatchDecision, SharedItem
from app.schemas.delivery import DeliveryReceipt, DeliveryStatus
from app.schemas.drafts import (
    DraftAction,
    DraftDecision,
    DraftOutcome,
    DraftOutcomeKind,
    DraftPending,
)
from app.schemas.engagement import (
    TERMINAL_STATES,
    TRANSITIONS,
    EngagementState,
    InvalidTransition,
    ai_may_send,
    may_send,
    transition,
)
from app.schemas.hashing import (
    GENESIS_HASH,
    canonical_sha256,
    chain_link,
    sha256_file,
    sha256_hex,
)
from app.schemas.ids import new_id
from app.schemas.indicators import (
    DerivedIndicator,
    ExtractionPass,
    Indicator,
    IndicatorClass,
    IndicatorsExtracted,
)
from app.schemas.ledger import INDICATOR_SLOT, SLOTS, LedgerSlot, slot_for
from app.schemas.messages import (
    AUDIO_TYPES,
    Attachment,
    AuthorRole,
    Direction,
    NormalizedMessage,
    Origin,
    PolicyVerdict,
    Sender,
)
from app.schemas.outbound import OutboundRequest

__all__ = [
    "AUDIO_TYPES",
    "slot_for",
    "LedgerSlot",
    "SLOTS",
    "INDICATOR_SLOT",
    "DraftOutcomeKind",
    "DraftOutcome",
    "DeliveryStatus",
    "DeliveryReceipt",
    "free_text_allowed",
    "PlatformCapability",
    "COMMAND_TARGET",
    "GENESIS_HASH",
    "LINK_RE",
    "PAYLOAD_FIELD",
    "TERMINAL_STATES",
    "TRANSITIONS",
    "Attachment",
    "AuthorRole",
    "CaseControl",
    "ContentCheck",
    "ContractError",
    "ControlCommand",
    "CorrelationHit",
    "DerivedIndicator",
    "Direction",
    "DraftAction",
    "DraftDecision",
    "DraftPending",
    "Endpoint",
    "EngagementState",
    "ExtractionPass",
    "Indicator",
    "IndicatorClass",
    "IndicatorsExtracted",
    "InvalidTransition",
    "MatchDecision",
    "NormalizedMessage",
    "Origin",
    "OutboundRequest",
    "PolicyVerdict",
    "Sender",
    "Sha256Hex",
    "SharedItem",
    "WireModel",
    "ai_may_send",
    "allowed_commands",
    "apply_command",
    "canonical_sha256",
    "chain_link",
    "check_outbound_text",
    "decode",
    "encode",
    "may_send",
    "new_id",
    "sha256_file",
    "sha256_hex",
    "topics",
    "transition",
]

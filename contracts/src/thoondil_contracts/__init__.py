"""Shared message contracts for the Thoondil honeypot modules."""

from thoondil_contracts import topics
from thoondil_contracts._base import ContractError, Sha256Hex, WireModel
from thoondil_contracts.bus import PAYLOAD_FIELD, decode, encode
from thoondil_contracts.capability import PlatformCapability, free_text_allowed
from thoondil_contracts.content_rules import LINK_RE, ContentCheck, check_outbound_text
from thoondil_contracts.control import (
    COMMAND_TARGET,
    CaseControl,
    ControlCommand,
    allowed_commands,
    apply_command,
)
from thoondil_contracts.correlation import CorrelationHit, Endpoint, SharedItem
from thoondil_contracts.delivery import DeliveryReceipt, DeliveryStatus
from thoondil_contracts.drafts import (
    DraftAction,
    DraftDecision,
    DraftOutcome,
    DraftOutcomeKind,
    DraftPending,
)
from thoondil_contracts.engagement import (
    TERMINAL_STATES,
    TRANSITIONS,
    EngagementState,
    InvalidTransition,
    ai_may_send,
    transition,
)
from thoondil_contracts.hashing import (
    GENESIS_HASH,
    canonical_sha256,
    chain_link,
    sha256_file,
    sha256_hex,
)
from thoondil_contracts.ids import new_id
from thoondil_contracts.indicators import (
    DerivedIndicator,
    ExtractionPass,
    Indicator,
    IndicatorClass,
    IndicatorsExtracted,
)
from thoondil_contracts.ledger import INDICATOR_SLOT, SLOTS, LedgerSlot, slot_for
from thoondil_contracts.messages import (
    Attachment,
    AuthorRole,
    Direction,
    NormalizedMessage,
    Origin,
    PolicyVerdict,
    Sender,
)
from thoondil_contracts.outbound import OutboundRequest

__all__ = [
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
    "new_id",
    "sha256_file",
    "sha256_hex",
    "topics",
    "transition",
]

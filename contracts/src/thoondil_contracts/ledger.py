"""Module 2's objectives ledger: which indicator types fill which slot (Module 3's table)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

LedgerSlot = Literal[
    "payment_identifier",
    "alternate_contact",
    "platform_or_website",
    "operator_names",
    "claimed_location",
]

# Priority order: the agent steers toward the first missing slot.
SLOTS: tuple[LedgerSlot, ...] = (
    "payment_identifier",
    "alternate_contact",
    "platform_or_website",
    "operator_names",
    "claimed_location",
)

# Indicator ``type`` strings are provisional (Module 3 only published ``upi_id``).
INDICATOR_SLOT: Mapping[str, LedgerSlot] = {
    "upi_id": "payment_identifier",
    "upi_link": "payment_identifier",
    "bank_account": "payment_identifier",
    "ifsc": "payment_identifier",
    "crypto_wallet": "payment_identifier",
    "qr_payload": "payment_identifier",
    "phone": "alternate_contact",
    "whatsapp_link": "alternate_contact",
    "telegram_handle": "alternate_contact",
    "telegram_link": "alternate_contact",
    "email": "alternate_contact",
    "url": "platform_or_website",
    "domain": "platform_or_website",
    "person_name": "operator_names",
    "company": "operator_names",
    "agency": "operator_names",
    "officer_id": "operator_names",
    "claimed_location": "claimed_location",
}


def slot_for(indicator_type: str) -> LedgerSlot | None:
    return INDICATOR_SLOT.get(indicator_type)

"""``msg.delivery`` (Module 1 -> all): what happened to an outbound request."""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, Field

from thoondil_contracts._base import WireModel

DeliveryStatus = Literal["queued", "sent", "delivered", "read", "failed", "rejected_by_guard"]


class DeliveryReceipt(WireModel):
    schema_: Literal["delivery_receipt/1"] = Field("delivery_receipt/1", alias="schema")
    request_id: str
    status: DeliveryStatus
    reason: str | None = None  # Module 1 guard reason code, e.g. engagement_not_active
    platform_error_code: str | None = None
    platform_error_text: str | None = None
    at: AwareDatetime

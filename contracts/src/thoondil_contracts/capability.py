"""``platform.capability`` (Module 1 -> Module 2): what the platform lets us send now."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, Field

from thoondil_contracts._base import WireModel


class PlatformCapability(WireModel):
    schema_: Literal["platform_capability/1"] = Field("platform_capability/1", alias="schema")
    conversation_id: str
    platform: str
    can_send_free_text: bool
    window_closes_at: AwareDatetime | None = None
    rate_budget_left: int | None = None
    template_required: bool = False
    observed_at: AwareDatetime


def free_text_allowed(cap: PlatformCapability, now: datetime) -> bool:
    """True when a free-text reply may go out at ``now`` under this capability."""
    if not cap.can_send_free_text or cap.template_required:
        return False
    return cap.window_closes_at is None or now < cap.window_closes_at

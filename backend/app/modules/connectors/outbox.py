"""The sending half of every connector: check an approved reply, send it at most
once, and report what happened on ``msg.delivery``."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime

import redis

from app.models.engagement import EngagementRepo
from app.schemas import (
    DeliveryReceipt,
    OutboundRequest,
    check_outbound_text,
    decode,
    encode,
    may_send,
    topics,
)

SENDING = "sending"


class SendFailed(Exception):
    """The platform did not take the message, or did not say whether it did."""

    def __init__(self, reason: str, detail: str | None = None) -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


class Outbox:
    """``send`` delivers one request or raises SendFailed. ``knows`` says whether
    the suspect started that conversation."""

    def __init__(self, r: redis.Redis, engagements: EngagementRepo, platform: str, *,
                 send: Callable[[OutboundRequest], None], knows: Callable[[str], bool],
                 clock: Callable[[], datetime]) -> None:
        self._r = r
        self._engagements = engagements
        self._platform = platform
        self._send = send
        self._knows = knows
        self._clock = clock

    def handle(self, stream: str, fields: Mapping) -> str:
        request = decode(fields, OutboundRequest)
        if request.platform != self._platform:
            return "ignored:other_platform"
        key = f"delivery:{self._platform}:{request.request_id}"
        earlier = self._r.get(key)
        if isinstance(earlier, bytes):
            earlier = earlier.decode()
        if earlier == SENDING:  # stopped midway: it may have gone out, so never send it again
            return self._report(key, request, "failed", "send_unconfirmed")
        if earlier:
            receipt = DeliveryReceipt.from_wire(earlier)
            self._r.xadd(topics.MSG_DELIVERY, encode(receipt))
            return f"repeat:{receipt.status}"

        refusal = self._refusal(request)
        if refusal:
            return self._report(key, request, "rejected_by_guard", refusal)
        self._r.set(key, SENDING)
        try:
            self._send(request)
        except SendFailed as exc:
            return self._report(key, request, "failed", exc.reason, exc.detail)
        return self._report(key, request, "sent")

    def _refusal(self, request: OutboundRequest) -> str | None:
        if request.policy_verdict != "send":
            return f"policy_{request.policy_verdict}"
        content = check_outbound_text(request.text)
        if content.verdict != "send":
            return content.reasons[0]
        if not self._knows(request.conversation_id):
            return "unknown_conversation"
        state = self._engagements.get_state(request.engagement_id)  # last, so it is fresh
        if state is None:
            return "unknown_engagement"
        return None if may_send(state, request.origin) else f"engagement_{state.value}"

    def _report(self, key: str, request: OutboundRequest, status: str,
                reason: str | None = None, detail: str | None = None) -> str:
        receipt = DeliveryReceipt(request_id=request.request_id, status=status, reason=reason,
                                  platform_error_text=detail, at=self._clock())
        self._r.set(key, receipt.to_wire())
        self._r.xadd(topics.MSG_DELIVERY, encode(receipt))
        return f"{status}:{reason}" if reason else status

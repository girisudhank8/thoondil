"""The website connector: shop messages in, approved replies out, evidence kept.

A stop is final for the process. An officer has to look at the page and start
the agent again; it never carries on by itself when a CAPTCHA disappears.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import redis
from playwright.sync_api import Error as PlaywrightError

from app.models.engagement import EngagementRepo, EngagementRow
from app.modules.browser_agent.guard import StopReason
from app.modules.browser_agent.shop import ChatNotFound, NotConfirmed, ShopChat, ShopStopped
from app.modules.connectors.outbox import Outbox, SendFailed
from app.schemas import (
    LINK_RE,
    NormalizedMessage,
    OutboundRequest,
    Sender,
    encode,
    sha256_hex,
    topics,
)

log = logging.getLogger(__name__)
PLATFORM = "website"


class WebsiteAgent:
    def __init__(self, r: redis.Redis, repo: EngagementRepo, engagement: EngagementRow,
                 chat: ShopChat, evidence: Path, *, clock: Callable[[], datetime]) -> None:
        self._r = r
        self._engagement = engagement
        self.chat = chat
        self._evidence = evidence
        self._clock = clock
        self._conversation: str | None = None
        self.stopped: StopReason | None = None
        self.outbox = Outbox(r, repo, PLATFORM, send=self._send,
                             knows=lambda c: c == self._conversation, clock=clock)

    def poll(self) -> None:
        """Publish shop messages not seen before."""
        if self.stopped:
            return
        try:
            chat_id, messages = self.chat.read()
        except ShopStopped as stop:
            self._stop(stop.reason)
            return
        except ChatNotFound:
            log.warning("no chat box on %s yet", self.chat.url)
            return
        self._conversation = "web_" + sha256_hex(
            f"{self._engagement.id}|{self.chat.url}|{chat_id}")[:32]
        seen = f"website:seen:{self._conversation}"
        new = [m for m in messages if not self._r.sismember(seen, m.id)]
        if not new:
            return
        page_file, page_hash = self._keep("received")
        now = self._clock()
        for m in new:
            self._r.xadd(topics.MSG_INBOUND, encode(NormalizedMessage(
                message_id="msg_web_" + sha256_hex(f"{self._conversation}|{m.id}")[:32],
                case_ref=self._engagement.case_ref, engagement_id=self._engagement.id,
                conversation_id=self._conversation, platform=PLATFORM, channel="site chat",
                account_id="visitor", platform_conversation_id=chat_id, direction="inbound",
                author_role="suspect",
                sender=Sender(platform_user_id=self.chat.url, display_name=self.chat.page.title() or None),
                platform_message_id=m.id, received_at=now, text=m.text,
                links=[found.group() for found in LINK_RE.finditer(m.text)],
                raw_ref=page_file, raw_sha256=page_hash,
            )))
            self._r.sadd(seen, m.id)  # after publishing: a crash repeats a message, never loses one
        log.info("received %d message(s)", len(new))

    def _send(self, request: OutboundRequest) -> None:
        if self.stopped:
            raise SendFailed(self.stopped)
        try:
            self.chat.send(request.text)
        except ShopStopped as stop:
            self._stop(stop.reason)
            raise SendFailed(stop.reason) from None
        except ChatNotFound:
            raise SendFailed("chat_not_found") from None
        except (NotConfirmed, PlaywrightError) as exc:
            raise SendFailed("send_unconfirmed", type(exc).__name__) from None
        try:
            self._keep("sent")
        except PlaywrightError as exc:  # the reply did go out, so still report it as sent
            log.error("no evidence kept for %s: %s", request.request_id, type(exc).__name__)

    def _stop(self, reason: StopReason) -> None:
        self.stopped = reason
        log.warning("STOPPED: %s on %s. Restart the agent after an officer has checked the page.",
                    reason, self.chat.page.url)
        self._keep(f"stop_{reason}")

    def _keep(self, action: str) -> tuple[str, str]:
        """Save the screen and the page, with their hashes. Returns the page's name and hash."""
        self._evidence.mkdir(parents=True, exist_ok=True)
        at = self._clock()
        screenshot, html = self.chat.capture()
        number = len(list(self._evidence.glob("*.png"))) + 1
        stem = f"{number:05d}_{at:%Y%m%dT%H%M%S}_{action}"
        with open(self._evidence / "manifest.jsonl", "a", encoding="utf-8") as manifest:
            for name, content in ((f"{stem}.png", screenshot), (f"{stem}.html", html.encode())):
                with open(self._evidence / name, "xb") as file:  # x: never overwrite evidence
                    file.write(content)
                digest = sha256_hex(content)
                manifest.write(json.dumps({
                    "file": name, "sha256": digest, "action": action, "at": at.isoformat(),
                    "url": self.chat.page.url, "engagement_id": self._engagement.id}) + "\n")
        return name, digest

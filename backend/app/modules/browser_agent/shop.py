"""One browser on one approved shop: open its chat, read it, type into it."""

from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

from playwright.sync_api import Playwright, Request
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from app.modules.browser_agent.guard import StopReason, origin, page_stop_reason

CHAT_BUTTON = re.compile(r"\b(chat|talk to|message us|support|help|enquir|contact)", re.I)
WAIT_MS = 5000


class ShopStopped(Exception):
    def __init__(self, reason: StopReason) -> None:
        super().__init__(reason)
        self.reason = reason


class ChatNotFound(Exception):
    """No usable chat box on the page."""


class NotConfirmed(Exception):
    """Send was pressed, but the message never showed up in the chat."""


class ShopMessage(NamedTuple):
    id: str
    text: str


class ShopChat:
    """Finds the chat by role and visible name, never by a page's CSS classes.

    shortcut: messages are read from a role=log list whose items carry
    data-message-id and data-from, as Shop C has. Hosted widgets (Shops A and B)
    need their own reader.
    """

    def __init__(self, playwright: Playwright, url: str, profile: Path, *, headless: bool) -> None:
        self.url = url
        self._origin = origin(url)
        self._left_scope = False
        # The profile keeps the shop's chat id, so a restart continues the same chat.
        # The resolver rule also covers redirects and sockets, which routing does not see.
        self._context = playwright.chromium.launch_persistent_context(
            str(profile), headless=headless, accept_downloads=False, service_workers="block",
            args=[f"--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE {urlsplit(url).hostname}"])
        self._context.set_default_timeout(WAIT_MS)
        self._context.on("request", self._watch)
        self._context.route(lambda u: not self._allowed(u), lambda route: route.abort())
        self.page = self._context.pages[0]
        self._context.on("page", lambda page: page.close())  # pop-ups are never followed

    def __enter__(self) -> ShopChat:
        self.page.goto(self.url)
        return self

    def __exit__(self, *exc: object) -> None:
        self._context.close()

    def _allowed(self, url: str) -> bool:
        return origin(url) == self._origin

    def _watch(self, request: Request) -> None:
        if request.is_navigation_request() and not self._allowed(request.url):
            self._left_scope = True

    def check(self) -> None:
        """Raise ShopStopped if the agent must not act on what is on screen now."""
        if self._left_scope or not self._allowed(self.page.url):
            raise ShopStopped("off_scope")
        reason = page_stop_reason(self.page)
        if reason:
            raise ShopStopped(reason)

    def _open_chat(self):
        box = self.page.get_by_role("textbox").filter(visible=True)
        self.check()
        if not box.count():
            opener = self.page.get_by_role("button", name=CHAT_BUTTON)
            if not opener.count():
                raise ChatNotFound
            opener.first.click()
            try:
                self.page.get_by_role("log").locator("[data-message-id]").first.wait_for()
            except PlaywrightTimeout:
                raise ChatNotFound from None
            self.check()
        return box.first

    def read(self) -> tuple[str, list[ShopMessage]]:
        """The shop's chat id and every message the shop has sent in it."""
        self._open_chat()
        chat_id, found = self.page.get_by_role("log").evaluate(
            """log => [log.dataset.chat, [...log.querySelectorAll('[data-from=shop]')]
                       .map(m => [m.dataset.messageId, m.textContent])]""")
        return chat_id, [ShopMessage(*m) for m in found]

    def send(self, text: str) -> None:
        box = self._open_chat()
        ours = self.page.get_by_role("log").locator("[data-from=visitor]")
        before = ours.count()
        try:
            box.fill(text)
            self.check()
        except PlaywrightTimeout:
            raise ChatNotFound from None
        try:
            box.press("Enter")
            ours.nth(before).wait_for()
        except PlaywrightTimeout:
            raise NotConfirmed from None

    def wait(self, ms: int) -> None:
        """Idle while the browser keeps handling its own events."""
        self.page.wait_for_timeout(ms)

    def capture(self) -> tuple[bytes, str]:
        return self.page.screenshot(full_page=True), self.page.content()

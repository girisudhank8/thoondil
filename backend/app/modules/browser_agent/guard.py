"""Hard stops, checked before every browser action. Plain code on purpose: no
model decides whether a CAPTCHA, login or payment page is safe to act on.

When unsure it stops. A page that merely loads reCAPTCHA in the background counts.
"""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlsplit

from playwright.sync_api import Frame, Page

StopReason = Literal["captcha", "login_required", "payment_step", "off_scope"]

CAPTCHA = ", ".join(
    f'{tag}[src*="{host}"]' for tag in ("iframe", "script")
    for host in ("recaptcha", "hcaptcha.com", "challenges.cloudflare.com"))
CAPTCHA_TEXT = re.compile(r"verify (that )?you are (a )?human|not a robot", re.I)
LOGIN_PATH = re.compile(r"/(log-?in|sign-?in)(/|\.|$)", re.I)
LOGIN_TEXT = re.compile(r"(sign|log) ?in to continue", re.I)
PAYMENT = ", ".join((
    'input[autocomplete^="cc-"]', 'input[name*="card" i]', 'input[name*="cvv" i]',
    'a[href^="upi:" i]',
    *(f'iframe[src*="{gateway}"]' for gateway in ("razorpay", "stripe", "payu", "paytm")),
))
PAYMENT_TEXT = re.compile(r"\b(pay now|proceed to pay|make payment|place order|checkout)\b", re.I)


def origin(url: str) -> tuple[str, str | None, int | None]:
    parts = urlsplit(url)
    return parts.scheme, parts.hostname, parts.port


def _shows_text(frame: Frame, pattern: re.Pattern[str]) -> bool:
    """Visible page text. What the suspect types in the chat is not the page asking."""
    outside_chat = frame.locator(":not([role=log], [role=log] *)")
    return frame.get_by_text(pattern).and_(outside_chat).filter(visible=True).count() > 0


def _shows_button(frame: Frame, pattern: re.Pattern[str]) -> bool:
    return any(frame.get_by_role(role, name=pattern).count() for role in ("button", "link"))


def page_stop_reason(page: Page) -> StopReason | None:
    for frame in page.frames:
        if frame.locator(CAPTCHA).count() or _shows_text(frame, CAPTCHA_TEXT):
            return "captcha"
        if (LOGIN_PATH.search(urlsplit(frame.url).path)
                or frame.locator("input[type=password]").filter(visible=True).count()
                or _shows_text(frame, LOGIN_TEXT)):
            return "login_required"
        if (frame.locator(PAYMENT).filter(visible=True).count()
                or _shows_button(frame, PAYMENT_TEXT)):
            return "payment_step"
    return None

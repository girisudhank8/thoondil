"""Regex extraction. Spans index into the original, unedited text."""
import re
from typing import NamedTuple


class Found(NamedTuple):
    type: str  # "upi_id" | "phone" | "url" | "email" | "bank_account" | "ifsc"
    value: str
    value_norm: str
    span: tuple[int, int]
    cls: str = "observed"  # "inference" when we had to decode a disguise


TLDS = "com|in|net|org|co|io|me|xyz|shop|store|online|site|top|info|biz|app|link|live|ly|gl"
URL = re.compile(
    r"(?<![\w@.-])(?:https?://[^\s<>\"']+|www\.[^\s<>\"']+|"
    rf"(?:[a-z0-9-]+\.)+(?:{TLDS})(?![\w-]|\.\w|@)(?:/[^\s<>\"']*)?)",
    re.I,
)
# A UPI handle has no dot after the @, which keeps email addresses out.
UPI = re.compile(
    r"(?<![\w.@-])[a-z0-9][a-z0-9._-]+@[a-z][a-z0-9]+(?![\w@-]|\.\w)", re.I | re.A
)
# Indian mobile numbers only.
PHONE = re.compile(
    r"(?<![\w@/+-])(?:\+91[ -]?|91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}(?![\w@]|[ -]?\d)"
)


PSPS = "okaxis|oksbi|okhdfcbank|okicici|ybl|ibl|axl|paytm|apl|upi"
# "name at okaxis", "name (at) ybl": only known handles, to limit false alarms.
HIDDEN_UPI = re.compile(
    rf"(?<![\w.@-])([a-z0-9][a-z0-9._-]+)(?: ?[\(\[]at[\)\]] ?| at )({PSPS})(?![\w@-]|\.\w)", re.I | re.A
)
# "9 8 7 6 5 4 3 2 1 0" or "9-8-7-..."
SPACED_PHONE = re.compile(r"(?<![\w@+])(?<!\d[ .-])[6-9](?:[ .-]\d){9}(?![ .-]?\d)")


def _norm_url(url: str) -> str:
    if not re.match(r"https?://", url, re.I):
        url = "http://" + url
    scheme, rest = url.split("://", 1)
    host, sep, path = re.match(r"([^/?#]*)([/?#]?)(.*)", rest, re.S).groups()
    if sep == "/" and not path:
        sep = ""
    return f"{scheme.lower()}://{host.lower()}{sep}{path}"


def extract(text: str) -> list[Found]:
    found: list[Found] = []

    def add(kind, start, value, norm, cls="observed"):
        span = (start, start + len(value))
        if not any(span[0] < f.span[1] and f.span[0] < span[1] for f in found):
            found.append(Found(kind, value, norm, span, cls))

    for m in URL.finditer(text):
        value = m.group().rstrip(".,;:!?)]}")
        add("url", m.start(), value, _norm_url(value))
    for m in re.finditer(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text):
        add("email", m.start(), m.group(), m.group().lower())
    for m in UPI.finditer(text):
        add("upi_id", m.start(), m.group(), m.group().lower())
    for m in re.finditer(r"\b[A-Z]{4}0[A-Z0-9]{6}\b", text, re.I | re.A):
        add("ifsc", m.start(), m.group(), m.group().upper())
    # Digits count as an account only when the text says so.
    # Groups must be of four, as banks print them, so "account 98765 43210" stays a phone number.
    for m in re.finditer(r"\b(?:a/c|acc(?:oun)?t|acc)(?: ?(?:no|number))?\b[ .:=-]*(?:is )?"
                         r"(\d{9,18}(?!\d)|\d{4}(?:[ -]\d{4}){1,2}[ -]\d{1,4}(?!\d|[ -]\d{1,4}(?!\d)))", text, re.I):
        add("bank_account", m.start(1), m[1], re.sub(r"\D", "", m[1]))
    for m in re.finditer(r"(?<![\w@+/.-])(\d{9,18}) is (?:my |our |the )?(?:bank |savings |current )?"
                         r"(?:a/c|acc(?:oun)?t|acc)\b(?! ?(?:manager|holder))", text, re.I):
        add("bank_account", m.start(1), m[1], m[1])
    for m in PHONE.finditer(text):
        add("phone", m.start(), m.group(), "+91" + re.sub(r"\D", "", m.group())[-10:])
    for m in HIDDEN_UPI.finditer(text):
        add("upi_id", m.start(), m.group(), f"{m[1]}@{m[2]}".lower(), "inference")
    for m in SPACED_PHONE.finditer(text):
        add("phone", m.start(), m.group(), "+91" + re.sub(r"\D", "", m.group()), "inference")
    # A WhatsApp link carries a phone number too, so it overlaps its URL on purpose.
    for m in re.finditer(r"(?<![\w.-])(?:www\.)?wa\.me/\+?(91[6-9]\d{9})(?!\d)", text, re.I):
        found.append(Found("phone", m[1], "+" + m[1], m.span(1), "observed"))
    return sorted(found, key=lambda f: f.span)

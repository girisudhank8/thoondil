"""Regex extraction. Spans index into the original, unedited text."""
import re
from typing import NamedTuple
from urllib.parse import parse_qsl, urlsplit


class Found(NamedTuple):
    type: str  # "upi_id" | "phone" | "url" | "email" | "bank_account" | "ifsc"; from a QR code also
    #            "qr_payload" | "person_name"
    value: str
    value_norm: str
    span: tuple[int, int] | None  # None: read from a QR code, not from the text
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


# How a UPI code names a bank account instead of a UPI ID.
ACCOUNT_PAYEE = re.compile(r"(\d{9,18})@([A-Z]{4}0[A-Z0-9]{6})\.ifsc\.npci", re.I | re.A)


def is_payment_code(payload: str) -> bool:
    return payload.lower().startswith("upi:") or _is_shop_code(payload)


def _is_shop_code(payload: str) -> bool:
    """BharatQR, the EMV format on shop counters."""
    return payload.startswith("000201")


def _emv(text: str) -> dict[str, str]:
    """EMV fields: a two-digit tag, a two-digit length, then the value, with nothing between fields."""
    fields = {}
    while (head := re.match(r"(\d\d)(\d\d)", text, re.A)) and len(text) >= 4 + int(head[2]):
        end = 4 + int(head[2])
        fields[head[1]], text = text[4:end], text[end:]
    return fields


def _payee(payload: str) -> tuple[str, str]:
    """Who a payment code pays, and the name it gives them."""
    if _is_shop_code(payload):
        fields = _emv(payload)
        inner = [v for tag in range(26, 52) for v in _emv(fields.get(str(tag), "")).values()]  # merchant accounts
        return next((v for v in inner if UPI.fullmatch(v)), ""), fields.get("59", "").strip()
    try:
        fields = {k.lower(): v.strip() for k, v in parse_qsl(urlsplit(payload).query)}
    except ValueError:
        return "", ""
    return fields.get("pa", ""), fields.get("pn", "")


def extract_qr(payload: str) -> list[Found]:
    """A payment code and its payee, or for any other code whatever its text gives."""
    if not is_payment_code(payload):
        return [f._replace(span=None) for f in extract(payload)]
    found = [Found("qr_payload", payload, payload, None)]
    payee, name = _payee(payload)
    if m := ACCOUNT_PAYEE.fullmatch(payee):
        found += [Found("bank_account", m[1], m[1], None), Found("ifsc", m[2], m[2].upper(), None)]
    elif UPI.fullmatch(payee):
        found.append(Found("upi_id", payee, payee.lower(), None))
    if len(found) > 1 and name:  # whoever made the code typed this name
        found.append(Found("person_name", name[:80], name[:80].lower(), None, "claim"))
    return found

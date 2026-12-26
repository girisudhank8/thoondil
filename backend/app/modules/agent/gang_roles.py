"""Who seems to do what: which accounts recruit, collect money or threaten, and which of them
belong together.

Everything here is a lead for an officer. Wording rules find the roles, so each one keeps the
messages it rests on, and an account can show several. Accounts are put together only through a
match nobody rejected, or because one sends people to the other. A shared website alone does not
join them, and real and simulated accounts are never joined.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Literal

import redis
from pydantic import BaseModel

from app.modules.agent.analysis import ALERTS
from app.modules.agent.attachments import said
from app.modules.agent.public_check import SIGNS, quote
from app.modules.agent.views import read_topic
from app.schemas import CorrelationHit, IndicatorsExtracted, MatchDecision, NormalizedMessage, slot_for, topics

Role = Literal["recruits", "collects", "threatens"]
Find = Callable[[str], "re.Match[str] | None"]

_OFFERS = re.compile(
    r"\bpart[- ]?time\b|\bwork from home\b|\b(?:job|velai)\b[^.\n]{0,30}\b(?:irukk?u|open|offer|available|venuma)\b"
    r"|(?<![-\w@.])earn\w*\b(?![-.]\w)|\b(?:talk to|message|contact) (?:our|my) \w+|\binterested\b|\bjoin (?:our|the|my|vip)\b|\bselected for\b|\boffer letter\b|\bfree (?:stock )?tips\b|\bstock group\b"
    r"|\btrading group\b|\binvest\b[^.\n]{0,20}\b(?:in|now)\b|\bloan\b[^.\n]{0,40}\b(?:approve\w*|venuma|sanction\w*)\b|\binstant loan\b"
    r"|பகுதி நேர|வேலை இருக்கு|வீட்டிலிருந்தே|சம்பாதிக்க|குழுவில் சேர", re.IGNORECASE)
_OR_ELSE = re.compile(
    r"\bfinal warning\b|\b(?:or (?:else|your|the|we|you will)|otherwise|illana|illati|pannala ?na)\b[^.\n]{0,40}\b(?:affected|blocked|cancel\w*|jail|police|penalty|case)\b"
    r"|\bif you (?:do not|don['\u2019]?t) (?:pay|send|join)\b",
    re.IGNORECASE)

# The first rule that matches a message gives the words shown to the officer.
RULES: dict[Role, tuple[Find, ...]] = {
    "recruits": (_OFFERS.search, SIGNS["earn_daily"].find, SIGNS["sure_profit"].find, SIGNS["prize"].find),
    "collects": (SIGNS["upfront_fee"].find, ALERTS["payment_demand"][0].search),
    "threatens": (SIGNS["arrest"].find, SIGNS["authority"].find, SIGNS["blackmail"].find, SIGNS["cut_off"].find, SIGNS["threat"].find,
                  ALERTS["threat"][0].search, _OR_ELSE.search),
}
_POINTS_TO = re.compile(r"(?<![\w.])@([a-z]\w{4,})\b(?!\.)|\bt\.me/(\w{5,})", re.IGNORECASE)
NAMES = {"upi_id": "UPI ID", "phone": "phone number", "bank_account": "bank account", "email": "email address", "url": "website"}


class Evidence(BaseModel):
    message_id: str
    conversation_id: str
    at: datetime
    quote: str


class Member(BaseModel):
    key: str
    account: str
    platform: str
    conversations: list[str]
    evidence: dict[Role, list[Evidence]]


class Link(BaseModel):
    a: str  # member keys
    b: str
    why: str


class Gang(BaseModel):
    """Accounts that seem to belong together, or one account on its own."""

    simulated: bool
    accounts: list[Member]
    links: list[Link]


def roles_in(text: str) -> dict[Role, str]:
    """The roles one message shows, with the words that show it."""
    found = {role: next((m for find in rules if (m := find(text))), None) for role, rules in RULES.items()}
    return {role: quote(m) for role, m in found.items() if m}


def gangs(r: redis.Redis) -> list[Gang]:
    messages = {m.message_id: m for _, m in read_topic(r, topics.MSG_INBOUND, NormalizedMessage) if m.author_role == "suspect"}
    paid_to = {i.source_message_id for _, event in read_topic(r, topics.INDICATORS_EXTRACTED, IndicatorsExtracted)
               for i in event.indicators if slot_for(i.type) == "payment_identifier"}

    members: dict[str, Member] = {}
    member_of: dict[str, str] = {}  # conversation -> member
    handles: dict[tuple[str, bool], str] = {}
    simulated: dict[str, bool] = {}
    for m in messages.values():
        key = f"{m.platform}|{m.sender.platform_user_id}|{m.simulated}"
        member = members.setdefault(key, Member(
            key=key, account=m.sender.display_name or m.sender.handle or m.sender.platform_user_id, platform=m.platform,
            conversations=[], evidence={role: [] for role in RULES}))
        if m.conversation_id not in member.conversations:
            member.conversations.append(m.conversation_id)
        member_of.setdefault(m.conversation_id, key)
        simulated[key] = m.simulated
        if m.sender.handle:
            handles[m.sender.handle.lstrip("@").lower(), m.simulated] = key
        shown = roles_in(said(m))
        if m.message_id in paid_to:
            shown.setdefault("collects", " ".join(said(m).split())[:160] or "A payment QR code")
        for role, words in shown.items():
            member.evidence[role].append(Evidence(message_id=m.message_id, conversation_id=m.conversation_id, at=m.received_at, quote=words))

    links = [*_matched(r, member_of), *_sent_on(messages.values(), member_of, handles, members)]
    links = [link for link in links if link.a != link.b and simulated[link.a] == simulated[link.b]]
    links = list({(link.a, link.b, link.why): link for link in links}.values())
    out = [Gang(simulated=simulated[keys[0]], accounts=[members[k] for k in keys], links=[link for link in links if link.a in keys])
           for keys in _joined(members, links)]
    return sorted(out, key=lambda g: (len(g.accounts), sum(len(e) for m in g.accounts for e in m.evidence.values())), reverse=True)


def _matched(r: redis.Redis, member_of: dict[str, str]) -> Iterable[Link]:
    verdicts = {d.hit_id: d.decision for _, d in read_topic(r, topics.MATCH_DECISION, MatchDecision)}
    for hit in {h.hit_id: h for _, h in read_topic(r, topics.CORRELATION_HIT, CorrelationHit)}.values():
        decision = verdicts.get(hit.hit_id, hit.decision)
        a, b = member_of.get(hit.a.conversation_id), member_of.get(hit.b.conversation_id)
        if not a or not b or decision == "rejected" or (hit.meaning == "same_service" and decision != "approved"):
            continue
        for item in hit.shared:
            yield Link(a=a, b=b, why="One repeated a detail we invented for the other" if item.type == "marked_detail"
                       else f"Same {NAMES.get(item.type, item.type.replace('_', ' '))}: {item.value}")


def _sent_on(messages: Iterable[NormalizedMessage], member_of: dict[str, str], handles: dict[tuple[str, bool], str],
             members: dict[str, Member]) -> Iterable[Link]:
    """One account tells people to message another that we also talk to."""
    for m in messages:
        for found in _POINTS_TO.finditer(said(m)):
            other = handles.get(((found[1] or found[2]).lower(), m.simulated))
            if other:
                here = member_of[m.conversation_id]
                yield Link(a=here, b=other, why=f"{members[here].account} sent people to {members[other].account}")


def _joined(members: Iterable[str], links: Iterable[Link]) -> list[list[str]]:
    group = {key: [key] for key in members}
    for link in links:
        one, other = group[link.a], group[link.b]
        if one is not other:
            one += other
            group.update(dict.fromkeys(other, one))
    return list({id(keys): keys for keys in group.values()}.values())

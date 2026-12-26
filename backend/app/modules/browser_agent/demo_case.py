"""A sample case for demonstrating the dashboard without live suspects.

Everything here is invented and published with ``simulated=True``. It goes
through the same streams and models as real traffic, over an in-memory Redis,
so nothing in it can reach a live case.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from itertools import combinations

import redis
from fastapi import FastAPI

from app.models.engagement import EngagementRow
from app.modules.agent.cli import build_dev
from app.modules.agent.runner import Runner
from app.modules.profiling.devextract import extract
from app.schemas import (
    CorrelationHit,
    DeliveryReceipt,
    DraftDecision,
    DraftOutcome,
    DraftPending,
    EngagementState,
    Indicator,
    IndicatorsExtracted,
    MatchDecision,
    NormalizedMessage,
    OutboundRequest,
    Sender,
    encode,
    sha256_hex,
    topics,
)

IST = timezone(timedelta(hours=5, minutes=30))
OFFICER = "OFC-114"

ENGAGEMENTS = [
    EngagementRow("eng_jobs", "TNCCPS/2026/0142", EngagementState.ACTIVE,
                  target="Part-time job accounts", platform="telegram"),
    EngagementRow("eng_portal", "TNCCPS/2026/0142", EngagementState.PAUSED,
                  target="Bharat Job Portal (test shop)", platform="website"),
    EngagementRow("eng_invest", "TNCCPS/2026/0157", EngagementState.ACTIVE,
                  target="Investment tip accounts", platform="telegram"),
    EngagementRow("eng_loan", "TNCCPS/2026/0163", EngagementState.TAKEN_OVER,
                  target="Instant loan account", platform="telegram"),
]

# id, engagement, account name, days ago, start (IST), turns.
# A turn is (minutes since the previous one, who, text, {type: value the suspect claims}).
# who: s = suspect, a = AI draft approved, e = edited before approval,
#      x = AI draft rejected (never sent), o = officer typed it, f = approved but not delivered
CONVERSATIONS = [
    ("tg_priya", "eng_jobs", "HR Priya", 8, "10:12", [
        (0, "s", "Hi sis, part time job iruku. Daily 500 rs earn pannalam, interested ah?",
         {"person_name": "Priya"}),
        (4, "a", "Enna job sis? Work from home ah?", {}),
        (3, "s", "Yes work from home. YouTube video like pannanum, avlo thaan", {}),
        (6, "a", "Oh ok. Entha company sis?", {}),
        (2, "s", "Bharat Digital Media, Chennai office", {"company": "Bharat Digital Media",
                                                           "claimed_location": "Chennai"}),
        (9, "x", "Send me your office address and ID proof.", {}),
        (3, "e", "Sari sis. Naan epdi join panrathu?", {}),
        (2, "s", "Registration 500 rs. Pay to quickdeals@okaxis and send screenshot", {}),
        (1450, "a", "Sis app la error varuthu. Vera number iruka?", {}),
        (5, "s", "Try again same UPI quickdeals@okaxis fast ah pannunga, 3 seat only", {}),
        (11, "a", "Ok sis, evening try panren", {}),
        (420, "s", "Payment done ah? Today last date", {}),
    ]),
    ("tg_rewards", "eng_jobs", "Rewards Desk", 6, "19:40", [
        (0, "s", "Congratulations! You are selected for Bharat Job Portal task reward Rs 2,400", {}),
        (8, "a", "Really? What should I do to get it?", {}),
        (2, "s", "Complete 3 tasks. First talk to our manager on wa.me/919876543210",
         {"company": "Bharat Job Portal"}),
        (7, "a", "I don't use WhatsApp much. Can you tell me here only?", {}),
        (3, "s", "Manager name Suresh. Call 9876543210 between 7 to 10 pm",
         {"person_name": "Suresh"}),
        (12, "a", "Ok. Is there any fee for this?", {}),
        (2, "s", "Small security deposit, refundable. Manager will explain", {}),
        (1380, "s", "Hello? Slot is closing tonight", {}),
        (15, "a", "Sorry, I was at work. How much is the deposit?", {}),
        (1, "s", "Rs 1,200 only. You get back 3,600 in one hour", {}),
    ]),
    ("web_portal", "eng_portal", "Bharat Job Portal chat", 5, "11:05", [
        (0, "s", "Welcome to Bharat Job Portal. How can I help you?", {"company": "Bharat Job Portal"}),
        (5, "a", "Hi, I saw a data entry job on your site. Is it still open?", {}),
        (1, "s", "Yes open. Salary 25,000. Work from home. What is your name?", {}),
        (6, "a", "I'm Meena. Do I need any experience?", {}),
        (2, "s", "No experience. Registration fee 750. HR manager Suresh will call you",
         {"person_name": "Suresh"}),
        (8, "a", "Where do I pay the fee?", {}),
        (1, "s", "UPI quickdeals@okaxis and after payment call 9876543210", {}),
        (10, "a", "Which office will I join after training?", {}),
        (2, "s", "Coimbatore branch. Pay today, offer letter tonight",
         {"claimed_location": "Coimbatore"}),
        (9, "f", "Can I pay after I get the letter?", {}),
    ]),
    ("tg_growfast", "eng_invest", "GrowFast Support", 4, "20:15", [
        (0, "s", "Sir, 10,000 invest pannina 7 days la 30,000 guaranteed return", {}),
        (6, "a", "Is this share market? I am new to this.", {}),
        (2, "s", "AI trading sir. SEBI approved. See growfast-earn.test for proof", {}),
        (14, "a", "Who runs this company?", {}),
        (3, "s", "GrowFast Capital. Our founder Karthik, Bengaluru",
         {"company": "GrowFast Capital", "person_name": "Karthik",
          "claimed_location": "Bengaluru"}),
        (11, "e", "Can I start with a small amount?", {}),
        (1, "s", "Minimum 2,000. Pay to quickdeals@okaxis and share reference number", {}),
        (1290, "a", "The app shows a different name for this ID. Is it correct?", {}),
        (4, "s", "Yes correct, that is our payment partner. Also support@growfast-earn.test", {}),
        (1405, "s", "Sir today bonus 20%. Shall I block your slot?", {}),
        (10, "a", "Let me ask my brother and tell you", {}),
    ]),
    ("tg_karthik", "eng_invest", "Karthik Trading Tips", 3, "21:30", [
        (0, "s", "Free stock tips daily. Join VIP group t.me/growfastvip", {"person_name": "Karthik"}),
        (9, "a", "What do I get in the VIP group?", {}),
        (3, "s", "90% accuracy calls. Register at growfast-earn.test first", {}),
        (7, "x", "Is this illegal? I will complain.", {}),
        (4, "a", "Is there a joining fee?", {}),
        (2, "s", "VIP 999 per month. Pay to karthiktips@ybl", {}),
        (1320, "a", "Can I see yesterday's tips before I join?", {}),
        (6, "s", "Only for members sir. Limited offer", {}),
    ]),
    ("tg_loan", "eng_loan", "Quick Loan Approval", 2, "09:20", [
        (0, "s", "Your loan of Rs 2,00,000 is approved. No documents needed", {}),
        (5, "a", "I didn't apply for a loan. Which bank is this?", {}),
        (2, "s", "RBI registered finance. Processing fee 1,999 to fastloan@ybl",
         {"agency": "RBI"}),
        (7, "a", "Can you deduct it from the loan amount?", {}),
        (1, "s", "Not possible. Pay in 30 minutes or your CIBIL will be affected", {}),
        (21, "o", "Please give me some time, I am at the hospital", {}),
        (3, "s", "Send Aadhaar and PAN photo now. Officer Rajan will call you",
         {"officer_id": "Officer Rajan"}),
        (13, "o", "My phone camera is not working", {}),
        (640, "s", "Final warning. Call 9123456780 today", {}),
    ]),
]
APPROVED_LINK = "tg_priya", "web_portal"  # the one match an officer has already confirmed
MEANING = {"upi_id": ("same_payee", 0.95), "phone": ("same_channel", 0.9),
           "url": ("same_service", 0.7)}
CAVEAT = {
    "same_payee": "Both accounts asked for payment to this UPI ID. It may be a hired or shared "
                  "account, so confirm the holder with the bank.",
    "same_channel": "Both accounts gave this number. Confirm the subscriber before linking people.",
    "same_service": "Both accounts pointed to this website. Many sellers can use one site.",
}


def _hash(*parts: str) -> str:
    return sha256_hex("|".join(parts))[:20]


def seed(r: redis.Redis, now: datetime) -> None:
    rows = {row.id: row for row in ENGAGEMENTS}
    entries = []  # (time, topic, model): published in time order, as live traffic would be
    found: dict[tuple[str, str], dict[str, Indicator]] = {}

    for cid, eng_id, account, days_ago, start, turns in CONVERSATIONS:
        row = rows[eng_id]
        ids = {"case_ref": row.case_ref, "conversation_id": cid}
        hour, minute = map(int, start.split(":"))
        at = (now.astimezone(IST) - timedelta(days=days_ago)).replace(
            hour=hour, minute=minute, second=0, microsecond=0)
        last_inbound = ""
        for n, (gap, who, text, claims) in enumerate(turns):
            at += timedelta(minutes=gap)
            if who == "s":
                last_inbound = f"msg_{cid}_{n}"
                msg = NormalizedMessage(
                    message_id=last_inbound, engagement_id=eng_id, platform=row.platform,
                    account_id="acct_demo", direction="inbound", author_role="suspect",
                    sender=Sender(platform_user_id=cid, display_name=account), received_at=at,
                    sent_at=at, text=text, simulated=True, **ids)
                entries.append((at, topics.MSG_INBOUND, msg))
                event = extract(msg)
                indicators = list(event.indicators) if event else []
                for typ, value in claims.items():
                    begin = text.find(value)
                    indicators.append(Indicator(
                        indicator_id="ind_demo_" + _hash(last_inbound, typ, value),
                        source_message_id=last_inbound, source_sha256=sha256_hex(text), type=typ,
                        value=value, value_norm=value.lower(), cls="claim",
                        span=(begin, begin + len(value)) if begin >= 0 else None,
                        detector="demo", valid_format=True, confidence=0.6, pass_="llm", **ids))
                if indicators:
                    entries.append((at, topics.INDICATORS_EXTRACTED, IndicatorsExtracted(
                        message_id=last_inbound, pass_="detectors", indicators=indicators, **ids)))
                for ind in indicators:
                    if ind.type in MEANING:
                        found.setdefault((ind.type, ind.value_norm), {}).setdefault(cid, ind)
                continue

            draft_id, request_id = f"drf_{cid}_{n}", f"req_{cid}_{n}"
            if who != "o":
                drafted = at - timedelta(minutes=1)
                draft_text = f"{text} Please tell." if who == "e" else text
                action = {"e": "edit", "x": "reject"}.get(who, "approve")
                entries += [
                    (drafted, topics.DRAFT_PENDING, DraftPending(
                        draft_id=draft_id, engagement_id=eng_id, in_reply_to_message_id=last_inbound,
                        text=draft_text, text_sha256=sha256_hex(draft_text), policy_verdict="send",
                        model="demo", created_at=drafted, **ids)),
                    (at, topics.DRAFT_DECISION, DraftDecision(
                        draft_id=draft_id, conversation_id=cid, action=action, officer_id=OFFICER,
                        edited_text=text if who == "e" else None, decided_at=at)),
                    (at, topics.DRAFT_OUTCOME, DraftOutcome(
                        draft_id=draft_id, conversation_id=cid, officer_id=OFFICER, at=at,
                        outcome="rejected" if who == "x" else "sent",
                        request_id=None if who == "x" else request_id)),
                ]
            if who == "x":
                continue
            entries += [
                (at, topics.MSG_OUTBOUND_REQUEST, OutboundRequest(
                    request_id=request_id, engagement_id=eng_id, platform=row.platform, text=text,
                    not_before=at, origin="human_manual" if who == "o" else "ai_approved",
                    approved_by=OFFICER, policy_verdict="send", **ids)),
                (at, topics.MSG_DELIVERY, DeliveryReceipt(
                    request_id=request_id, status="failed" if who == "f" else "sent",
                    reason="captcha" if who == "f" else None, at=at)),
            ]

    for topic_time, topic, model in sorted(entries, key=lambda e: e[0]):
        r.xadd(topic, encode(model))

    case_of = {cid: rows[eng].case_ref for cid, eng, *_ in CONVERSATIONS}
    names = {cid: account for cid, _, account, *_ in CONVERSATIONS}
    for (typ, value), by_conv in found.items():
        meaning, score = MEANING[typ]
        for a, b in combinations(sorted(by_conv), 2):
            hit_id = "hit_" + _hash(a, b, typ, value)
            r.xadd(topics.CORRELATION_HIT, encode(CorrelationHit(
                hit_id=hit_id, case_ref=case_of[a], a={"conversation_id": a, "account": names[a]},
                b={"conversation_id": b, "account": names[b]}, strength="exact", meaning=meaning,
                shared=[{"type": typ, "value": value, "specificity": score,
                         "indicator_ids": [by_conv[a].indicator_id, by_conv[b].indicator_id]}],
                score=score, caveat=CAVEAT[meaning])))
            if (a, b) == APPROVED_LINK and typ == "upi_id":
                r.xadd(topics.MATCH_DECISION, encode(MatchDecision(
                    hit_id=hit_id, decision="approved", officer_id=OFFICER,
                    note="Same UPI ID in both chats", decided_at=now)))


def build_demo() -> tuple[FastAPI, Runner, Runner]:
    """The dev app (stub drafter, stand-in extractor) with the sample case loaded.
    The runners start after the history, so they act only on new messages."""
    app, agent, extractor = build_dev(seed=False)
    for row in ENGAGEMENTS:
        app.state.repo.upsert(row)
    r = app.state.redis
    seed(r, datetime.now(timezone.utc))
    app.state.console.meta["mode"] = "demo"
    r.xgroup_create(topics.MSG_OUTBOUND_REQUEST, "agent-website", id="$")  # for demo --shop
    for stream in r.scan_iter(_type="stream"):
        for group in r.xinfo_groups(stream):
            r.xgroup_setid(stream, group["name"], "$")
    return app, agent, extractor

"""Who seems to recruit, collect money or threaten, and which accounts belong together."""

import time
from datetime import datetime, timezone

import pytest

from app.modules.agent.gang_roles import gangs, roles_in
from app.modules.browser_agent.demo_case import seed
from app.schemas import CorrelationHit, MatchDecision, Sender, topics
from factories import T0, make_indicators, make_msg, xadd


def say(r, conv, *texts, handle=None, name=None, simulated=True, user=None):
    for n, text in enumerate(texts):
        xadd(r, topics.MSG_INBOUND, make_msg(
            f"m_{conv}_{n}", text, conv, simulated=simulated,
            sender=Sender(platform_user_id=user or conv, handle=handle, display_name=name or conv)))


def match(r, a, b, meaning="same_payee", kind="upi_id", value="x@okaxis", hit_id=None):
    hit_id = hit_id or f"hit_{a}_{b}_{kind}"
    xadd(r, topics.CORRELATION_HIT, CorrelationHit(
        hit_id=hit_id, case_ref="C", a={"conversation_id": a, "account": a}, b={"conversation_id": b, "account": b},
        strength="exact", meaning=meaning, score=0.9, caveat="Lead only",
        shared=[{"type": kind, "value": value, "specificity": 0.9, "indicator_ids": []}]))
    return hit_id


def decide(r, hit_id, decision):
    xadd(r, topics.MATCH_DECISION, MatchDecision(hit_id=hit_id, decision=decision, officer_id="OFC-1", decided_at=T0))


def together(r):
    return sorted(sorted(m.account for m in g.accounts) for g in gangs(r))


@pytest.mark.parametrize("text, roles", [
    ("Part time job iruku, daily 500 earn pannalam", {"recruits"}),
    ("Join our VIP group for free stock tips", {"recruits"}),
    ("Your loan of Rs 2,00,000 is approved", {"recruits"}),
    ("வீட்டிலிருந்தே வேலை இருக்கு", {"recruits"}),
    ("Talk to our manager on wa.me/919876543210", {"recruits"}),
    ("Registration 500 rs. Pay to quickdeals@okaxis", {"collects"}),
    ("KYC கட்டணம் 100 ரூபாய் மட்டும்", {"collects"}),
    ("You will be arrested today", {"threatens"}),
    ("Pay in 30 minutes or your CIBIL will be affected", {"collects", "threatens"}),
    ("Final warning. Your account will be blocked today", {"threatens"}),
    ("Your video will be sent to all your friends", {"threatens"}),
    ("If you do not pay, the parcel goes back and you pay a penalty", {"collects", "threatens"}),
    ("Innaikku pannala na loan cancel aayidum", {"threatens"}),
    ("AI trading sir. See growfast-earn.test for proof", set()), ("Mail support@growfast-earn.test", set()),
    ("After that call 9876543210", set()), ("Why so many questions? Are you a bot or police?", set()),
    ("Hello, how are you?", set()), ("Yes, simple work only", set()), ("Salary will be paid monthly", set()),
])
def test_what_a_message_shows(text, roles):
    assert set(roles_in(text)) == roles


def test_each_role_keeps_its_messages_as_evidence(r):
    say(r, "a", "Part time job iruku, interested ah?", "Pay 500 rs registration fee", "Pay fast")
    [gang] = gangs(r)
    [member] = gang.accounts
    assert [e.message_id for e in member.evidence["recruits"]] == ["m_a_0"]
    assert [e.message_id for e in member.evidence["collects"]] == ["m_a_1", "m_a_2"]
    assert member.evidence["threatens"] == []
    assert "Part time job" in member.evidence["recruits"][0].quote


def test_giving_a_payment_id_counts_as_collecting(r):
    say(r, "a", "Use quickdeals@okaxis")
    xadd(r, topics.INDICATORS_EXTRACTED, make_indicators([("i", "upi_id", "quickdeals@okaxis")], "a", "m_a_0"))
    assert [e.quote for e in gangs(r)[0].accounts[0].evidence["collects"]] == ["Use quickdeals@okaxis"]


def test_accounts_are_joined_by_matches(r):
    for conv in "abcd":
        say(r, conv, "hello")
    match(r, "a", "b")
    match(r, "b", "c", "same_channel", "phone", "9876543210")
    assert together(r) == [["a", "b", "c"], ["d"]]
    assert [link.why for link in gangs(r)[0].links] == ["Same UPI ID: x@okaxis", "Same phone number: 9876543210"]


def test_a_rejected_match_or_a_shared_website_does_not_join(r):
    for conv in "abcd":
        say(r, conv, "hello")
    decide(r, match(r, "a", "b"), "rejected")
    site = match(r, "c", "d", "same_service", "url", "http://shop.test")
    assert together(r) == [["a"], ["b"], ["c"], ["d"]]
    decide(r, site, "approved")  # unless an officer says so
    assert together(r) == [["a"], ["b"], ["c", "d"]]


def test_sending_people_to_an_account_we_also_talk_to_joins_them(r):
    say(r, "a", "Message my senior @Kumar_Pay for payment", name="Priya")
    say(r, "b", "Hello", handle="kumar_pay", name="Kumar")
    [gang] = gangs(r)
    assert [link.why for link in gang.links] == ["Priya sent people to Kumar"]


def test_an_account_naming_itself_is_not_a_link(r):
    say(r, "a", "I am @kumar_pay, message me here", handle="@kumar_pay")
    assert gangs(r)[0].links == []


def test_real_and_simulated_accounts_are_never_joined(r):
    say(r, "a", "Message @kumar_pay for payment")
    say(r, "b", "Hello", handle="kumar_pay", simulated=False)
    match(r, "a", "b")
    assert {(g.simulated, len(g.accounts)) for g in gangs(r)} == {(True, 1), (False, 1)}


def test_one_account_in_two_chats_is_one_member(r):
    say(r, "a", "Part time job iruku", user="u1", name="Priya")
    say(r, "b", "You will be arrested", user="u1", name="Priya")
    [gang] = gangs(r)
    [member] = gang.accounts
    assert member.conversations == ["a", "b"]
    assert member.evidence["recruits"] and member.evidence["threatens"]


def test_our_own_replies_and_repeated_messages_do_not_count(r):
    say(r, "a", "Pay 500 rs fee")
    say(r, "a", "Pay 500 rs fee")  # the connector published it twice
    xadd(r, topics.MSG_INBOUND, make_msg("own", "You will be arrested", "a", author_role="investigator"))
    [member] = gangs(r)[0].accounts
    assert len(member.evidence["collects"]) == 1 and member.evidence["threatens"] == []


def test_the_demo_case(r):
    seed(r, datetime(2026, 12, 26, tzinfo=timezone.utc))
    first, *rest = gangs(r)
    assert {m.account for m in first.accounts} == {"HR Priya", "Rewards Desk", "Bharat Job Portal chat", "GrowFast Support"}
    assert sorted(m.account for g in rest for m in g.accounts) == ["Karthik Trading Tips", "Quick Loan Approval"]
    loan = next(m for g in rest for m in g.accounts if m.account == "Quick Loan Approval")
    assert loan.evidence["threatens"] and loan.evidence["collects"]


def test_a_hostile_message_does_not_hold_up_the_links_page():
    start = time.perf_counter()
    roles_in(("block" * 900)[:4096])  # the longest message Telegram allows
    assert time.perf_counter() - start < 1

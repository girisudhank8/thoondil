"""Scam to warning: what the chats teach us, as a public warning that names nobody."""

from datetime import timedelta
from typing import get_args

import pytest

from app.modules.agent.public_warnings import (
    SCAMS, TACTICS, Scope, WarningText, approve, approved_warnings, default_text, private_details, suggestions,
)
from app.modules.profiling.extract import extract
from app.schemas import Sender, topics
from app.schemas.insight import AlertKind, ScamType
from factories import T0, make_indicators, make_msg, make_photo, xadd

JOB = "Part time job, work from home. Earn 500 daily"
PAY = "Registration fee 500, pay to quickdeals@okaxis"


def say(r, *texts, conversation_id="conv_1", **kw):
    for n, text in enumerate(texts):
        xadd(r, topics.MSG_INBOUND, make_msg(f"{conversation_id}_{n}", text, conversation_id=conversation_id, **kw))


def approve_default(r, s, **kw):
    en, ta = (default_text(s.scam_type, s.tactics, lang) for lang in ("en", "ta"))
    return approve(r, Scope(scam_type=s.scam_type, simulated=s.simulated, tactics=s.tactics), en=kw.get("en", en),
                   ta=kw.get("ta", ta), officer_id="OFC-1", at=kw.get("at", T0))


def test_chats_of_one_kind_become_one_suggestion(r):
    say(r, JOB, PAY)
    say(r, JOB, "Send your OTP", conversation_id="conv_2", received_at=T0 + timedelta(hours=1))
    [s] = suggestions(r)
    assert (s.scam_type, s.conversations, s.simulated) == ("task_job", 2, True)
    assert s.last_seen == T0 + timedelta(hours=1)
    assert s.tactics == s.new_tactics == ["otp_request", "payment_demand"]


def test_real_and_simulated_chats_are_never_counted_together(r):
    say(r, JOB)
    say(r, JOB, conversation_id="conv_2", simulated=False)
    assert sorted((s.simulated, s.conversations) for s in suggestions(r)) == [(False, 1), (True, 1)]


def test_a_repeated_message_and_our_own_messages_do_not_count(r):
    say(r, JOB)
    say(r, JOB)
    say(r, "Send your OTP", author_role="investigator")
    [s] = suggestions(r)
    assert (s.conversations, s.tactics) == (1, [])


def test_a_chat_that_shows_no_scam_gives_no_suggestion(r):
    say(r, "Hello, how are you?")
    assert suggestions(r) == []


def test_a_payment_qr_code_is_a_tactic_of_its_own(r):
    say(r, JOB)
    xadd(r, topics.MSG_INBOUND, make_msg("qr", "", attachments=[make_photo("upi://pay?pa=quickdeals@okaxis")]))
    assert suggestions(r)[0].tactics == ["payment_qr", "payment_demand"]


@pytest.mark.parametrize("text", ["Are you a bot?", "are you police"])
def test_a_warning_never_shows_that_suspects_meet_a_honeypot(r, text):
    say(r, JOB, text)
    assert suggestions(r)[0].tactics == []


def test_after_approval_only_a_new_tactic_asks_for_attention(r):
    say(r, JOB, PAY)
    approve_default(r, suggestions(r)[0])
    [s] = suggestions(r)
    assert (s.tactics, s.new_tactics, s.approved) == (["payment_demand"], [], True)
    say(r, JOB, "Install anydesk", conversation_id="conv_2")
    assert suggestions(r)[0].new_tactics == ["remote_access"]


def test_suggestions_with_news_come_first(r):
    say(r, "Your loan is approved. Processing fee 1999", received_at=T0 + timedelta(days=1))
    approve_default(r, suggestions(r)[0])
    say(r, JOB, conversation_id="conv_2")
    assert [s.scam_type for s in suggestions(r)] == ["task_job", "loan_app"]


# --- the texts ---

def test_every_scam_type_and_public_tactic_has_both_languages():
    assert set(SCAMS) == set(get_args(ScamType))
    assert set(TACTICS) - {"payment_qr"} == set(get_args(AlertKind)) - {
        "marked_detail", "person_at_risk", "identity_challenge"}
    for scam in SCAMS:
        for lang in ("en", "ta"):
            text = default_text(scam, list(TACTICS), lang)
            assert text.title and all(text.lines)
            tamil = [any("\u0b80" <= ch <= "\u0bff" for ch in line) for line in (text.title, *text.lines)]
            assert all(tamil) if lang == "ta" else not any(tamil)


def test_every_default_text_can_be_approved(r):
    for scam in SCAMS:
        for lang in ("en", "ta"):
            text = default_text(scam, list(TACTICS), lang)
            assert extract("\n".join((text.title, *text.lines))) == []
            assert private_details(r, text) == []


# --- nothing from a case may reach the public ---

@pytest.mark.parametrize("leak", ["quickdeals@okaxis", "9876543210", "https://fast-loan.example", "HR Priya",
                                  "hr priya", "Bharat Digital Media", "TNCCPS/2026/0001"])
def test_details_from_a_case_are_refused(r, leak):
    say(r, JOB, sender=Sender(platform_user_id="1", display_name="HR Priya"))
    xadd(r, topics.INDICATORS_EXTRACTED, make_indicators([("i1", "company", "Bharat Digital Media", "claim")]))
    s = suggestions(r)[0]
    for lang in ("en", "ta"):
        text = default_text("task_job", [], lang)
        bad = WarningText(title=text.title, lines=[*text.lines, f"Beware of {leak}."])
        with pytest.raises(ValueError, match="(?i)" + leak.replace("/", ".")):
            approve_default(r, s, **{lang: bad})
    assert approved_warnings(r) == []


def test_an_account_named_like_an_ordinary_word_does_not_block_the_text(r):
    say(r, JOB, sender=Sender(platform_user_id="1", display_name="Job"))
    assert approve_default(r, suggestions(r)[0]).approved_by == "OFC-1"


def test_the_helpline_and_a_known_agency_may_be_named(r):
    say(r, JOB)
    xadd(r, topics.INDICATORS_EXTRACTED, make_indicators([("i1", "agency", "RBI", "claim")]))
    text = WarningText(title="RBI never calls you", lines=["Report it on 1930 or cybercrime.gov.in"])
    assert private_details(r, text) == []


def test_approved_warnings_are_listed_newest_first(r):
    say(r, JOB)
    s = suggestions(r)[0]
    first, second = approve_default(r, s), approve_default(r, s, at=T0 + timedelta(minutes=1))
    assert [w.warning_id for w in approved_warnings(r)] == [second.warning_id, first.warning_id]
    assert (first.simulated, first.scam_type, first.en) == (True, "task_job", default_text("task_job", [], "en"))


@pytest.mark.parametrize("leak", ["123456789012", "1234-5678-9012", "987-654-3210", "044-28447701", "@vip_manager01", "vip_manager01", "@someone_else"])
def test_a_number_or_handle_is_refused_however_it_is_written(r, leak):
    say(r, "message our manager @vip_manager01 account 1234 5678 9012 call 044-28447701, phone 9876543210")
    assert private_details(r, WarningText(title="Beware", lines=[f"Do not reply to {leak}."])) != []


@pytest.mark.parametrize("line", [
    "Report it at cybercrime.gov.in.", "Call 1930 at once.", "They ask for Rs 2,00,000 in 24 hours.", "Seen since 26-12-2026.",
    "Seen in 2025-2026.", "1930-ஐ அழையுங்கள்."])
def test_ordinary_numbers_and_the_report_site_are_allowed(r, line):
    assert private_details(r, WarningText(title="Beware", lines=[line])) == []


def test_an_address_that_only_starts_like_the_report_site_is_refused(r):
    assert private_details(r, WarningText(title="Beware", lines=["Go to cybercrime.gov.in.help.com"])) != []

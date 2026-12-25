"""The reply language is decided by code: a real model answered English and
Tanglish messages in Tamil script when it was only told to match the language."""

import pytest

from app.modules.agent.evals import load_scenarios
from app.modules.agent.personas import STYLE
from app.modules.agent.planner import plan_turn
from app.modules.agent.prompts import EXAMPLE_QUESTIONS, build_messages, reply_language, turn_hint
from app.schemas import SLOTS


def suspect(*texts):
    return [{"role": "suspect", "text": t, "message_id": f"m{i}"} for i, t in enumerate(texts)]


@pytest.mark.parametrize("sc", load_scenarios(), ids=lambda sc: sc.id)
def test_language_of_every_sample(sc):
    assert reply_language(suspect(*sc.turns)) == sc.id.rsplit("_", 1)[1]


def test_language_follows_their_latest_message():
    assert reply_language(suspect("வணக்கம், வேலை வேண்டுமா?", "Are you interested in this job?")) == "english"
    assert reply_language(suspect("Are you interested?", "உடனே பதில் அனுப்புங்கள்")) == "tamil"


def test_short_or_wordless_message_keeps_the_earlier_language():
    assert reply_language(suspect("Velai iruku, interested ah?", "Ok")) == "tanglish"
    assert reply_language(suspect("உடனே பதில் அனுப்புங்கள்", "??")) == "tamil"
    assert reply_language(suspect("Hello")) == "english"
    assert reply_language(suspect("500")) is None


def test_our_own_replies_do_not_set_the_language():
    turns = suspect("Are you interested in this job?") + [{"role": "ai", "text": "என்ன வேலை?", "message_id": "a"}]
    assert reply_language(turns) == "english"


def test_other_scripts_get_no_language_rule():
    assert reply_language(suspect("नमस्ते, नौकरी चाहिए?")) is None


def test_language_rule_is_the_last_thing_in_the_prompt():
    system = build_messages(suspect("Bro naan sollitharen"), "P", "H")[0]["content"]
    assert system.startswith("P\n\nH\n\n") and "Tanglish" in system.rsplit("\n\n", 1)[1]
    assert "Never use Tamil script" in system


def test_style_asks_for_one_question():
    assert "at most one question" in STYLE


@pytest.mark.parametrize("slot", SLOTS)
def test_question_examples_match_the_reply_language(slot):
    for language, examples in EXAMPLE_QUESTIONS[slot].items():
        hint = turn_hint([slot], None, language)
        assert all(e in hint for e in examples)
        for e in examples:
            assert reply_language(suspect(e)) == language, e
    assert "for example" not in turn_hint([slot])


def test_bot_question_is_sidestepped_not_denied():
    _, p = plan_turn(suspect("Are you a bot?"), SLOTS)
    assert p.action == "stay_in_character" and "Do not answer that question" in p.guidance


def test_a_person_at_risk_is_not_asked_about_the_offer():
    _, p = plan_turn(suspect("I am 15 years old, they will beat me"), SLOTS)
    assert p.action == "hand_over" and "Do not mention the job, offer or money" in p.guidance

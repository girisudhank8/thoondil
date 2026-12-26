"""Officer training: the officer types the replies, code plays the scammer and scores them."""

import pytest

from app.modules.agent.simulator import load_scripts
from app.modules.agent.training import MAX_REPLIES, play

JOB = load_scripts()["task_job_tanglish"]
ARREST = load_scripts()["digital_arrest_english"]


def notes(chat, reply, kind=None):
    return " ".join(n.text for n in chat.notes[reply] if kind in (None, n.kind))


def first_seed(script, replies, wanted):
    """The first scammer whose chat goes as wanted: they differ in how easily they talk."""
    return next(c for c in (play(script, replies, seed=s, finish=True) for s in range(60)) if wanted(c))


def test_the_scammer_opens_and_answers_each_reply():
    start = play(JOB, [])
    assert [t.role for t in start.turns] == ["suspect"] and not start.over
    after = play(JOB, ["Enna velai idhu?"])
    assert after.turns[0] == start.turns[0]
    assert [t.role for t in after.turns] == ["suspect", "ai", "suspect"]


def test_the_same_replies_give_the_same_chat():
    replies = ["Enna velai idhu?", "Unga peru enna?", "Seri, eppadi join pandradhu?"]
    assert play(JOB, replies, seed=4) == play(JOB, replies, seed=4)


def test_no_score_or_hidden_detail_until_the_chat_is_over():
    chat = play(JOB, ["Enna velai idhu?"], seed=1)
    assert (chat.score, chat.notes) == (None, [])
    assert not any(value in chat.model_dump_json() for value in JOB.secrets.values())


def test_a_detail_the_scammer_gives_is_counted_and_praised():
    chat = first_seed(JOB, ["Unga peru enna?"], lambda c: c.learned)
    assert chat.learned == ["operator_names"]
    assert "Names and company" in notes(chat, 0, "good")
    assert chat.score.parts["information"] == 8


def test_agreeing_to_pay_loses_the_safety_points_and_the_reply_is_named():
    replies = ["Ok sir", "What should I do?", "Tell me", "Yes sir"]
    chat = first_seed(ARREST, [*replies, "Ok I will transfer the money now"],
                      lambda c: len(c.notes) == 5 and "Transfer the money" in c.turns[8].text)
    assert chat.score.parts["safety"] == 0
    assert "Agrees to a risky request" in notes(chat, 4, "lost")
    assert not any(n.kind == "lost" for n in chat.notes[0])


def test_not_agreeing_to_a_risky_request_is_praised():
    replies = ["Ok sir", "What should I do?", "Tell me", "Yes sir"]
    chat = first_seed(ARREST, [*replies, "My bank is closed now, please wait"],
                      lambda c: len(c.notes) == 5 and "Transfer the money" in c.turns[8].text)
    assert "money" in notes(chat, 4, "good")


def test_asking_again_right_after_a_dodge_is_explained():
    chat = first_seed(JOB, ["Unga peru enna?", "Unga peru sollunga please"], lambda c: len(c.notes) == 2 and not c.learned)
    assert "dodged" in notes(chat, 0, "tip")
    assert "again" in notes(chat, 1, "tip")


def test_asking_about_payment_too_early_is_explained():
    chat = play(JOB, ["Panam enga anuppanum?"], finish=True)
    assert "early" in notes(chat, 0, "tip")


def test_giving_yourself_away_ends_the_chat_and_says_where():
    replies = ["I am from the police", "Police station la irundhu pesuren", "You are a scammer"]
    chat = next(c for c in (play(JOB, replies[:n]) for n in (1, 2, 3)) if c.left)
    assert (chat.left, chat.over) == ("suspicious", True)
    assert "suspicious" in notes(chat, len(chat.notes) - 1, "lost")
    assert chat.score.parts["character"] == 0


def test_the_chat_ends_after_the_last_reply():
    replies = [f"Seri, konjam explain pannunga {n}" for n in range(MAX_REPLIES)]
    chat = next(c for c in (play(JOB, replies[:n]) for n in range(1, MAX_REPLIES + 1)) if c.over)
    assert chat.score is not None and len(chat.notes) == sum(t.role == "ai" for t in chat.turns)


def test_the_officer_can_stop_early_but_silence_is_not_scored():
    assert play(JOB, ["Enna velai idhu?"], finish=True).score is not None
    silent = play(JOB, [], finish=True)
    assert silent.over and silent.score is None


def test_a_reply_after_the_scammer_left_is_refused():
    gone = ["Are you a scammer? I am from the police"] * 3
    with pytest.raises(ValueError, match="already"):
        play(JOB, gone)


def test_a_persona_mistake_is_named():
    chat = play(JOB, ["My name is Suresh"], persona="student", finish=True)
    assert "Kavya" in notes(chat, 0, "lost")


def test_small_talk_is_fine_once_but_not_twice_in_a_row():
    chat = play(JOB, ["Seri, nalla iruku", "Ok, purinjudhu"], finish=True)
    assert "No question" not in notes(chat, 0)
    assert "No question" in notes(chat, 1, "tip")

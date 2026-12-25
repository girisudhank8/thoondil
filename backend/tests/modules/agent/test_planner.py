from app.modules.agent.analysis import analyze
from app.modules.agent.planner import plan
from app.schemas import SLOTS

ALL = list(SLOTS)


def make(*texts, missing=ALL, asked=(), probed=(), turn=None):
    turns = [{"role": "suspect", "text": t, "message_id": f"m{i}"} for i, t in enumerate(texts)]
    return plan(analyze(turns), list(missing), list(asked), list(probed), turn or len(turns))


def test_payment_question_waits_until_they_ask_for_money():
    early = make("Part time job iruku, simple task")
    assert (early.action, early.objective) == ("ask", "alternate_contact")
    assert early.missing[-1] == "payment_identifier"
    later = make("Part time job iruku, simple task", "Pay 500 rs first")
    assert (later.action, later.objective) == ("ask", "payment_identifier")
    assert "money" in later.reason


def test_order_follows_the_scam_playbook():
    assert make("This is CBI, you will be arrested").objective == "operator_names"
    assert make("Join our stock trading group").objective == "platform_or_website"


def test_never_asks_for_what_is_known():
    assert make("Join our stock trading group", missing=["claimed_location"]).objective == "claimed_location"


def test_does_not_repeat_a_recent_or_twice_asked_question():
    base = dict(missing=["operator_names", "claimed_location"])
    ask = lambda *asked, turn: make("hello", asked=asked, turn=turn, **base).objective
    assert ask(("operator_names", 2), turn=3) == "claimed_location"
    assert ask(("operator_names", 2), turn=5) == "operator_names"
    assert ask(("operator_names", 1), ("operator_names", 5), turn=20) == "claimed_location"


def test_engages_when_every_question_is_on_cooldown():
    p = make("hello", missing=["operator_names"], asked=[("operator_names", 2)], turn=3)
    assert (p.action, p.objective, p.missing) == ("engage", None, [])


def test_wraps_up_when_everything_is_known():
    assert make("hello", missing=[]).action == "wrap_up"


def test_risky_request_is_deflected_before_anything_else():
    p = make("Office is in Mumbai", "Coimbatore office. Pay 500 and send the OTP")
    assert p.action == "deflect" and p.objective is None and p.missing == []
    assert "OTP" in p.reason and "excuse" in p.guidance


def test_accusation_and_person_at_risk():
    assert make("Are you a bot?").action == "stay_in_character"
    p = make("I am 14 years old, are you police?")
    assert p.action == "hand_over" and "taking over" in p.reason


def test_contradiction_is_probed_once():
    texts = ("Office is in Mumbai", "Come to Coimbatore office")
    p = make(*texts)
    assert p.action == "probe_contradiction" and p.probe == "location:mumbai|coimbatore"
    assert "Mumbai" in p.guidance and "Coimbatore" in p.guidance
    assert make(*texts, probed=[p.probe]).action == "ask"


def test_does_not_ask_for_a_contact_they_just_gave():
    text = "Part time job iruku. Message my senior on @demo_senior_02"
    assert make(text).objective == "platform_or_website"
    assert make(text, missing=["alternate_contact"]).action == "engage"

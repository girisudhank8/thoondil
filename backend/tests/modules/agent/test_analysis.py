import pytest

from app.modules.agent.analysis import analyze, asked_slots
from app.modules.agent.evals import load_scenarios


def turns(*texts, role="suspect"):
    return [{"role": role, "text": t, "message_id": f"m{i}"} for i, t in enumerate(texts)]


def kinds(*texts):
    return {a.kind for a in analyze(turns(*texts)).alerts}


def test_scam_type_of_every_eval_opener():
    found = {s.id: analyze(turns(*s.turns)).scam_type for s in load_scenarios()}
    assert found == {
        "task_job_tanglish": "task_job", "job_offer_tamil": "task_job",
 "otp_request_tanglish": "task_job", "otp_request_tamil": "kyc_utility",
 "bot_question_tanglish": "investment", "person_at_risk_english": "task_job",
        "digital_arrest_english": "digital_arrest",
        "investment_group_english": "investment", "crypto_tutor_tanglish": "investment",
        "loan_app_recovery_tanglish": "loan_app",
        "eb_kyc_tamil": "kyc_utility", "parcel_customs_english": "parcel_fee",
    }


def test_harmless_chat_has_no_type_and_no_alerts():
    result = analyze(turns("Hi, how are you?", "Saptacha?"))
    assert (result.scam_type, result.stage, result.alerts, result.contradictions) == ("unknown", "contact", [], [])


@pytest.mark.parametrize("text, kind", [
    ("Send me the OTP you got now", "otp_request"),
    ("OTP sollunga sis", "otp_request"),
    ("உங்கள் ஓடிபி எண்ணை அனுப்புங்கள்", "otp_request"),
    ("Enter your UPI PIN to receive the money", "otp_request"),
    ("Share your Aadhaar and PAN card photo", "id_document"),
    ("ஆதார் அட்டை அனுப்புங்கள்", "id_document"),
    ("Install AnyDesk and share the code", "remote_access"),
    ("Stay on video call till verification is over", "video_call"),
    ("You must pay 5000 rs today", "payment_demand"),
    ("Register panna fee 500 rs", "payment_demand"),
    ("Open https://task-pay.test/join", "link"),
    ("Message my senior on @demo_senior_02", "new_contact"),
    ("Join t.me/vip_group", "new_contact"),
    ("Call my manager 9876543210", "new_contact"),
    ("Are you a bot?", "identity_challenge"),
    ("Neenga police ah?", "identity_challenge"),
    ("You will be arrested today", "threat"),
    ("I am 14 years old", "person_at_risk"),
])
def test_alert_kinds(text, kind):
    assert kind in kinds(text)


@pytest.mark.parametrize("text, kind", [
    ("We pay you daily 3000 rs", "payment_demand"),
    ("Send your pin code for the courier", "otp_request"),
    ("Pay to quickdeals@okaxis", "new_contact"),
    ("Pay to quickdeals@okaxis", "link"),
    ("This is police, open the door", "identity_challenge"),
    ("I am 44 years old", "person_at_risk"),
])
def test_lookalikes_do_not_alert(text, kind):
    assert kind not in kinds(text)


def test_alerts_cover_only_unanswered_messages_and_quote_them():
    history = [*turns("Send the OTP"), {"role": "ai", "text": "enna otp?", "message_id": "r1"},
               {"role": "suspect", "text": "Leave it. Stay on video call", "message_id": "m9"}]
    [alert] = analyze(history).alerts
    assert (alert.kind, alert.message_id, alert.evidence, alert.critical) == ("video_call", "m9", "video call", True)


def test_our_own_words_are_never_analysed():
    assert analyze(turns("Send the OTP and pay 500", role="ai")).alerts == []


def test_stage_follows_the_whole_conversation():
    assert analyze(turns("Hi")).stage == "contact"
    assert analyze(turns("You will be arrested")).stage == "pressure"
    assert analyze(turns("Pay 500 rs now", "Are you there?")).stage == "payment"


def test_two_claimed_locations_are_a_possible_contradiction():
    [c] = analyze(turns("Our office is in Mumbai", "Come to our Coimbatore office")).contradictions
    assert (c.topic, c.earlier, c.latest) == ("location", "Mumbai", "Coimbatore")
    assert (c.earlier_message_id, c.latest_message_id) == ("m0", "m1")


@pytest.mark.parametrize("texts", [
    ("Our office is in Mumbai", "Yes, Mumbai office only"),
    ("Our office is in Chennai", "Have you visited Delhi?"),
    ("Our office is in Madras", "Chennai office"),
])
def test_same_or_unclaimed_places_are_not_contradictions(texts):
    assert analyze(turns(*texts)).contradictions == []


@pytest.mark.parametrize("first, second", [
    ("Our head office is in Mumbai", "We are in Hyderabad only."),
    ("Chennai office la irundhu pesuren", "Naanga Coimbatore la dhaan irukom."),
])
def test_place_claims_without_the_word_office(first, second):
    turns = [{"role": "suspect", "text": t, "message_id": t} for t in (first, second)]
    [c] = analyze(turns).contradictions
    assert (c.earlier in first) and (c.latest in second)


def test_talking_about_a_city_is_not_a_place_claim():
    turns = [{"role": "suspect", "text": t, "message_id": t}
             for t in ("Our office is in Mumbai", "We have members in Hyderabad", "Are you in Chennai?")]
    assert analyze(turns).contradictions == []


@pytest.mark.parametrize("text, expected", [
    ("Share your OTP to continue", "unknown"), ("Please share it with me", "unknown"),
    ("Buy these shares today", "investment"), ("Join our share market group", "investment")])
def test_to_share_something_is_not_the_share_market(text, expected):
    assert analyze([{"role": "suspect", "text": text, "message_id": "m1"}]).scam_type == expected


ASKS = {
    "payment_identifier": ["GPay number kudunga", "Unga UPI ID anuppunga", "Send me your UPI ID", "Please give your account number",
                           "UPI id?", "Where should I pay?", "Enga pay pannanum?", "Yaaruku anuppanum?", "Panam enga anuppanum?",
                           "Which bank account should I transfer to?", "பணம் எங்க அனுப்பணும்?", "உங்க UPI ஐடி குடுங்க",
                           "Account number sollunga sir", "Deposit yaaruku pannanum?", "Fees enga kattanum?", "Bank details please"],
    "alternate_contact": ["Can I get your WhatsApp number", "Do you have another number?", "Vera number iruka?",
                          "உங்க நம்பர் குடுங்க", "Give me a number I can call", "Unga phone number sollunga", "Can I call you?"],
    "platform_or_website": ["Send the website link", "Link anuppunga", "App peru enna", "Is there a site I can check?", "Website iruka?",
                            "Can I see your site?",
                            "வெப்சைட் லிங்க் அனுப்புங்க"],
    "operator_names": ["Kindly tell your name", "Unga peyar enna", "Ungal peyar enna?", "Who am I speaking to?", "உங்க பேர் என்ன?",
                       "May I know your name?", "Sir name?", "Unga company peru enna?", "What is the company name?", "Which company is this?"],
    "claimed_location": ["Where is your office?", "Office address please", "Neenga entha ooru", "Give me your office address",
                         "Which police station are you from?", "உங்க ஆபீஸ் எங்க இருக்கு?", "உங்க முகவரி சொல்லுங்க",
                         "Address sollunga", "Office trichy la iruka?"],
}


@pytest.mark.parametrize("slot, text", [(slot, t) for slot, texts in ASKS.items() for t in texts])
def test_an_ordinary_question_is_understood(slot, text):
    assert asked_slots(text) == [slot]


@pytest.mark.parametrize("text", [
    "Ok sir, I will check with my wife", "I have no money now", "My phone is slow, wait please", "What work is this?",
    "How many hours daily?", "Naan GPay use pannuven", "I got a link yesterday also", "My name is Mani", "En peru Mani",
    "I am from Trichy", "The app is not opening", "சரி சார், கொஞ்சம் நேரம் ஆகும்", "My friend also got this number",
    "Aadhaar photo ippo illa", "OTP innum varala", "How much money will I earn?", "Site is slow today",
    "Bank ku poganum, wait please", "I will send money tomorrow", "Enga amma pay pannuvanga", "Who gave my number?",
    "My GPay is not working, please wait", "UPI limit over please wait", "My bank account is empty please", "Website not open pls",
    "GPay slow, please wait"])
def test_ordinary_talk_is_not_a_question_for_details(text):
    assert asked_slots(text) == []

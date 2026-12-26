"""The public "Is this a scam?" check. The samples are ours, so they show the rules do
what we meant, not how often they are right on real messages."""

import time

import pytest

from app.modules.agent.public_check import SIGNS, check_message
from app.modules.agent.simulator import load_scripts

SCAMS = {
    "job": "Part time job from home. Daily 3000 earn. Registration fee 500, pay to quickdeals@okaxis",
    "job_tanglish": "Part time velai iruku. Register panna 500 rs deposit pannunga",
    "otp": "Dear customer, tell me the OTP to get your refund",
    "otp_tamil": "உங்களுக்கு வந்த ஓடிபி எண்ணை சொல்லுங்க",
    "arrest": "This is CBI. A warrant is issued in your name. You will be arrested today",
    "invest": "Invest 10,000 and get 30,000 in 7 days. Guaranteed return",
    "kyc": "Your SIM will be blocked today. Update KYC now, call 9876543210",
    "power": "Electricity power will be disconnected tonight at 9.30 pm. Call officer 9876543210",
    "parcel": "Your parcel is held. Pay the delivery fee of Rs 49 at http://parcel-help.example",
    "loan": "Loan approved without documents. Pay processing fee 1999 first",
    "remote": "Install AnyDesk so our bank officer can fix your account",
    "lottery": "Congratulations! You won Rs 25 lakh in KBC lottery. Send your bank details to claim. Call 9876543210",
    "new_number": "Hi mom, this is my new number. My phone broke. Please send 5000 to this UPI urgently rahul@ybl",
    "receive_qr": "Scan this QR code to receive your cashback of 2000",
    "refund": "Income tax refund of Rs 15,490 approved. Verify account at http://it-refund.example",
    "blackmail": "Your video will be sent to all your friends. Pay 10000 now",
    "whatsapp_code": "Your WhatsApp will expire. Forward the 6 digit code you got to continue",
    "earn_daily": "Work with Amazon! Like products and earn 2000 to 8000 per day. Message on t.me/amzjobs11",
    "authority": "I am from the RBI. Unga account la irundhu money laundering nadandhuchu. Video call la vaanga",
    "crypto": "Buy crypto with our expert, 100% profit in 3 days, join group now",
    "army_qr": "Army officer here. I want to buy your sofa. I will send QR, scan and enter pin, money will come",
    "apk": "Traffic challan of Rs 1000 pending. Install the APK file to pay",
    "reply_password": "We noticed a login from Delhi. If not you, reply with your password to secure account",
    "custody": "Your son is in our custody in a drugs case. Transfer 2 lakh to settle",
    "job_tamil": "வீட்டிலிருந்தே வேலை. தினமும் 5000 சம்பாதிக்கலாம். பதிவுக் கட்டணம் 500",
    "otp_and_a_code": "Send me the OTP you just got. Ref code 48213",
    "otp_and_a_code_2": "Use code 5678 to register. Then share the OTP you received",
    "otp_and_a_code_3": "Send me the OTP you got, ref code 48213",
    "otp_or_else": "If you do not share the OTP your account is closed",
    "otp_secret": "Do not tell anyone, send me the OTP",
    "upi_pin": "Enter amount and share your UPI PIN with me",
    "power_tamil": "உங்கள் மின் இணைப்பு இன்று இரவு துண்டிக்கப்படும். உடனே 9876543210 அழைக்கவும்",
}
GENUINE = {
    "otp_notice": "482913 is your OTP for login. Valid for 10 minutes. Do not share it with anyone.",
    "otp_notice_2": "Use OTP 482913 to pay Rs 500 at a shop. Never share your OTP. Our bank will not ask for it.",
    "debit": "Rs 500.00 debited from A/c XX1234 on 26-12-26. Not you? Call 18001234",
    "password": "Your password was changed on 26 Dec. If this was not you, visit the branch.",
    "bill": "Your electricity bill of Rs 850 is due on 05 Jan. Pay at the office or on our app.",
    "emi": "Your loan EMI of Rs 5000 is due on 5 Jan. Please keep enough balance.",
    "friend": "Can you pay me back 200 for lunch?",
    "delivery": "Your package was delivered today at 4 pm. Thank you.",
    "gas_otp": "Gas cylinder booking confirmed. OTP 4821 delivery person ku sollunga",
    "food_otp": "Your Swiggy OTP is 4821. Share it with the delivery partner.",
    "tracking": "Your Amazon order has shipped. Track at amazon.in/track",
    "meeting": "Meeting moved to 4 pm. Join on Google Meet: meet.google.com/abc",
    "card_bill": "HDFC Bank: Your credit card bill of Rs 3200 is due on 3 Jan. Pay on the app to avoid late fees.",
    "aadhaar_used": "Your Aadhaar was used for authentication at Airtel store on 26 Dec.",
    "interview": "Interview on Monday 10 am for the accounts job at our Coimbatore office. Bring your resume.",
    "school": "School fees for term 3 must be paid before 10 Jan at the school office.",
    "tamil": "அம்மா, நான் வீட்டுக்கு வர லேட் ஆகும்",
    "shopping": "I need to go shopping tomorrow",
    "opinion": "Please share your opinion about the movie",
    "helping": "Thanks for helping, send me the photos",
    "pin_code": "Please send your address with pin code",
    "bank_advice": "Please do not disclose or share your OTP with anyone. - SBI",
    "bank_advice_2": "Bank staff will never ask you to share your OTP",
    "bank_advice_3": "We will never call you and ask you to share your bank account details or PIN",
    "bank_advice_tamil": "ஓடிபி எண்ணை யாரிடமும் சொல்லாதீர்கள்",
    "bank_advice_tanglish": "OTP yaarukum anuppa vendam",
    "parcel_otp": "Your parcel OTP is 4821. Share this OTP with the delivery agent.",
}


@pytest.mark.parametrize("text", SCAMS.values(), ids=SCAMS)
def test_a_typical_scam_message_is_dangerous(text):
    assert check_message(text).verdict == "danger"


@pytest.mark.parametrize("text", GENUINE.values(), ids=GENUINE)
def test_an_ordinary_message_is_never_called_a_scam(text):
    assert check_message(text).verdict != "danger"


@pytest.mark.parametrize("script", load_scripts().values(), ids=lambda s: s.id)
def test_every_practice_scam_is_recognised(script):
    result = check_message("\n".join([script.opener[0], *script.pitch]))
    assert result.verdict == "danger"
    assert result.scam_type == script.scam_type


def test_signs_quote_the_message_and_advise_in_both_languages():
    result = check_message(SCAMS["otp"])
    sign = next(s for s in result.signs if s.kind == "otp_request")
    assert sign.quote in SCAMS["otp"] and "OTP" in sign.quote
    assert "OTP" in result.advice.en[0]
    assert any("\u0b80" <= ch <= "\u0bff" for ch in sign.ta + result.advice.ta[0])


def test_a_message_carrying_a_code_is_not_a_request_for_it():
    result = check_message(GENUINE["otp_notice"])
    assert [s.kind for s in result.signs] == ["code_inside"]


def test_nothing_found_is_not_called_safe():
    result = check_message("Hello, how are you?")
    assert (result.verdict, result.signs) == ("unsure", [])
    assert result.advice.en  # what to watch for all the same


@pytest.mark.parametrize("text", ["Rs 5000 was sent to you by mistake. Please return it to 9876543210 on GPay",
                                  "I am stuck at the airport. Send me a gift card"])
def test_other_known_tricks_are_at_least_a_warning(text):
    assert check_message(text).verdict in ("danger", "careful")


def test_someone_at_risk_gets_the_emergency_numbers_first():
    result = check_message("Pay or I will tell everyone. I want to end my life")
    assert "112" in result.advice.en[0] and "14416" in result.advice.en[0]
    assert "112" in result.advice.ta[0]


def test_every_sign_has_both_languages():
    for sign in SIGNS.values():
        for en, ta in (sign.label, sign.advice):
            assert en and any("\u0b80" <= ch <= "\u0bff" for ch in ta)


@pytest.mark.parametrize("text", ["a." * 1500, "send " * 600, "loan " * 600, "9" * 3000, "@a" * 1500, "otp" + " x" * 1490,
                                  "block" * 600, "disconnect" * 300, "முடக்க" * 500, "do not share " * 230, "otp send " * 330])
def test_hostile_text_is_answered_quickly(text):
    start = time.perf_counter()
    check_message(text)
    assert time.perf_counter() - start < 1

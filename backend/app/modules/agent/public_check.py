"""Is this a scam? A check of one pasted message, for the public.

It knows only the text it is given. It never looks at case data and never says whether an ID or
number is known to the police: a scammer could use such an answer to test their own. The text is
not stored or sent to a model.

The rules add up warning signs, so the answer can be wrong either way. It never says "safe".
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from typing import Literal, NamedTuple

from pydantic import BaseModel

from app.modules.agent.analysis import ALERTS, analyze
from app.modules.agent.public_warnings import FOOTER, SCAMS, TACTICS
from app.schemas.insight import ScamType

Verdict = Literal["danger", "careful", "unsure"]
Pair = tuple[str, str]  # English, Tamil
DANGER, CAREFUL = 4, 2


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


# whole words: "pin" is also in "shopping", and a PIN code is part of an address
_SECRET = (r"(?:\b(?:otp\w{0,4}|one[- ]time password|verification code|\d[- ]digit (?:code|number)|(?:(?:upi|atm|card|m)[ -]?)?pins?(?! ?code)"
           r"|cvv|passwords?)\b|ஓடிபி|கடவுச்சொல்)")
_GIVE = (r"(?:\b(?:send|reply with|tell|share|give|forward|provide|need|anupp?\w{0,12}|soll?[ua]\w{0,12}|kudu\w{0,12})\b"
         r"|சொல்ல\w*|சொல்லு\w*|அனுப்பு?\w*|கொடு\w*)")
_ASKS_SECRET = _rx(rf"(?P<give>{_GIVE})[^.\n]{{0,40}}?{_SECRET}|{_SECRET}[^.\n]{{0,40}}?(?P<give2>{_GIVE})")
# "Never ask you to share", "do not disclose or share": only words that carry the "not" on to the verb may come between.
_TOLD_NOT_TO = _rx(r"(?P<no>\b(?:not|dont|never|cannot|nobody|no one|no bank)\b|n['’]t\b)"
                   r"(?: (?:ever|please|asks?|asking|requests?|call|contact|message|and(?= ask)|you|to|or|for|your|the|this|it|otp|pin|cvv|password)\b"
                   r"| (?:disclose|reveal|share|send|give|tell|provide|forward|enter|write|post|type)\b,?){0,10} $")
_IF_NOT = _rx(r"\bif (?:you|u)(?: do| did| can)? ?$")  # "if you do not send it" is a threat
_REFUSED_AFTER = _rx(r"\S*(?:ாதீ|ாதே|ாதிங்|a(?:th|dh)(?:ee|i|e))|\S*(?: \S+)? (?:வேண்டாம்|கூடாது|vendaa?m|venaa?m|kooda\w*|panna(?:th|dh)\w*)")
# A sender who writes the code already knows it, so the message is not asking for it.
_HAS_CODE = _rx(r"\b\d{4,8} (?:is|as)\b[^.\n]{0,30}\b(?:otp|code|password)\b"
                r"|\b(?:otp|(?<!qr )code)\b(?: (?:for|to)\b[^.\n]{0,30}?)?(?: is|:| -)? ?\d{4,8}\b")
_UPFRONT = _rx(r"\b(?:registration|register|processing|joining|security|clearance|customs|activation|delivery|refundable"
               r"|handling|verification|training)\b[^.\n]{0,20}\b(?:fees?|charges?|deposit|amount|rs|rupees|\d{2,6})\b"
               r"|\bdeposit (?:now|pannu\w*)|\btransfer the money\b"
               r"|(?:பதிவு|செயலாக்க|KYC)\S* கட்டண|முன்பணம்")
_BIG_PROFIT = r"\b\d{2,4} ?% (?:\w+ )?(?:profit|returns?)\b[^.\n]{0,30}\b(?:days?|weeks?|month|daily|sure)\b"
_SURE_PROFIT = _rx(r"\bguarante\w+\b[^.\n]{0,30}\b(?:returns?|profits?|income)\b|\b(?:returns?|profits?|income)\b[^.\n]{0,30}\bguarante\w+"
                   rf"|{_BIG_PROFIT}"
                   r"|\bsure profits?\b|\bdouble (?:your money|returns?)\b|லாபம்[^.\n]{0,20}உறுதி|உறுதி\S*[^.\n]{0,20}லாபம்")
_EARN_DAILY = _rx(r"\bearn\w*\b[^.\n]{0,40}\b(?:per day|a day|daily|per task|every day)\b|\bdaily\b[^.\n]{0,25}\bearn\w*\b"
                  r"|தினமும்[^.\n]{0,30}சம்பாதி")
_AUTHORITY = _rx(r"\b(?:cbi|rbi|police|cyber ?(?:cell|crime)|customs|trai|narcotics|enforcement directorate|income tax)\b"
                 r"[^\n]{0,150}\b(?:money laundering|illegal|drugs|your (?:name|number|aadhaa?r) (?:is|was) (?:used|linked)|case (?:is )?filed|fir)\b")
_APK = _rx(r"\b(?:install|download|open)\b[^.\n]{0,40}\bapk\b|\.apk\b")
# the endings are limited because "blockblockblock..." took seconds to check
_CUT = r"(?:block\w{0,12}|disconnect\w{0,12}|suspend\w{0,12}|deactivat\w{0,12}|power cut|முடக்க\S{0,12}|துண்டிக்க\S{0,12})"
_NOW = r"(?:today|tonight|immediately|now|within|24 hours|இன்றே|இன்னைக்கு|உடனே|இல்லனா)"
_CUT_OFF = _rx(rf"{_CUT}[^.\n]{{0,60}}{_NOW}|{_NOW}[^.\n]{{0,60}}{_CUT}")
_HURRY = _rx(r"\b(?:today|tonight) (?:only|last)\b|\blast (?:chance|date|day|warning)\b|\bfinal warning\b|\burgent\w*|\bwithin \d+ (?:min|hour)\w*"
             r"|\bseats? (?:are |is )?(?:closing|only)\b|\bimmediately\b|\budane\b|உடனே|சீக்கிரம்")
_PRIZE = _rx(r"\byou(?:'ve| have)? won\b|\b(?:lottery|lucky draw|jackpot|prize|kbc)\b|பரிசு|லாட்டரி")
_BANK_DETAILS = _rx(rf"(?P<give>{_GIVE})[^.\n]{{0,30}}\b(?:bank|account|card) (?:details|number)\b")
_AT_THE_DOOR = _rx(r"\b(?:delivery|driver|rider|courier|technician)\b")
_VERIFY = _rx(r"\b(?:verify|update|confirm|re-?activate)\b[^.\n]{0,20}\b(?:accounts?|kyc|pan|card|details)\b|KYC புதுப்பி")
_SCAN_TO_RECEIVE = _rx(r"\b(?:scan|(?:enter|put|type) (?:your |the )?(?:upi )?pin)\b[^\n]{0,60}\b(?:receive|get|claim|cashback|refund|credited|win)\b"
                       r"|\b(?:receive|get|claim|cashback|refund)\b[^\n]{0,40}\b(?:scan|enter (?:your |the )?(?:upi )?pin)\b")
_NEW_NUMBER = _rx(r"\b(?:new|temporary|friend'?s) (?:number|phone)\b[^\n]{0,150}\b(?:send|transfer|pay|money|urgent\w*)\b")
_BLACKMAIL = _rx(r"\b(?:videos?|photos?|pictures?)\b[^\n]{0,60}\b(?:viral|leak\w*|(?:sent?|share\w*|show\w*|post\w*) (?:it |them )?(?:to|with) (?:all |every)?"
                 r"[^\n]{0,15}(?:friends|family|contacts|everyone|relatives))\b")
_MISTAKE = _rx(r"\b(?:sent|credited|transferred)\b[^\n]{0,40}\b(?:by mistake|wrongly|accidentally)\b|\bby mistake\b[^\n]{0,40}\b(?:sent|return|send back)\b")
_UPI = _rx(r"(?<![\w.])[\w.-]{2,50}@[a-z]{3,20}\b(?!\.)")


class SignRule(NamedTuple):
    weight: int
    find: Callable[[str], re.Match[str] | None]
    label: Pair
    advice: Pair


def _alert(kind: str) -> Callable[[str], re.Match[str] | None]:
    rx = ALERTS[kind][0]

    def find(text: str) -> re.Match[str] | None:
        # the domain of an email address is not a link
        return next((m for m in rx.finditer(text) if kind != "link" or text[max(0, m.start() - 1)] != "@"), None)

    return find


def _requests(rx: re.Pattern[str], text: str) -> Iterator[re.Match[str]]:
    """Where the text asks for something, leaving out "never share your OTP" and the like."""
    at = 0
    while m := rx.search(text, at):
        start, at = m.span(m.lastgroup)
        no = _TOLD_NOT_TO.search(text, max(0, start - 100), start)
        if not (no and not _IF_NOT.search(text, 0, no.start()) or _REFUSED_AFTER.match(text, start)):
            yield m


def _asks_secret(text: str) -> re.Match[str] | None:
    codes = [c.span() for c in _HAS_CODE.finditer(text)]
    for m in _requests(_ASKS_SECRET, text):
        if any(start < m.end() and m.start() < end for start, end in codes):
            continue  # the code is in the message, so they are not asking for it
        if codes and _AT_THE_DOOR.search(re.split(r"[.\n]", text[m.start():], maxsplit=1)[0]):
            continue  # "Your OTP is 4821. Share this OTP with the delivery agent"
        return m
    return None


# Most serious first; that is also the order of the advice.
SIGNS: dict[str, SignRule] = {
    "otp_request": SignRule(4, _asks_secret,
                            ("Asks for an OTP, PIN or password", "OTP, PIN அல்லது பாஸ்வேர்டு கேட்கிறார்கள்"), TACTICS["otp_request"]),
    "remote_access": SignRule(4, _alert("remote_access"),
                              ("Asks for an app that can see your screen", "உங்கள் திரையைப் பார்க்க உதவும் ஆப்பை நிறுவச் சொல்கிறார்கள்"),
                              TACTICS["remote_access"]),
    "scan_to_receive": SignRule(4, _SCAN_TO_RECEIVE.search,
                                ("Says you must scan or enter a PIN to receive money", "பணம் பெற ஸ்கேன் செய்யவோ PIN போடவோ சொல்கிறார்கள்"),
                                TACTICS["payment_qr"]),
    "blackmail": SignRule(3, _BLACKMAIL.search,
                          ("Threatens to share photos or videos", "படம் அல்லது வீடியோவைப் பரப்புவதாக மிரட்டுகிறார்கள்"),
                          ("Do not pay. They usually ask again. Save the messages and call 1930. This is not your fault.",
                           "பணம் கொடுக்காதீர்கள். கொடுத்தால் மீண்டும் கேட்பார்கள். மெசேஜ்களைச் சேமித்து 1930-ஐ அழையுங்கள். இது உங்கள் தவறு அல்ல.")),
    "arrest": SignRule(3, _rx(r"\b(?:arrest\w*|warrant|jail|(?:our|police) custody)\b|கைது").search,
                       ("Threatens arrest", "கைது செய்வதாக மிரட்டுகிறார்கள்"), TACTICS["threat"]),
    "authority": SignRule(3, _AUTHORITY.search,
                          ("Says an authority found a crime in your name", "உங்கள் பெயரில் குற்றம் நடந்ததாக அதிகாரி போல் சொல்கிறார்கள்"),
                          ("Real officers do not settle a case over chat or a call. End it and ask at your local police station.",
                           "உண்மையான அதிகாரிகள் சாட் அல்லது காலில் வழக்கை முடிக்க மாட்டார்கள். துண்டித்துவிட்டு, உங்கள் பகுதி காவல் நிலையத்தில் கேளுங்கள்.")),
    "apk": SignRule(4, _APK.search, ("Asks you to install an app file", "ஆப் கோப்பை (APK) நிறுவச் சொல்கிறார்கள்"),
                    ("Install apps only from the Play Store or App Store.", "Play Store அல்லது App Store-ல் இருந்து மட்டும் ஆப்பை நிறுவுங்கள்.")),
    "sure_profit": SignRule(3, _SURE_PROFIT.search,
                            ("Promises a sure profit", "லாபம் உறுதி என்று சொல்கிறார்கள்"),
                            ("No real investment can promise a profit.", "உண்மையான எந்த முதலீடும் லாபத்தை உறுதி செய்ய முடியாது.")),
    "prize": SignRule(3, _PRIZE.search, ("Says you won a prize", "பரிசு விழுந்ததாகச் சொல்கிறார்கள்"),
                      ("You cannot win a lottery you did not enter.", "நீங்கள் கலந்துகொள்ளாத போட்டியில் பரிசு விழாது.")),
    "bank_details": SignRule(2, lambda text: next(_requests(_BANK_DETAILS, text), None), ("Asks for bank or card details", "வங்கி அல்லது கார்டு விவரம் கேட்கிறார்கள்"),
                             ("Do not send bank or card details in a chat.", "வங்கி, கார்டு விவரங்களை மெசேஜில் அனுப்பாதீர்கள்.")),
    "new_number": SignRule(2, _NEW_NUMBER.search,
                           ("Someone you know with a new number asks for money", "தெரிந்தவர் போல் புதிய எண்ணில் இருந்து பணம் கேட்கிறார்கள்"),
                           ("Call the person on their old number before you send money.",
                            "பணம் அனுப்பும் முன் அவரின் பழைய எண்ணில் அழைத்துப் பேசுங்கள்.")),
    "sent_by_mistake": SignRule(2, _MISTAKE.search, ("Says money was sent to you by mistake", "தவறுதலாகப் பணம் அனுப்பியதாகச் சொல்கிறார்கள்"),
                                ("Check your bank balance yourself. If the money is real, ask your bank to return it.",
                                 "உங்கள் வங்கிக் கணக்கை நீங்களே பாருங்கள். பணம் வந்திருந்தால், வங்கி மூலம் திருப்பி அனுப்புங்கள்.")),
    "gift_card": SignRule(2, _rx(r"\bgift ?cards?\b").search, ("Asks for a gift card", "கிஃப்ட் கார்டு கேட்கிறார்கள்"),
                          ("Nobody honest asks to be paid in gift cards.", "நேர்மையானவர்கள் கிஃப்ட் கார்டாகப் பணம் கேட்க மாட்டார்கள்.")),
    "verify": SignRule(2, _VERIFY.search,
                       ("Asks you to update or verify an account", "கணக்கைப் புதுப்பிக்க அல்லது சரிபார்க்கச் சொல்கிறார்கள்"),
                       ("Open the official app yourself, or visit the branch.", "அதிகாரப்பூர்வ ஆப்பை நீங்களே திறந்து பாருங்கள், அல்லது கிளைக்குச் செல்லுங்கள்.")),
    "earn_daily": SignRule(2, _EARN_DAILY.search, ("Promises easy daily income", "தினமும் எளிதாகச் சம்பாதிக்கலாம் என்கிறார்கள்"),
                           ("Easy work for high pay from a stranger is almost always a scam.",
                            "அறிமுகமில்லாதவர் தரும் எளிய வேலை, அதிகச் சம்பளம் பெரும்பாலும் மோசடிதான்.")),
    "upfront_fee": SignRule(2, _UPFRONT.search,
                            ("Asks for a fee or deposit first", "முதலில் கட்டணம் அல்லது டெபாசிட் கேட்கிறார்கள்"),
                            ("Do not pay first to get a job, loan, prize or parcel.",
                             "வேலை, கடன், பரிசு, பார்சல் பெற முதலில் பணம் கட்டாதீர்கள்.")),
    "cut_off": SignRule(2, _CUT_OFF.search,
                        ("Says a service will be cut off soon", "சேவை விரைவில் நிறுத்தப்படும் என்று சொல்கிறார்கள்"),
                        ("Call the number printed on your card or bill, not the one in the message.",
                         "மெசேஜில் உள்ள எண்ணை விட்டு, கார்டு அல்லது பில்லில் உள்ள எண்ணை அழையுங்கள்.")),
    "threat": SignRule(1, _rx(r"\b(?:legal action|court case|problem perusa)\b|வழக்கு").search,
                       ("Threatens a court case", "வழக்கு போடுவதாக மிரட்டுகிறார்கள்"), TACTICS["threat"]),
    "id_document": SignRule(1, _alert("id_document"),
                            ("Mentions an ID document or selfie", "அடையாள ஆவணம் அல்லது செல்ஃபி பற்றிச் சொல்கிறார்கள்"), TACTICS["id_document"]),
    "payment_demand": SignRule(1, _alert("payment_demand"),
                               ("Talks about paying money", "பணம் செலுத்துவது பற்றிச் சொல்கிறார்கள்"), TACTICS["payment_demand"]),
    "upi_id": SignRule(1, _UPI.search, ("Gives a UPI ID", "UPI ஐடி கொடுக்கிறார்கள்"),
                       ("Check the name your UPI app shows before you pay anyone.",
                        "பணம் அனுப்பும் முன் UPI ஆப் காட்டும் பெயரைச் சரிபாருங்கள்.")),
    "link": SignRule(1, _alert("link"), ("Has a link", "லிங்க் உள்ளது"), TACTICS["link"]),
    "hurry": SignRule(1, _HURRY.search, ("Rushes you", "அவசரப்படுத்துகிறார்கள்"),
                      ("Take your time. Ask someone you trust first.", "அவசரப்படாதீர்கள். நீங்கள் நம்பும் ஒருவரிடம் முதலில் கேளுங்கள்.")),
    "video_call": SignRule(0, _alert("video_call"), ("Asks for a video call", "வீடியோ காலுக்கு அழைக்கிறார்கள்"), TACTICS["video_call"]),
    "new_contact": SignRule(1, _alert("new_contact"),
                            ("Sends you to another number or account", "வேறு எண் அல்லது கணக்குக்குப் பேசச் சொல்கிறார்கள்"),
                            TACTICS["new_contact"]),
    "code_inside": SignRule(0, _HAS_CODE.search, ("Contains a secret code", "ரகசியக் குறியீடு உள்ளது"),
                            ("If you did not ask for this code, tell nobody. Give a delivery code only to the person at your door.",
                             "இந்தக் குறியீட்டை நீங்கள் கேட்கவில்லை என்றால் யாரிடமும் சொல்லாதீர்கள். டெலிவரி குறியீட்டை வீட்டுக்கு வந்தவரிடம் மட்டும் சொல்லுங்கள்.")),
}
GENERAL: tuple[Pair, ...] = (
    TACTICS["otp_request"],
    ("Do not pay or click just because a message says so. Call the company or person on a number you already have.",
     "மெசேஜ் சொல்வதால் மட்டும் பணம் அனுப்பவோ லிங்கைத் திறக்கவோ வேண்டாம். உங்களிடம் ஏற்கனவே உள்ள எண்ணில் அழைத்துக் கேளுங்கள்."),
)
AT_RISK: Pair = ("If you or someone else is in danger, call 112. If you want to talk to someone, Tele-MANAS is free on 14416.",
                 "நீங்களோ வேறொருவரோ ஆபத்தில் இருந்தால் 112-ஐ அழையுங்கள். மனம் விட்டுப் பேச, Tele-MANAS இலவச எண் 14416.")


class Sign(BaseModel):
    kind: str
    quote: str  # the words in the message
    en: str
    ta: str


class Advice(BaseModel):
    en: list[str]
    ta: list[str]


class CheckResult(BaseModel):
    verdict: Verdict
    scam_type: ScamType
    title: dict[Literal["en", "ta"], str] | None  # the matching public warning
    signs: list[Sign]
    advice: Advice
    footer: dict[Literal["en", "ta"], str]


def check_message(text: str) -> CheckResult:
    text = " ".join(line.strip() + "\n" for line in text.splitlines()).strip()
    found = {kind: m for kind, rule in SIGNS.items() if (m := rule.find(text))}
    analysis = analyze([{"role": "suspect", "text": text, "message_id": ""}])
    scam = analysis.scam_type
    score = sum(SIGNS[kind].weight for kind in found)
    if score:  # words such as "loan" or "job" mean nothing on their own
        score += scam != "unknown"
    verdict: Verdict = "danger" if score >= DANGER else "careful" if score >= CAREFUL else "unsure"

    advice = [SIGNS[kind].advice for kind in found]
    if verdict == "unsure" and not found:
        advice = list(GENERAL)
    if any(a.kind == "person_at_risk" for a in analysis.alerts):
        advice.insert(0, AT_RISK)
    advice = list(dict.fromkeys(advice))
    known = verdict != "unsure" and scam != "unknown"
    return CheckResult(
        verdict=verdict, scam_type=scam if known else "unknown",
        title={"en": SCAMS[scam].en[0], "ta": SCAMS[scam].ta[0]} if known else None,
        signs=[Sign(kind=kind, quote=quote(m), en=SIGNS[kind].label[0], ta=SIGNS[kind].label[1]) for kind, m in found.items()],
        advice=Advice(en=[a[0] for a in advice], ta=[a[1] for a in advice]), footer=FOOTER)


def quote(m: re.Match[str]) -> str:
    """The matched words with a little of what is around them on the same line."""
    before = m.string[:m.start()].rpartition("\n")[2][-25:]
    after = m.string[m.end():].partition("\n")[0][:25]
    # whole words only, so nothing is cut in the middle
    before = before.partition(" ")[2] if len(before) == 25 else before
    after = after.rpartition(" ")[0] if len(after) == 25 else after
    return " ".join((before + m.group() + after).split())[:160]

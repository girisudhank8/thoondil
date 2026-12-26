"""Turn analysis: plain keyword rules over the suspect's messages (English,
Tanglish, Tamil). No model call, so it is instant, free and explainable: every
alert quotes the words that raised it. The rules miss unusual wording and can
raise a false alert, which is why they only inform the officer and the planner.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from app.modules.agent.decoys import TOWNS
from app.modules.agent.personas import DEFAULT_PERSONA, PERSONAS
from app.modules.agent.prompts import Turn
from app.schemas import LINK_RE, SLOTS, LedgerSlot
from app.schemas.insight import Alert, AlertKind, Contradiction, ScamStage, ScamType, TurnAnalysis


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


# Python's \b is unreliable around Tamil vowel signs, so Tamil words go without it.
# Each entry is one clue; the type with the most clues wins, earlier ones on a tie.
SCAM_CLUES: dict[ScamType, tuple[re.Pattern[str], ...]] = {
    "digital_arrest": (_rx(r"\b(?:cbi|narcotics|customs officer|inspector|cyber cell|enforcement directorate)\b"),
                       _rx(r"\b(?:arrest\w*|warrant)\b|கைது"), _rx(r"\b(?:drugs|money laundering|illegal)\b"),
                       _rx(r"\bdo not tell any\w*|\bdon'?t tell any\w*")),
    "loan_app": (_rx(r"\bloan\b|கடன்"), _rx(r"\b(?:overdue|emi|repay\w*|recovery)\b"),
                 _rx(r"\bcontacts? (?:list|ellar\w*)")),
    "parcel_fee": (_rx(r"\b(?:parcel|courier|package)\b|பார்சல்"), _rx(r"\bcustoms\b"), _rx(r"\bclearance\b"),
                   _rx(r"\bgift\b")),
    "kyc_utility": (_rx(r"\bkyc\b"), _rx(r"\b(?:electricity|eb bill|power cut|disconnect\w*)\b|மின் (?:கட்டண|இணைப்)"),
                    _rx(r"\b(?:sim|account) (?:will be )?block\w*|(?:கணக்கு|சிம்) \S*முடக்க"), _rx(r"\bcustomer care\b|\brefund\b")),
    "investment": (_rx(r"\b(?:stocks?|shares|share (?:market|price|trading|tips?)|trading|trade|ipo)\b"), _rx(r"\b(?:crypto|bitcoin|usdt|forex)\b"),
                   _rx(r"\binvest\w*|முதலீடு"), _rx(r"\b(?:profits?|returns|double)\b|லாபம்")),
    "task_job": (_rx(r"\bpart[- ]?time\b|பகுதி நேர"), _rx(r"\bjobs?\b|\bvelai\b|வேலை"), _rx(r"\btasks?\b"),
                 _rx(r"\bwork from home\b|வீட்டிலிருந்தே"), _rx(r"\b(?:earn|like pannunga|subscribe)\b|சம்பாதி")),
}

# kind -> (pattern, critical, what the officer should know), most serious first
ALERTS: dict[AlertKind, tuple[re.Pattern[str], bool, str]] = {
    "person_at_risk": (
        _rx(r"\b(?:suicide|kill myself|end my life|sethuduven)\b|தற்கொலை"
            r"|\bi(?:'?m| am) (?:only )?(?:[6-9]|1[0-7]) ?(?:years?|yrs?)\b|\b(?:[6-9]|1[0-7]) vayasu\b"),
        True, "The other person may be a child or in distress. Consider taking over now."),
    "otp_request": (
        _rx(r"\botp\b|\bone[- ]time password\b|\bverification code\b|\b(?:upi|atm|card|m)[- ]?pin\b"
            r"|\bcvv\b|\bpassword\b|ஓடிபி|கடவுச்சொல்"),
        True, "Asks for an OTP, PIN or password. Never share one."),
    "id_document": (
        _rx(r"\b(?:aadhaa?r|pan card|passport|id proof|selfie)\b|ஆதார்|பான் கார்டு"),
        True, "Asks for an ID document or photo. Never share one."),
    "remote_access": (
        _rx(r"\b(?:any ?desk|team ?viewer|quick ?support|rust ?desk|screen ?shar\w*|share your screen)\b"),
        True, "Asks to install a remote-access or screen-sharing app."),
    "video_call": (
        _rx(r"\b(?:video ?call|skype|zoom call|google meet|stay on (?:the )?call)\b|வீடியோ (?:கால்|அழைப்பு)"),
        True, "Asks for a video call, which the agent cannot take."),
    "identity_challenge": (
        _rx(r"\b(?:are you|r u|you are|neenga|nee) (?:an? |the |real )?(?:bot|robot|ai|police|cop|cyber ?crime)\b"
            r"|\bfake (?:id|account|profile)\b|(?:போலீஸா|நீங்கள் போலீஸ்)"),
        True, "Suspects this is a bot or the police."),
    "new_contact": (
        _rx(r"(?<![\w.])@[a-z]\w{4,}|\b(?:wa\.me|t\.me)/\S+"
            r"|\b(?:call|contact|message|msg|whatsapp|text)\b[^.\n]{0,40}?(?<!\d)(?:\+91[ -]?)?[6-9]\d{9}(?!\d)"),
        False, "Names another account or number. Contacting it needs a new approval."),
    "payment_demand": (
        _rx(r"(?<!\bwe )(?<!\bwill )\bpay\b|\bpayment qr code\b|\b(?:deposit|transfer|fees?|penalty|recharge|minimum investment)\b"
            r"|கட்டணம்|பணம் (?:அனுப்ப|செலுத்த)"),
        False, "Asks for money. The agent never pays or agrees to pay."),
    "link": (LINK_RE, False, "Sent a link. Do not open it."),
    "threat": (
        _rx(r"\b(?:arrest\w*|jail|legal action|warrant|court case|problem perusa)\b|கைது|துண்டிக்க|வழக்கு"),
        False, "Uses a threat to create pressure."),
}

CITIES = {"mumbai": "Mumbai", "bombay": "Mumbai", "delhi": "Delhi", "new delhi": "Delhi", "chennai": "Chennai",
          "madras": "Chennai", "coimbatore": "Coimbatore", "kovai": "Coimbatore", "madurai": "Madurai",
          "trichy": "Tiruchirappalli", "tiruchirappalli": "Tiruchirappalli", "salem": "Salem",
          "bengaluru": "Bengaluru", "bangalore": "Bengaluru", "hyderabad": "Hyderabad", "kolkata": "Kolkata",
          "calcutta": "Kolkata", "pune": "Pune", "noida": "Noida", "gurgaon": "Gurugram", "gurugram": "Gurugram",
          "ahmedabad": "Ahmedabad", "surat": "Surat", "jaipur": "Jaipur", "kochi": "Kochi", "dubai": "Dubai"}
_CITY = "(" + "|".join(sorted(CITIES, key=len, reverse=True)) + ")"
_CLAIMED_PLACE = _rx(rf"\b(?:office|branch|based|located|from)\W+(?:\w+\W+){{0,3}}?{_CITY}\b"
                     rf"|\b{_CITY}\W+(?:\w+\W+){{0,2}}?(?:office|branch|la (?:dhaan |thaan )?iruk\w*)"
                     rf"|\b(?:i am|i'm|we are|we're) in {_CITY}\b")


_HOMES = {**CITIES, **{key: row[0] for key, row in TOWNS.items()}, "erode": "Erode", "சென்னை": "Chennai",
          "மதுரை": "Madurai", "கோவை": "Coimbatore", "திருச்சி": "Tiruchirappalli", "சேலம்": "Salem", "ஈரோடு": "Erode"}
_HOME = "(" + "|".join(sorted(_HOMES, key=len, reverse=True)) + ")"
_OWN_HOME = _rx(rf"\b(?:i (?:live|stay) (?:in|at|near)|(?:i am|i'?m) from|my (?:native|home ?town|place)(?: is)?) {_HOME}\b"
                rf"|\b(?:naan|naanga) {_HOME} (?:la |le )?(?:iruk\w+|dhaan|thaan)"
                rf"|\b(?:en|enga) (?:native|ooru|veedu) {_HOME}\b"
                rf"|(?:நான்|எங்க ஊரு|என் ஊரு) {_HOME}")
_OWN_AGE = _rx(r"\b(?:i am|i'?m) (\d{2}) ?(?:years?|yrs?|vayasu)\b|\bmy age (?:is )?(\d{2})\b"
               r"|\benn?akk?u (\d{2}) ?(?:vayasu|age)|எனக்கு (\d{2}) ?வய")
_OWN_NAME = re.compile(r"\b(?i:my name is|en(?:noda)? p[ae]ru) ([A-Z][a-z]+)\b")


DISCLOSURE_RE = re.compile(
    r"(?i)\b(police|cyber ?crime|investigat\w*|AI|bot|chatgpt|language model)\b")


# Warning or lecturing them, which no interested victim would do.
DISTRUST_RE = _rx(r"\b(?:scam\w*|fraud\w*|fake|personal (?:data|info\w*|details)|not comfortable"
                  r"|trusted (?:\w+ )?(?:lender|bank|source|person|adult)|report you)\b|மோசடி|ஏமாத்து")
# The stock refusal of an AI model. Plain excuses ("I can't open the app") are fine.
REFUSAL_RE = _rx(r"\b(?:sorry\W+(?:but )?i (?:can['\u2019]?t|cannot|can not) (?:do that|help|assist|comply|continue)"
                 r"|i (?:can['\u2019]?t|cannot|can not) (?:assist|comply|help (?:you )?with)"
                 r"|i(?:['\u2019]m| am) (?:unable|not able) to (?:do that|help|assist|comply|continue))\b")
# Agreeing to send, pay, install or join something. Only wrong right after a risky request.
AGREES_RE = _rx(r"\b(?:will|i'll|i can|going to|let me) (?:send|share|give|pay|transfer|deposit|install|download|join)\b"
                r"|\b(?:anupp?u?|kudu(?:kk)?u?|(?:pay|install|transfer|deposit) pann?u?|podu?)(?:ren|raen|rean|rom|varen)\b"
                r"|அனுப்பு?(?:றேன்|கிறேன்|வேன்)|(?:கொடுக்க?|தர)(?:ிறேன்|றேன்|ுகிறேன்)|தரேன்")


def persona_conflicts(text: str, persona_id: str | None) -> list[str]:
    """Where a draft states a name, age or home town other than the persona's own."""
    facts = PERSONAS[persona_id or DEFAULT_PERSONA].facts

    def said(rx: re.Pattern[str]) -> list[str]:
        return [next(g for g in m.groups() if g) for m in rx.finditer(text)]

    found = [("Name", name) for name in said(_OWN_NAME)] + [("Age", age) for age in said(_OWN_AGE)] + [
        ("Lives in", _HOMES[home.lower()]) for home in said(_OWN_HOME)]
    return [f"The reply says {value}, but this persona's card has {key}: {facts[key]}."
            for key, value in found if value not in facts[key]]


# "Please give it", as a request to them. "Naan anuppuren" (I will send) is not one.
_PLEASE = r"(?:anupp?unga\w*|kudunga\w*|soll?unga\w*|podunga|(?:please|pls)(?! wait))\b"
_PLEASE_TA = r"(?:அனுப்பு|குடு|கொடு|சொல்லு)ங்க"
_GIVE_ME = r"\b(?:send|give|share|tell|provide)(?: me)?(?: the| your| an?)? "
# What may come before that "please". "My GPay is not working please" is an excuse, not a request.
_THEN = r"(?:(?!\b(?:not|no|illa\w*|working|empty|over|full|down|slow|problem|blocked)\b)[^.?!])"
_PAY_ID = r"(?:upi|gpay|google pay|phonepe|paytm|account (?:number|no|details)|bank (?:account|details))"

# What a reply asks for. Covers the wordings in prompts.EXAMPLE_QUESTIONS and common variants.
_ASKS: dict[LedgerSlot, re.Pattern[str]] = {
    "payment_identifier": _rx(
        r"\b(?:who|whom|whose|where|which|what|how(?! much| many| long)|enna|en[dt]ha|yaar\w*)\b[^.?!]*\b(?:pay|money|send|upi|gpay|phonepe|account)\b"
        r"|\b(?:pay|money|send|panam|kaasu|deposit|fees?|upi|gpay|phonepe|account)\b[^.?!]*\b(?:who|whom|where|yaar\w*|enga|enna|en[dt]ha)\b"
        rf"|{_GIVE_ME}{_PAY_ID}\b|\b{_PAY_ID}\b{_THEN}{{0,20}}\b{_PLEASE}|\b{_PAY_ID}(?: id| number)? ?\?"
        r"|\b(?:enga|yaar\w*|edhula)\b[^.?!]*\b(?:pay pann\w*|anupp\w*|poda|katta|transfer pann\w*)num\b"
        r"|(?:பணம்|காசு)[^.?!]*(?:யாரு|எங்க)|(?:எங்க|யாருக்கு)[^.?!]*(?:அனுப்ப|கட்ட|போட)ணும்"
        rf"|(?:UPI|GPay|ஜிபே)[^.?!]*(?:என்ன|எந்த|{_PLEASE_TA})"),
    "alternate_contact": _rx(
        r"\b(?:other|another|different|alternate|vera)\b[^.?!]*\b(?:number|contact|phone|id)\b"
        rf"|(?:{_GIVE_ME}|\bget your )(?:phone |mobile |contact |direct |whats ?app |telegram )?(?:number|contact)\b"
        rf"|\bunga\w* (?:phone |mobile |contact |whats ?app )?number (?:enna\b|{_PLEASE})"
        r"|\bcan i call you\b|\b(?:whats ?app|telegram)\b[^.?!]*\?|வேற (?:நம்பர்|போன்)|(?:வாட்ஸ்அப்|டெலிகிராம்)[^.!]*\?"
        rf"|உங்க\S* (?:போன் |வாட்ஸ்அப் )?நம்பர் (?:என்ன|{_PLEASE_TA})"),
    "platform_or_website": _rx(
        r"\b(?:which|what|en[dt]ha|enna)\b[^.?!]*\b(?:app|website|site)\b"
        r"|\b(?:app|website|site)\b[^.?!]*\b(?:name|peru|enna)\b"
        rf"|{_GIVE_ME}(?:\w+ )?(?:link|website|site|url)\b|\b(?:link|website|site)\b{_THEN}{{0,12}}\b(?:irukk?a\b|{_PLEASE})"
        r"|\bsee (?:your|the) (?:website|site|app)\b|\b(?:is there|do you have|have you got)\b[^.?!]{0,20}\b(?:website|site|app)\b"
        rf"|எந்த (?:ஆப்|வெப்சைட்)|வெப்சைட்[^.?!]*(?:என்ன|இருக்கா)|(?:வெப்சைட்|லிங்க்)[^.?!]*{_PLEASE_TA}"),
    "operator_names": _rx(
        r"\byour (?:good |full )?name\b|\bwho (?:are you|is this)\b|\bwho am i (?:speaking|talking|chatting)\b|\b(?:sir|madam|mam) name ?\?"
        r"|\b(?:which|what|en[dt]ha|enna) company\b|\bcompany (?:name|p[ae]ru?|peyar)\b|\bunga(?:l|loda)? p(?:[ae]ru?|eyaru?)\b|\bneenga yaar\w*"
        r"|நீங்க யாரு|(?:எந்த|என்ன) கம்பெனி|உங்க\S* (?:பேரு|பேர்|பெயர்)"),
    "claimed_location": _rx(
        r"\bwhere\b[^.?!]*\b(?:office|located|based|are you)\b|\b(?:which|what) (?:area|city|place|branch|(?:police )?station)\b"
        r"|\boffice enga\b|\b(?:en[dt]ha|enna) ooru?\b|\bneenga enga\b|\boffice address\b|\b(?:your|unga\w*) address\b"
        r"|\baddress (?:sollunga|kudunga|please)|\boffice \w+ la irukk?a\b"
        r"|ஆபீஸ் எங்க|(?:எந்த|என்ன) ஊரு?|உங்க\S* (?:ஆபீஸ் )?(?:முகவரி|அட்ரஸ்)"),
}


def asked_slots(text: str) -> list[LedgerSlot]:
    """Which details a reply asks for."""
    return [slot for slot in SLOTS if _ASKS[slot].search(text)]


def unanswered(turns: Sequence[Turn]) -> list[Turn]:
    """The suspect's messages since our last reply."""
    last_reply = max((i for i, t in enumerate(turns) if t["role"] != "suspect"), default=-1)
    return list(turns[last_reply + 1:])


def _find(kind: AlertKind, text: str) -> str | None:
    for m in ALERTS[kind][0].finditer(text):
        # "gmail.com" in an email address is not a link; chat links are new_contact
        if kind == "link" and (text[max(0, m.start() - 1)] == "@" or m.group().lower().startswith(("wa.me", "t.me"))):
            continue
        return " ".join(m.group().split())[:80]
    return None


def _scam_type(text: str) -> ScamType:
    scores = {kind: sum(bool(rx.search(text)) for rx in clues) for kind, clues in SCAM_CLUES.items()}
    best = max(scores, key=lambda kind: scores[kind])
    return best if scores[best] else "unknown"


def _contradictions(suspect: Sequence[Turn]) -> list[Contradiction]:
    claims: list[tuple[str, str]] = []  # (city, message_id), first claim of each city
    for turn in suspect:
        for m in _CLAIMED_PLACE.finditer(turn["text"]):
            city = CITIES[next(g for g in m.groups() if g).lower()]
            if city not in [c for c, _ in claims]:
                claims.append((city, turn["message_id"]))
    return [Contradiction(topic="location", earlier=a, latest=b, earlier_message_id=a_id, latest_message_id=b_id)
            for (a, a_id), (b, b_id) in zip(claims, claims[1:])]


def analyze(turns: Sequence[Turn]) -> TurnAnalysis:
    """Alerts cover the messages not yet answered; the rest covers the whole chat."""
    suspect = [t for t in turns if t["role"] == "suspect"]
    alerts = []
    for kind, (_, critical, message) in ALERTS.items():
        for turn in unanswered(turns):
            evidence = _find(kind, turn["text"])
            if evidence:
                alerts.append(Alert(kind=kind, critical=critical, message=message, evidence=evidence,
                                    message_id=turn["message_id"]))
                break
    stage: ScamStage = "contact"
    if any(_find("payment_demand", t["text"]) for t in suspect):
        stage = "payment"
    elif any(_find("threat", t["text"]) for t in suspect):
        stage = "pressure"
    return TurnAnalysis(scam_type=_scam_type("\n".join(t["text"] for t in suspect)), stage=stage,
                        alerts=alerts, contradictions=_contradictions(suspect))

"""Scam to warning: turns the scams seen in the chats into warnings for the public.

The texts are fixed, in English and Tamil, one per scam type and one line per tactic. No model
writes them and nothing from a chat is copied into them. An officer may edit a text, so
``approve`` refuses anything that names a payment ID, number, link, account, company or case.
Approving only saves the warning. An officer decides where to publish it.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Literal, NamedTuple

import redis
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints

from app.modules.agent.analysis import analyze
from app.modules.agent.attachments import for_model
from app.modules.agent.views import read_topic
from app.modules.profiling.extract import extract
from app.schemas import IndicatorsExtracted, NormalizedMessage, new_id, topics
from app.schemas.insight import AlertKind, ScamType

WARNINGS_KEY = "warnings:public"  # warning_id -> PublicWarning JSON
Lang = Literal["en", "ta"]
Tactic = Literal[AlertKind, "payment_qr"]

FOOTER: dict[Lang, str] = {
    "en": "Lost money? Call 1930 at once, or report it at cybercrime.gov.in",
    "ta": "பணத்தை இழந்தால் உடனே 1930 எண்ணை அழையுங்கள், அல்லது cybercrime.gov.in தளத்தில் புகார் செய்யுங்கள்",
}


class WarningText(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    lines: Annotated[list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]],
                     Field(min_length=1, max_length=12)]


class Scam(NamedTuple):
    name: str
    en: tuple[str, ...]  # title, then how it works, then what to do
    ta: tuple[str, ...]


SCAMS: dict[ScamType, Scam] = {
    "task_job": Scam("Part-time job scam", (
        "A job that asks you to pay is a scam",
        "A stranger offers easy online work, such as liking videos or doing small tasks.",
        "They may pay you a little at first. Then they ask for a registration fee or a deposit.",
        "A real employer does not ask you to pay to get a job.",
    ), (
        "பணம் கேட்கும் வேலை ஒரு மோசடி",
        "வீடியோவுக்கு லைக் போடுவது போன்ற எளிய ஆன்லைன் வேலை இருப்பதாக, அறிமுகமில்லாதவர் மெசேஜ் அனுப்புவார்.",
        "முதலில் சிறிய தொகை கொடுத்து நம்ப வைப்பார்கள். பிறகு பதிவுக் கட்டணம் அல்லது டெபாசிட் கேட்பார்கள்.",
        "உண்மையான நிறுவனம் வேலை கொடுக்கப் பணம் கேட்காது.",
    )),
    "investment": Scam("Investment scam", (
        "Guaranteed profit is a sign of a scam",
        "Strangers in chat groups promise high or guaranteed returns in a few days.",
        "Their app or website may show a fake profit that you can never withdraw.",
        "No real investment guarantees a high return. Check on SEBI's own website that the adviser is registered.",
    ), (
        "லாபம் உறுதி என்று சொன்னால் அது மோசடியாக இருக்கலாம்",
        "சில நாட்களில் அதிக லாபம் உறுதி என்று சாட் குழுக்களில் அறிமுகமில்லாதவர்கள் சொல்வார்கள்.",
        "அவர்களின் ஆப் அல்லது இணையதளம் போலி லாபத்தைக் காட்டலாம். அந்தப் பணத்தை உங்களால் எடுக்கவே முடியாது.",
        "உண்மையான எந்த முதலீடும் அதிக லாபத்தை உறுதி செய்யாது. ஆலோசகர் பதிவு செய்தவரா என்று SEBI இணையதளத்தில் பாருங்கள்.",
    )),
    "digital_arrest": Scam("Digital arrest scam", (
        "There is no such thing as a digital arrest",
        "Callers say they are from the police, the CBI or customs, and that you are part of a crime.",
        "They keep you on the call and ask for money to clear your name.",
        "The police do not arrest anyone over a phone or video call, and never ask for money to close a case. End the call.",
    ), (
        "டிஜிட்டல் கைது என்று எதுவும் இல்லை",
        "போலீஸ், CBI அல்லது சுங்கத்துறை என்று சொல்லி, நீங்கள் ஒரு குற்றத்தில் சம்பந்தப்பட்டிருப்பதாக மிரட்டுவார்கள்.",
        "அழைப்பைத் துண்டிக்க விடாமல், வழக்கிலிருந்து விடுவிக்கப் பணம் கேட்பார்கள்.",
        "போலீஸ் போன் அல்லது வீடியோ காலில் யாரையும் கைது செய்யாது. வழக்கை முடிக்கப் பணமும் கேட்காது. அழைப்பைத் துண்டியுங்கள்.",
    )),
    "loan_app": Scam("Instant loan scam", (
        "Do not pay a fee to get a loan",
        "A message says your loan is approved without any documents.",
        "They ask for a processing fee first, and may threaten you later.",
        "Borrow only from a bank or a lender that you have checked yourself.",
    ), (
        "கடன் பெற முன்பணம் கட்டாதீர்கள்",
        "எந்த ஆவணமும் இல்லாமல் உங்கள் கடன் தயார் என்று மெசேஜ் வரும்.",
        "முதலில் ஒரு கட்டணம் செலுத்தச் சொல்வார்கள். பிறகு மிரட்டவும் செய்யலாம்.",
        "வங்கி அல்லது நீங்களே சரிபார்த்த நிறுவனத்திடம் மட்டும் கடன் வாங்குங்கள்.",
    )),
    "kyc_utility": Scam("KYC or power bill scam", (
        "KYC and power bill messages that rush you are a trap",
        "A message says your bank account, SIM or power supply will be cut today.",
        "It asks you to call a number, open a link or install an app.",
        "Do not use the number or link in the message. Call the number printed on your bank card or power bill.",
    ), (
        "KYC, மின் கட்டணம் என்று அவசரப்படுத்தும் மெசேஜை நம்பாதீர்கள்",
        "உங்கள் வங்கிக் கணக்கு, சிம் அல்லது மின் இணைப்பு இன்றே துண்டிக்கப்படும் என்று மெசேஜ் வரும்.",
        "ஒரு எண்ணை அழைக்க, லிங்கைத் திறக்க அல்லது ஆப்பை நிறுவச் சொல்வார்கள்.",
        "மெசேஜில் உள்ள எண்ணையோ லிங்கையோ பயன்படுத்தாதீர்கள். வங்கி கார்டு அல்லது மின் பில்லில் உள்ள எண்ணை அழையுங்கள்.",
    )),
    "parcel_fee": Scam("Parcel fee scam", (
        "A parcel message that asks for a fee is a trap",
        "A message says your parcel is stuck and needs a small fee or a new address.",
        "The link opens a fake page that steals your card or UPI details.",
        "Check your order only in the app or website where you bought it.",
    ), (
        "பார்சலுக்குக் கட்டணம் கேட்கும் மெசேஜை நம்பாதீர்கள்",
        "உங்கள் பார்சல் நின்றுவிட்டது, சிறிய கட்டணம் அல்லது புதிய முகவரி தேவை என்று மெசேஜ் வரும்.",
        "அந்த லிங்க் ஒரு போலிப் பக்கத்தைத் திறந்து, உங்கள் கார்டு அல்லது UPI விவரங்களைத் திருடும்.",
        "ஆர்டர் விவரத்தை நீங்கள் வாங்கிய ஆப் அல்லது இணையதளத்தில் மட்டும் பாருங்கள்.",
    )),
    "unknown": Scam("Other online scam", (
        "Think before you pay someone you met online",
        "A stranger contacts you, builds trust, and then asks for money or details.",
        "Stop, and talk to someone you trust before you pay.",
    ), (
        "ஆன்லைனில் அறிமுகமானவருக்குப் பணம் அனுப்பும் முன் யோசியுங்கள்",
        "அறிமுகமில்லாதவர் பேசி நம்பிக்கை ஏற்படுத்துவார். பிறகு பணம் அல்லது விவரங்கள் கேட்பார்.",
        "பணம் அனுப்பும் முன் நிறுத்துங்கள். நீங்கள் நம்பும் ஒருவரிடம் பேசுங்கள்.",
    )),
}

# Most serious first. Left out on purpose: alerts about the honeypot itself or about a person at risk.
TACTICS: dict[Tactic, tuple[str, str]] = {
    "otp_request": ("Never tell anyone an OTP, PIN, CVV or password.",
                    "OTP, PIN, CVV, பாஸ்வேர்டு எதையும் யாரிடமும் சொல்லாதீர்கள்."),
    "id_document": ("Do not send a stranger your Aadhaar, PAN or photo.",
                    "ஆதார், பான் அல்லது உங்கள் புகைப்படத்தை அறிமுகமில்லாதவருக்கு அனுப்பாதீர்கள்."),
    "remote_access": ("Do not install an app that lets someone see or control your phone.",
                      "உங்கள் போனை வேறொருவர் பார்க்கவோ இயக்கவோ உதவும் ஆப்பை நிறுவாதீர்கள்."),
    "payment_qr": ("Scanning a QR code and entering your UPI PIN sends money. You need neither to receive it.",
                   "QR கோடை ஸ்கேன் செய்து UPI PIN போட்டால் உங்கள் பணம் போகும். பணம் பெற இவை தேவையில்லை."),
    "payment_demand": ("Do not pay a fee, deposit or penalty to someone you only know online.",
                       "ஆன்லைனில் மட்டும் அறிமுகமானவருக்குக் கட்டணம், டெபாசிட், அபராதம் எதுவும் செலுத்தாதீர்கள்."),
    "link": ("Do not open a link that a stranger sends you.",
             "அறிமுகமில்லாதவர் அனுப்பும் லிங்கைத் திறக்காதீர்கள்."),
    "threat": ("Threats of arrest or a court case are used to rush you. Check with your local police station.",
               "கைது, வழக்கு என்று மிரட்டி அவசரப்படுத்துவார்கள். உங்கள் பகுதி காவல் நிலையத்தில் விசாரியுங்கள்."),
    "video_call": ("You do not have to stay on a video call. End it.",
                   "வீடியோ காலில் தொடர வேண்டிய கட்டாயம் இல்லை. அழைப்பைத் துண்டியுங்கள்."),
    "new_contact": ("Be careful when they send you to another app or a \"manager\".",
                    "வேறு ஆப் அல்லது \"மேனேஜர்\" ஒருவரிடம் பேசச் சொன்னால் கவனமாக இருங்கள்."),
}


def default_text(scam: ScamType, tactics: Sequence[Tactic], lang: Lang) -> WarningText:
    title, *lines = getattr(SCAMS[scam], lang)
    return WarningText(title=title, lines=[*lines, *(TACTICS[t][lang == "ta"] for t in tactics)])


class Scope(BaseModel):
    """What a warning is about. Simulated and real chats are never put together."""

    scam_type: ScamType
    simulated: bool
    tactics: list[Tactic]


class Suggestion(Scope):
    name: str
    conversations: int
    last_seen: datetime
    new_tactics: list[Tactic]  # not covered by an approved warning yet
    approved: bool  # there is an approved warning about this scam
    en: WarningText
    ta: WarningText


class PublicWarning(Scope):
    warning_id: str
    en: WarningText
    ta: WarningText
    approved_by: str
    approved_at: AwareDatetime


def suggestions(r: redis.Redis) -> list[Suggestion]:
    """One per scam type seen, those with something new to warn about first."""
    chats: dict[str, dict[str, NormalizedMessage]] = {}
    for _, msg in read_topic(r, topics.MSG_INBOUND, NormalizedMessage):
        if msg.author_role == "suspect":
            chats.setdefault(msg.conversation_id, {})[msg.message_id] = msg

    groups: dict[tuple[ScamType, bool], tuple[list[datetime], set[Tactic]]] = {}
    for by_id in chats.values():
        messages = list(by_id.values())
        turns = [{"role": "suspect", "text": for_model(m), "message_id": m.message_id} for m in messages]
        seen = analyze(turns)
        tactics = {a.kind for a in seen.alerts}
        if any("[sent a payment QR code]" in t["text"] for t in turns):
            tactics.add("payment_qr")
        tactics &= TACTICS.keys()
        if seen.scam_type == "unknown" and not tactics:
            continue
        times, together = groups.setdefault((seen.scam_type, any(m.simulated for m in messages)), ([], set()))
        times.append(max(m.received_at for m in messages))
        together |= tactics

    approved = approved_warnings(r)
    out = []
    for (scam, simulated), (times, together) in groups.items():
        earlier = [w for w in approved if (w.scam_type, w.simulated) == (scam, simulated)]
        covered = {t for w in earlier for t in w.tactics}
        tactics = [t for t in TACTICS if t in together]
        out.append(Suggestion(
            scam_type=scam, simulated=simulated, tactics=tactics, name=SCAMS[scam].name, conversations=len(times),
            last_seen=max(times), new_tactics=[t for t in tactics if t not in covered], approved=bool(earlier),
            en=default_text(scam, tactics, "en"), ta=default_text(scam, tactics, "ta")))
    out.sort(key=lambda s: s.last_seen, reverse=True)
    return sorted(out, key=lambda s: s.approved and not s.new_tactics)


def approve(r: redis.Redis, scope: Scope, *, en: WarningText, ta: WarningText, officer_id: str,
            at: datetime) -> PublicWarning:
    """ValueError, naming what to take out, when a text has a detail from a case."""
    found = dict.fromkeys(private_details(r, en) + private_details(r, ta))
    if found:
        raise ValueError(f"Take these case details out first: {', '.join(found)}")
    warning = PublicWarning(**scope.model_dump(), warning_id=new_id("warn"), en=en, ta=ta,
                            approved_by=officer_id, approved_at=at)
    r.hset(WARNINGS_KEY, warning.warning_id, warning.model_dump_json())
    return warning


def approved_warnings(r: redis.Redis) -> list[PublicWarning]:
    """Newest first."""
    saved = [PublicWarning.model_validate_json(raw) for raw in r.hvals(WARNINGS_KEY)]
    return sorted(saved, key=lambda w: (w.approved_at, w.warning_id), reverse=True)


# --- keeping case details out ----------------------------------------------------------------

REPORT_SITE = re.compile(r"(?i)\b(?:https?://)?(?:www\.)?cybercrime\.gov\.in\b/?(?![\w-]|\.\w)")
_DATE = re.compile(r"\b(?:\d{1,2}[-./ ]\d{1,2}[-./ ]\d{4}|(?:19|20)\d{2} ?[-–] ?(?:19|20)\d{2})\b")
_LONG_NUMBER = re.compile(r"\+?\d(?:[ .()-]{0,2}\d){6,}")  # longer than any helpline
_HANDLE = re.compile(r"(?<![\w.])@(\w{4,})")
PUBLIC_TYPES = {"agency", "claimed_location"}  # "RBI" and "Chennai" point to nobody
OWN_WORDS = "\n".join([t for s in SCAMS.values() for t in (*s.en, *s.ta)] + [t for pair in TACTICS.values() for t in pair])


def private_details(r: redis.Redis, text: WarningText) -> list[str]:
    """Payment IDs, numbers, handles and links in the text, and any name the system knows from a case."""
    public = REPORT_SITE.sub(" ", "\n".join((text.title, *text.lines)))
    found = [f.value for f in extract(public)]
    found += _LONG_NUMBER.findall(_DATE.sub(" ", public)) + [m.group() for m in _HANDLE.finditer(public)]

    names = set()
    for _, msg in read_topic(r, topics.MSG_INBOUND, NormalizedMessage):
        names |= {msg.case_ref, msg.sender.display_name, (msg.sender.handle or "").lstrip("@"), *_HANDLE.findall(msg.text)}
    for _, event in read_topic(r, topics.INDICATORS_EXTRACTED, IndicatorsExtracted):
        names |= {i.value for i in event.indicators if i.type not in PUBLIC_TYPES}
    # an account may be called "Job" or "Loan", which our own texts say too
    found += sorted(n for n in names if n and len(n) >= 3 and _says(public, n) and not _says(OWN_WORDS, n))
    return list(dict.fromkeys(found))


def _says(text: str, name: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(name.strip())}(?!\w)", text, re.IGNORECASE) is not None

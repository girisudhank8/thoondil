"""Persona prompt and chat-message assembly for the drafter."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING, Literal, TypedDict

from app.modules.agent.attachments import NOTE_RE, VOICE
from app.modules.agent.languages import Language
from app.modules.agent.personas import DEFAULT_PERSONA, persona_prompt

if TYPE_CHECKING:
    from app.modules.agent.lessons import Lesson
    from app.modules.agent.planner import TurnPlan


class Turn(TypedDict):
    role: Literal["suspect", "ai", "investigator"]
    text: str
    message_id: str


# The "default" persona; the others are in personas.py.
PERSONA_DEFAULT = persona_prompt(DEFAULT_PERSONA)

_ROLE = {"suspect": "user", "ai": "assistant", "investigator": "assistant"}


SLOT_PHRASES = {
    "payment_identifier": "who the money goes to: the UPI ID, account or number",
    "alternate_contact": "another number, WhatsApp or Telegram ID to reach them",
    "platform_or_website": "the website or app they are using",
    "operator_names": "their name and the company or agency they claim",
    "claimed_location": "where they say they are based",
}


_TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
_WORD_RE = re.compile(r"[A-Za-z]{2,}")
# Common Tamil words and verb endings written in English letters
_TANGLISH_RE = re.compile(
    r"(?i)\b(?:naan|neenga|nee|unga\w*|enga\w*|enna|epdi|eppadi|evlo|evvalavu|yaaru?|inga|anga|inaikku|innaikk?u"
    r"|naalaikku|endha|kitta|kadai|idhu|adhu|adha|vera|peru|ipp?o|dhaan|thaan|velai|kaasu|panam|illa(?:na)?|vendam|venum\w*|seri|romba|konjam|sollu\w*|solli\w*"
    r"|pann\w+|iru?kk?u\w*|irukk?\w+|kudu\w*|anupp?u\w*|vaanga|vaang\w+|poda|podunga|tharen|tharom|varum|mudiyum"
    r"|\w{3,}(?:unga|aanga|alam|alaam))\b")
LANGUAGE_RULES: dict[Language, str] = {
    "tamil": "Write this reply in Tamil script, in the everyday spoken Tamil people text to friends, "
             "never formal or written Tamil: இருக்கு, வேணும், சொல்லுங்க, not இருக்கிறது, வேண்டும், கூறுங்கள். "
             "Be polite (நீங்க, not நீ). Common English words such as job, UPI and app are fine.",
    "tanglish": "Write this reply in Tanglish: spoken Tamil typed in English letters, mixed with common "
                "English words, like \"Enna velai idhu? Konjam sollunga\". Be polite (neenga, not nee). "
                "Never use Tamil script.",
    "english": "Write this reply in simple everyday Indian English. Never use Tamil script.",
}


def reply_language(turns: Sequence[Turn]) -> Language | None:
    """The language of their latest message that shows one. A single word such as
    "Ok" says little, so an earlier message decides; None for any other script.
    What they typed comes first: a speech model writes Tamil in Tamil script even
    for someone who types it in English letters."""
    theirs = [t["text"] for t in reversed(turns) if t["role"] == "suspect"]
    typed = [NOTE_RE.sub("", text.split(VOICE)[0]) for text in theirs]
    spoken = [text.partition(VOICE)[2] for text in theirs]
    for text in [*typed, *spoken]:
        if _TAMIL_RE.search(text):
            return "tamil"
        if _TANGLISH_RE.search(text):
            return "tanglish"
        if len(_WORD_RE.findall(text)) >= 2:
            return "english"
    return "english" if any(_WORD_RE.search(text) for text in [*typed, *spoken]) else None


# How a person here would really ask. Without examples the model translated the
# English description word for word, which read oddly in Tamil and Tanglish.
EXAMPLE_QUESTIONS: dict[str, dict[Language, tuple[str, str]]] = {
    "payment_identifier": {"english": ("Whose account does the money go to?", "Which number is it for GPay?"),
                           "tanglish": ("Panam yaaruku pogum?", "GPay number enna?"),
                           "tamil": ("பணம் யாருக்கு போகும்?", "GPay நம்பர் என்ன?")},
    "alternate_contact": {"english": ("Do you have any other number?", "Are you on WhatsApp?"),
                          "tanglish": ("Vera number irukka?", "WhatsApp la irukeengala?"),
                          "tamil": ("வேற நம்பர் இருக்கா?", "வாட்ஸ்அப்ல இருக்கீங்களா?")},
    "platform_or_website": {"english": ("Which app is this?", "What is the website name?"),
                            "tanglish": ("Idhu endha app?", "Website peru enna?"),
                            "tamil": ("இது எந்த ஆப்?", "வெப்சைட் பேரு என்ன?")},
    "operator_names": {"english": ("May I know your name?", "Which company is this?"),
                       "tanglish": ("Neenga yaaru?", "Idhu endha company?"),
                       "tamil": ("நீங்க யாரு?", "இது எந்த கம்பெனி?")},
    "claimed_location": {"english": ("Where is your office?", "Which area are you from?"),
                         "tanglish": ("Unga office enga iruku?", "Neenga endha ooru?"),
                         "tamil": ("உங்க ஆபீஸ் எங்க இருக்கு?", "நீங்க எந்த ஊரு?")},
}


def objectives_hint(missing: Sequence[str], language: Language | None = None) -> str | None:
    """System-prompt line steering the reply toward the first unknown ledger slot."""
    if not missing:
        return None
    hint = (f"In this reply, react briefly to what they just said, then find out {SLOT_PHRASES[missing[0]]}. "
            "Make that the only question, asked the way this person would ask it")
    if language is None:
        return hint + "."
    first, second = EXAMPLE_QUESTIONS[missing[0]][language]
    if language == "english":
        return f'{hint}, for example "{first}" or "{second}". Fit the wording to this chat.'
    return f'{hint}. Use one of these questions almost word for word: "{first}" or "{second}".'


def _lesson_line(lesson: Lesson) -> str:
    line = f'- The officer wrote: "{lesson.better}"' if lesson.better else f'- Rejected: "{lesson.draft}"'
    return line + (f" Reason: {lesson.note}" if lesson.note else "")


def turn_hint(missing: Sequence[str] | None, plan: TurnPlan | None = None,
              language: Language | None = None) -> str | None:
    """The planner's guidance when it chose a move other than a question; otherwise
    a question about the first unknown slot."""
    lessons = plan.lessons if plan is not None else ()
    if plan is not None and plan.guidance:
        hint = plan.guidance
    else:  # an officer's own wording replaces the example questions
        hint = objectives_hint(missing or [], None if any(x.better for x in lessons) else language)
    if lessons:
        hint = "\n".join([hint] * bool(hint) + ["An officer corrected earlier replies like this one. Write the way the "
                         "officer does, adapted to this chat:", *map(_lesson_line, lessons)])
    if plan is not None and plan.detail:
        aside = (f'Somewhere in this reply say, in these words: "{plan.detail}". It is invented and only explains '
                 "why you are slow to answer. Still react to their message, in two short sentences at most.")
        hint = f"{aside}\n{hint}" if hint else aside
    return hint


def build_messages(turns: Sequence[Turn], persona: str, hint: str | None = None) -> list[dict[str, str]]:
    language = reply_language(turns)
    system = "\n\n".join(part for part in (persona, hint, LANGUAGE_RULES[language] if language else None) if part)
    messages = [{"role": "system", "content": system}]
    for t in turns:
        role = _ROLE[t["role"]]
        if messages[-1]["role"] == role:  # some models answer nothing to two user messages in a row
            messages[-1]["content"] += "\n" + t["text"]
        else:
            messages.append({"role": role, "content": t["text"]})
    return messages

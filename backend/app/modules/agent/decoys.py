"""Marked details: a small invented fact that one conversation, and no other, is told.

If another account later repeats it, the two are probably sharing what victims tell
them, even when they use different UPI IDs and phone numbers. Every detail is a
made-up shop of the persona's cousin: a town and an unusual trade. A repeat needs
both parts, in any of the three languages. It is a lead for the officer, not proof.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.modules.agent.languages import Language

# key -> (English, Tamil, pattern). None is a persona's home town or a city the
# contradiction rules look for. Patterns stop before the Tamil case endings.
TOWNS: dict[str, tuple[str, str, str]] = {
    "karur": ("Karur", "கரூர்", r"\bkaroo?r|\bkarur|கரூர"),
    "namakkal": ("Namakkal", "நாமக்கல்", r"\bnamm?akk?al|நாமக்க"),
    "dindigul": ("Dindigul", "திண்டுக்கல்", r"\bdind[iu]g[uk]l|\bdindukk?al|திண்டுக்க"),
    "pudukkottai": ("Pudukkottai", "புதுக்கோட்டை", r"\bpudh?uk+ott?ai|புதுக்கோட்ட"),
    "sivakasi": ("Sivakasi", "சிவகாசி", r"\bsivaka+si|சிவகாசி"),
    "virudhunagar": ("Virudhunagar", "விருதுநகர்", r"\bvirudh?unagar|விருதுநக"),
    "cuddalore": ("Cuddalore", "கடலூர்", r"\bcuddalore|\bkadalur|கடலூர"),
    "kumbakonam": ("Kumbakonam", "கும்பகோணம்", r"\bkumbakonam|கும்பகோண"),
    "perambalur": ("Perambalur", "பெரம்பலூர்", r"\bperambalur|பெரம்பலூர"),
    "dharmapuri": ("Dharmapuri", "தர்மபுரி", r"\bdh?armapuri|தர்மபுரி|தருமபுரி"),
    "krishnagiri": ("Krishnagiri", "கிருஷ்ணகிரி", r"\bkrish?nagiri|கிருஷ்ணகிரி"),
    "tenkasi": ("Tenkasi", "தென்காசி", r"\bth?enka+si|தென்காசி"),
    "pollachi": ("Pollachi", "பொள்ளாச்சி", r"\bpolla+chi|பொள்ளாச்சி"),
    "karaikudi": ("Karaikudi", "காரைக்குடி", r"\bkaraikk?udi|காரைக்குடி"),
    "ramanathapuram": ("Ramanathapuram", "ராமநாதபுரம்", r"\bramanathapuram|\bramnad|ராமநாதபுர"),
    "ariyalur": ("Ariyalur", "அரியலூர்", r"\bariyalur|அரியலூர"),
}
# key -> (English, Tanglish, Tamil, pattern). Unusual trades keep chance matches rare.
TRADES: dict[str, tuple[str, str, str, str]] = {
    "pickle": ("pickle shop", "oorugai kadai", "ஊறுகாய் கடை", r"\bpickles?\b|\boo?rug+ai|\boo?rukai|ஊறுகா"),
    "fishtank": ("fish tank shop", "fish tank kadai", "மீன் தொட்டி கடை", r"\bfish ?tank|\baquarium|மீன் ?தொட்டி"),
    "bangle": ("bangle shop", "valaiyal kadai", "வளையல் கடை", r"\bbangles?\b|\bvalai?yal|வளைய"),
    "umbrella": ("umbrella repair shop", "kudai repair kadai", "குடை ரிப்பேர் கடை", r"\bumbrella|\bkudai\b|குடை"),
    "watch": ("watch repair shop", "watch repair kadai", "வாட்ச் ரிப்பேர் கடை",
              r"\bwatch (?:repair|shop|kadai)|வாட்ச்"),
    "binding": ("book binding shop", "book binding kadai", "புக் பைண்டிங் கடை", r"\bbook ?binding|பைண்டிங்"),
    "candle": ("candle shop", "mezhuguvathi kadai", "மெழுகுவர்த்தி கடை", r"\bcandles?\b|\bmezhugu|மெழுகு"),
    "nursery": ("plant nursery", "chedi nursery", "செடி நர்சரி", r"\bnursery|நர்சரி"),
}
_TOWN_RE = {key: re.compile(row[-1], re.IGNORECASE) for key, row in TOWNS.items()}
_TRADE_RE = {key: re.compile(row[-1], re.IGNORECASE) for key, row in TRADES.items()}


@dataclass(frozen=True)
class MarkedDetail:
    town: str
    trade: str

    @property
    def id(self) -> str:
        return f"{self.town}-{self.trade}"

    def phrase(self) -> str:
        """The detail in English, for the officer."""
        return f"my cousin's {TRADES[self.trade][0]} near {TOWNS[self.town][0]} bus stand"

    def aside(self, language: Language) -> str:
        """A sentence that gives the detail a reason to come up: being there, a bit busy."""
        town, town_ta, _ = TOWNS[self.town]
        _, trade_tanglish, trade_ta, _ = TRADES[self.trade]
        return {"english": f"I'm at {self.phrase()} now, little busy",
                "tanglish": f"Ippo {town} bus stand kitta en cousin oda {trade_tanglish} la iruken, konjam busy",
                "tamil": f"இப்போ {town_ta} பஸ் ஸ்டாண்ட் கிட்ட என் கசினோட {trade_ta}ல இருக்கேன், கொஞ்சம் பிஸி"}[language]

    def find(self, text: str) -> str | None:
        """The part of ``text`` that repeats this detail, or None unless both halves are there."""
        town, trade = _TOWN_RE[self.town].search(text), _TRADE_RE[self.trade].search(text)
        if town is None or trade is None:
            return None
        return " ".join(text[min(town.start(), trade.start()):max(town.end(), trade.end())].split())

    def touches(self, text: str) -> bool:
        """Either half is already in ``text``, so a repeat there would prove little."""
        return bool(_TOWN_RE[self.town].search(text) or _TRADE_RE[self.trade].search(text))


DETAILS: tuple[MarkedDetail, ...] = tuple(MarkedDetail(town, trade) for town in TOWNS for trade in TRADES)
DETAIL_BY_ID = {d.id: d for d in DETAILS}

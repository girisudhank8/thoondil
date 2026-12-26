"""Raises a lead when two different conversations share a value. Saved in SQLite."""
import hashlib
import sqlite3
from typing import NamedTuple
from urllib.parse import urlsplit

CAVEAT = (
    "Lead only: two conversations mention the same value. "
    "This does not show they are the same person or who that person is."
)
DETAIL_CAVEAT = (
    "Lead only, not proof: we invented this detail and told it to only one of these accounts, and the other repeated it. "
    "They may share what victims tell them. This does not show they are the same person or who that person is."
)
STRENGTH = {"upi_id": "strong", "phone": "medium", "bank_account": "strong", "email": "medium", "url": "weak"}
# Links everyone shares; matching on them is noise.
COMMON_HOSTS = {"google.com", "youtube.com", "youtu.be", "facebook.com", "instagram.com", "whatsapp.com"}


class Hit(NamedTuple):
    hit_id: str
    type: str
    value_norm: str
    conversations: tuple[str, str]
    strength: str
    caveat: str = CAVEAT


def make_hit(one: str, other: str, kind: str, value: str, simulated: bool, strength: str, caveat: str = CAVEAT) -> Hit:
    """The same pair and value always get the same ``hit_id``."""
    pair = tuple(sorted((one, other)))
    key = "\x1f".join((*pair, kind, value, str(simulated)))
    return Hit("hit-" + hashlib.sha256(key.encode()).hexdigest()[:32], kind, value, pair, strength, caveat)


class Index:
    def __init__(self, path: str = ":memory:"):
        self._db = sqlite3.connect(path)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS seen (simulated INT, kind TEXT, value TEXT, "
            "conversation TEXT, PRIMARY KEY (simulated, kind, value, conversation))"
        )

    def add(self, conversation_id: str, kind: str, value_norm: str, simulated: bool) -> list[Hit]:
        with self._db:
            self._db.execute(
                "INSERT OR IGNORE INTO seen VALUES (?,?,?,?)",
                (simulated, kind, value_norm, conversation_id),
            )
        # An IFSC code names a bank branch that many people share.
        if kind == "ifsc":
            return []
        if kind == "url" and (urlsplit(value_norm).hostname or "").removeprefix("www.") in COMMON_HOSTS:
            return []
        others = self._db.execute(
            "SELECT conversation FROM seen WHERE simulated=? AND kind=? AND value=? "
            "AND conversation!=? ORDER BY conversation",
            (simulated, kind, value_norm, conversation_id),
        )
        return [make_hit(conversation_id, other, kind, value_norm, simulated, STRENGTH.get(kind, "weak"))
                for (other,) in others]

    def profile(self, conversation_id: str) -> dict[str, list[str]]:
        """Every value seen in one conversation, grouped by type."""
        out: dict[str, list[str]] = {}
        for kind, value in self._db.execute(
            "SELECT kind, value FROM seen WHERE conversation=? ORDER BY kind, value", (conversation_id,)
        ):
            out.setdefault(kind, []).append(value)
        return out

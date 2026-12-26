"""Raises a lead when two different conversations share a value. Saved in SQLite."""
import hashlib
import sqlite3
from typing import NamedTuple
from urllib.parse import urlsplit

CAVEAT = (
    "Lead only: two conversations mention the same value. "
    "This does not show they are the same person or who that person is."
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
        hits = []
        for (other,) in others:
            pair = tuple(sorted((conversation_id, other)))
            key = "\x1f".join((*pair, kind, value_norm, str(simulated)))
            hit_id = "hit-" + hashlib.sha256(key.encode()).hexdigest()[:32]
            hits.append(Hit(hit_id, kind, value_norm, pair, STRENGTH.get(kind, "weak")))
        return hits

    def profile(self, conversation_id: str) -> dict[str, list[str]]:
        """Every value seen in one conversation, grouped by type."""
        out: dict[str, list[str]] = {}
        for kind, value in self._db.execute(
            "SELECT kind, value FROM seen WHERE conversation=? ORDER BY kind, value", (conversation_id,)
        ):
            out.setdefault(kind, []).append(value)
        return out

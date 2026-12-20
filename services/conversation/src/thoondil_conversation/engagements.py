"""Engagement records as Module 2 sees them: id, case, lifecycle state.

Module 4 owns the ``engagements`` table; Module 2 reads the state before every
draft and dispatch, and the console moves it with pause/resume commands.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Protocol

import psycopg

from thoondil_contracts import EngagementState, InvalidTransition, transition


@dataclass(frozen=True)
class EngagementRow:
    id: str
    case_ref: str
    state: EngagementState
    target: str | None = None
    platform: str | None = None


class EngagementRepo(Protocol):
    def get_state(self, engagement_id: str) -> EngagementState | None: ...
    def get(self, engagement_id: str) -> EngagementRow | None: ...
    def list_all(self) -> list[EngagementRow]: ...
    def set_state(self, engagement_id: str, new: EngagementState) -> EngagementRow: ...
    def upsert(self, row: EngagementRow) -> None: ...


class InMemoryEngagementRepo:
    def __init__(self, rows: Iterable[EngagementRow] = ()) -> None:
        self._rows: dict[str, EngagementRow] = {row.id: row for row in rows}

    def get_state(self, engagement_id: str) -> EngagementState | None:
        row = self._rows.get(engagement_id)
        return row.state if row else None

    def get(self, engagement_id: str) -> EngagementRow | None:
        return self._rows.get(engagement_id)

    def list_all(self) -> list[EngagementRow]:
        return list(self._rows.values())

    def set_state(self, engagement_id: str, new: EngagementState) -> EngagementRow:
        row = self._rows[engagement_id]
        transition(row.state, new)
        self._rows[engagement_id] = row = replace(row, state=new)
        return row

    def upsert(self, row: EngagementRow) -> None:
        self._rows[row.id] = row


_COLUMNS = "id, case_ref, state, target, platform"


def _row(rec: tuple) -> EngagementRow:
    return EngagementRow(rec[0], rec[1], EngagementState(rec[2]), rec[3], rec[4])


class PostgresEngagementRepo:
    """Reads and writes the provisional ``engagements`` table (infra/postgres/init.sql)."""

    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(self._conninfo, autocommit=True)

    def get_state(self, engagement_id: str) -> EngagementState | None:
        row = self.get(engagement_id)
        return row.state if row else None

    def get(self, engagement_id: str) -> EngagementRow | None:
        with self._connect() as conn:
            rec = conn.execute(
                f"SELECT {_COLUMNS} FROM engagements WHERE id = %s", (engagement_id,)
            ).fetchone()
        return _row(rec) if rec else None

    def list_all(self) -> list[EngagementRow]:
        with self._connect() as conn:
            recs = conn.execute(f"SELECT {_COLUMNS} FROM engagements ORDER BY id").fetchall()
        return [_row(rec) for rec in recs]

    def set_state(self, engagement_id: str, new: EngagementState) -> EngagementRow:
        current = self.get(engagement_id)
        if current is None:
            raise KeyError(engagement_id)
        transition(current.state, new)
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE engagements SET state = %s, updated_at = now() "
                "WHERE id = %s AND state = %s",
                (new.value, engagement_id, current.state.value),
            )
            if cur.rowcount == 0:
                raise InvalidTransition(f"{engagement_id} changed state concurrently")
        return replace(current, state=new)

    def upsert(self, row: EngagementRow) -> None:
        with self._connect() as conn:
            conn.execute(
                f"INSERT INTO engagements ({_COLUMNS}) VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (id) DO UPDATE SET case_ref = EXCLUDED.case_ref, "
                "state = EXCLUDED.state, target = EXCLUDED.target, "
                "platform = EXCLUDED.platform, updated_at = now()",
                (row.id, row.case_ref, row.state.value, row.target, row.platform),
            )

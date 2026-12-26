"""Redis Streams consumer for the conversation agent.

Reads the given streams in one consumer group and passes each entry to a
handler. An entry is acked only after the handler returns (or it was
dead-lettered). Retryable failures leave it pending:

- the drafter is down or over its limit: only that entry waits for its retry
  time, so approvals, case.control and other chats go on;
- Redis or Postgres is unreachable: nothing would work, so the runner backs off.

``run_once`` reads this consumer's pending entries that are due, then new ones.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import psycopg
import redis

from app.config import Settings
from app.modules.agent.drafter import DrafterError

log = logging.getLogger(__name__)

DEADLETTER = "deadletter.conversation"
Handler = Callable[[str, Mapping], str]
RETRYABLE = (DrafterError, redis.ConnectionError, redis.TimeoutError, psycopg.OperationalError)
MAX_RETRY_WAIT_S = 300  # unless the model's host asks for longer


def _text(value: Any) -> str:
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)


class Runner:
    def __init__(
        self,
        r: redis.Redis,
        handler: Handler,
        streams: Sequence[str],
        settings: Settings,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._r = r
        self._handler = handler
        self._streams = tuple(streams)
        self._settings = settings
        self._sleep = sleep
        self.clock = clock
        # Entries the drafter failed on: (stream, entry id) -> (failures, when to try again).
        # Only in memory, so a restart tries them all at once.
        self._waiting: dict[tuple[str, str], tuple[int, float]] = {}
        self._group = settings.consumer_group
        self._consumer = settings.consumer_name

    def ensure_groups(self) -> None:
        for stream in self._streams:
            try:
                self._r.xgroup_create(stream, self._group, id="0", mkstream=True)
            except redis.ResponseError as exc:
                if "BUSYGROUP" not in str(exc):
                    raise

    def _read(self, after: Mapping[str, str], block: int | None = None) -> list[tuple[str, list]]:
        resp = self._r.xreadgroup(self._group, self._consumer, dict(after), count=10, block=block)
        return [(_text(stream), entries) for stream, entries in resp or [] if entries]

    def _due(self) -> list[tuple[str, list]]:
        """The first page of this consumer's pending entries that need not wait any longer."""
        now, after = self.clock(), dict.fromkeys(self._streams, "0")
        while after:
            page = self._read(after)
            due = [(s, [e for e in entries if self._waiting.get((s, _text(e[0])), (0, now))[1] <= now])
                   for s, entries in page]
            if any(entries for _, entries in due):
                return due
            after = {s: _text(entries[-1][0]) for s, entries in page}
        return []

    def _ack(self, stream: str, entry_id: str) -> None:
        self._r.xack(stream, self._group, entry_id)
        self._waiting.pop((stream, entry_id), None)

    def _wait(self, stream: str, entry_id: str, exc: DrafterError) -> None:
        failures = self._waiting.get((stream, entry_id), (0, 0.0))[0] + 1
        wait = exc.retry_after_s
        if wait is None:  # longer each time: every try can use up a request of the daily limit
            wait = min(self._settings.retry_backoff_s * 2 ** min(failures - 1, 10), MAX_RETRY_WAIT_S)
        self._waiting[stream, entry_id] = (failures, self.clock() + wait)
        log.warning("no draft for %s %s: %s; trying again in %.0f s", stream, entry_id, exc, wait)

    def _dead_letter(self, stream: str, entry_id: str, fields: dict | None, error: str) -> None:
        payload = ""
        if fields:
            payload = _text(fields.get("payload", fields.get(b"payload", "")))
        self._r.xadd(
            DEADLETTER,
            {"stream": stream, "entry_id": entry_id, "error": error[:2000], "payload": payload},
        )

    def run_once(self) -> int:
        """Process one batch: own pending entries that are due, then new ones.
        Returns how many entries were acked."""
        batch = self._due()
        batch += self._read(dict.fromkeys(self._streams, ">"), None if batch else self._settings.block_ms)
        acked = 0
        for stream, entries in batch:
            for entry_id, fields in entries:
                entry_id = _text(entry_id)
                if not fields:  # entry deleted from the stream after delivery
                    self._ack(stream, entry_id)
                    acked += 1
                    continue
                try:
                    outcome = self._handler(stream, fields)
                except DrafterError as exc:
                    self._wait(stream, entry_id, exc)
                    continue
                except RETRYABLE as exc:
                    log.warning("retryable failure on %s %s: %s; backing off %ss",
                                stream, entry_id, exc, self._settings.retry_backoff_s)
                    self._sleep(self._settings.retry_backoff_s)
                    return acked
                except Exception as exc:  # contract errors and bugs: never crash-loop
                    log.error("dead-lettering %s %s: %s", stream, entry_id, exc)
                    self._dead_letter(stream, entry_id, fields, f"{type(exc).__name__}: {exc}")
                else:
                    log.info("%s %s -> %s", stream, entry_id, outcome)
                self._ack(stream, entry_id)
                acked += 1
        return acked

    def run_forever(self, stop: threading.Event | None = None) -> None:
        stop = stop or threading.Event()
        log.info("runner started (group=%s consumer=%s streams=%s)",
                 self._group, self._consumer, ",".join(self._streams))
        while not stop.is_set():
            try:
                acked = self.run_once()
            except (redis.ConnectionError, redis.TimeoutError) as exc:
                log.warning("redis unavailable: %s; retrying in %ss", exc, self._settings.retry_backoff_s)
                self._sleep(self._settings.retry_backoff_s)
                continue
            if acked == 0 and self._settings.block_ms is None:
                self._sleep(self._settings.idle_sleep_s)

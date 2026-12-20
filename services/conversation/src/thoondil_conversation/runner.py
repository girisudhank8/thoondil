"""Redis Streams consumer for the conversation agent.

Reads ``msg.inbound`` and ``draft.decision`` in one consumer group. An entry is
acked only after the graph has handled it (or it was dead-lettered). Retryable
failures (drafter down, Redis or Postgres unreachable) leave it pending: the
next ``run_once`` re-reads this consumer's pending entries first.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

import psycopg
import redis
from langgraph.graph.state import CompiledStateGraph

from thoondil_contracts import DraftDecision, NormalizedMessage, decode, topics
from thoondil_conversation.config import Settings
from thoondil_conversation.drafter import DrafterError
from thoondil_conversation.graph import handle_decision, handle_inbound

log = logging.getLogger(__name__)

DEADLETTER = "deadletter.conversation"
STREAMS = (topics.MSG_INBOUND, topics.DRAFT_DECISION)
RETRYABLE = (DrafterError, redis.ConnectionError, redis.TimeoutError, psycopg.OperationalError)


def _text(value: Any) -> str:
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)


class Runner:
    def __init__(
        self,
        r: redis.Redis,
        graph: CompiledStateGraph,
        settings: Settings,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._r = r
        self._graph = graph
        self._settings = settings
        self._sleep = sleep
        self._group = settings.consumer_group
        self._consumer = settings.consumer_name

    def ensure_groups(self) -> None:
        for stream in STREAMS:
            try:
                self._r.xgroup_create(stream, self._group, id="0", mkstream=True)
            except redis.ResponseError as exc:
                if "BUSYGROUP" not in str(exc):
                    raise

    def _read(self, last_id: str, block: int | None) -> list[tuple[str, list]]:
        resp = self._r.xreadgroup(
            self._group, self._consumer, {s: last_id for s in STREAMS}, count=10, block=block
        )
        return [(_text(stream), entries) for stream, entries in resp or []]

    def _ack(self, stream: str, entry_id: str) -> None:
        self._r.xack(stream, self._group, entry_id)

    def _dead_letter(self, stream: str, entry_id: str, fields: dict | None, error: str) -> None:
        payload = ""
        if fields:
            payload = _text(fields.get("payload", fields.get(b"payload", "")))
        self._r.xadd(
            DEADLETTER,
            {"stream": stream, "entry_id": entry_id, "error": error[:2000], "payload": payload},
        )

    def _handle(self, stream: str, fields: dict) -> str:
        if stream == topics.MSG_INBOUND:
            return handle_inbound(self._graph, decode(fields, NormalizedMessage))
        return handle_decision(self._graph, decode(fields, DraftDecision))

    def run_once(self) -> int:
        """Process one batch: own pending entries first, else new ones.
        Returns how many entries were acked."""
        batch = [(s, e) for s, e in self._read("0", None) if e]
        if not batch:
            batch = self._read(">", self._settings.block_ms)
        acked = 0
        for stream, entries in batch:
            for entry_id, fields in entries:
                entry_id = _text(entry_id)
                if not fields:  # entry deleted from the stream after delivery
                    self._ack(stream, entry_id)
                    acked += 1
                    continue
                try:
                    outcome = self._handle(stream, fields)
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
        log.info("conversation runner started (group=%s consumer=%s)", self._group, self._consumer)
        while not stop.is_set():
            try:
                acked = self.run_once()
            except (redis.ConnectionError, redis.TimeoutError) as exc:
                log.warning("redis unavailable: %s; retrying in %ss", exc, self._settings.retry_backoff_s)
                self._sleep(self._settings.retry_backoff_s)
                continue
            if acked == 0 and self._settings.block_ms is None:
                self._sleep(self._settings.idle_sleep_s)

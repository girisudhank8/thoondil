"""Outbound port: where the agent publishes drafts and approved requests."""

from __future__ import annotations

from typing import Protocol

import redis

from thoondil_contracts import WireModel, encode


class Publisher(Protocol):
    def publish(self, topic: str, model: WireModel) -> str: ...


class RedisPublisher:
    def __init__(self, r: redis.Redis) -> None:
        self._r = r

    def publish(self, topic: str, model: WireModel) -> str:
        entry_id = self._r.xadd(topic, encode(model))
        return entry_id.decode() if isinstance(entry_id, bytes) else entry_id


class RecordingPublisher:
    """Test and dry-run double: remembers what would have been published."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, WireModel]] = []

    def publish(self, topic: str, model: WireModel) -> str:
        self.sent.append((topic, model))
        return f"{len(self.sent)}-0"

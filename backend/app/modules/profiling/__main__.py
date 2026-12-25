"""Module 3: ``python -m app.modules.profiling`` (from ``backend/``) reads suspect messages
and publishes indicators and matches. The index is kept in ``profiling.db``."""

from __future__ import annotations

import logging

import redis

from app.config import Settings
from app.modules.agent.runner import Runner
from app.modules.profiling.correlate import Index
from app.modules.profiling.service import ProfilingService
from app.schemas import topics


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = Settings()
    r = redis.Redis.from_url(settings.redis_url, decode_responses=True)
    runner = Runner(r, ProfilingService(r, Index("profiling.db")).handle, (topics.MSG_INBOUND,),
                    settings.model_copy(update={"consumer_group": "profiling"}))
    runner.ensure_groups()
    try:
        runner.run_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

"""Module 1: ``python -m app.modules.connectors`` (from ``backend/``) runs the Telegram bot.

Set TELEGRAM_BOT_TOKEN and TELEGRAM_ENGAGEMENT_ID in ``backend/.env``. The
engagement must already exist (``python -m app seed-engagement``).
"""

from __future__ import annotations

import logging
import threading

import redis
from pydantic import SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.api.deps import utcnow
from app.config import Settings
from app.models.engagement import PostgresEngagementRepo
from app.modules.agent.runner import Runner
from app.modules.connectors.outbox import Outbox, SendFailed
from app.modules.connectors.speech import make_speech
from app.modules.connectors.telegram import PLATFORM, BotApi, TelegramConnector
from app.schemas import topics

log = logging.getLogger(__name__)


class TelegramSettings(BaseSettings):
    # hide_input_in_errors: pydantic would otherwise print the token when another setting is missing
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_prefix="TELEGRAM_",
                                      env_ignore_empty=True, hide_input_in_errors=True)

    bot_token: SecretStr
    engagement_id: str


def receive_forever(connector: TelegramConnector, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            connector.poll(wait_s=25)
        except (SendFailed, redis.RedisError) as exc:
            log.warning("could not read from Telegram: %s; trying again in 5s", exc)
            stop.wait(5)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs URLs, and ours hold the token
    try:
        telegram = TelegramSettings()
    except ValidationError as exc:
        names = ", ".join(f"TELEGRAM_{e['loc'][0]}".upper() for e in exc.errors())
        raise SystemExit(f"set {names} in backend/.env") from None
    settings = Settings()
    try:
        speech = make_speech(settings)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    r = redis.Redis.from_url(settings.redis_url, decode_responses=True)
    repo = PostgresEngagementRepo(settings.database_url)
    engagement = repo.get(telegram.engagement_id)
    if engagement is None:
        raise SystemExit(f"engagement {telegram.engagement_id!r} does not exist; seed it first")
    try:
        connector = TelegramConnector(r, BotApi(telegram.bot_token.get_secret_value()), engagement,
                                      clock=utcnow, speech=speech)
    except SendFailed as exc:
        raise SystemExit(f"could not start the Telegram bot ({exc}); check TELEGRAM_BOT_TOKEN in "
                         "backend/.env and this computer's internet") from None
    outbox = Outbox(r, repo, PLATFORM, send=connector.send, knows=connector.knows, clock=utcnow)
    runner = Runner(r, outbox.handle, (topics.MSG_OUTBOUND_REQUEST,),
                    settings.model_copy(update={"consumer_group": "connector-telegram"}))
    runner.ensure_groups()
    stop = threading.Event()
    threading.Thread(target=receive_forever, args=(connector, stop), daemon=True).start()
    try:
        runner.run_forever(stop)
    except KeyboardInterrupt:
        stop.set()


if __name__ == "__main__":
    main()

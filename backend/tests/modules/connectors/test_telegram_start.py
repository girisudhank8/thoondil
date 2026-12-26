"""Starting the bot with a missing or wrong setting: say what to fix, and never show the token."""

import httpx
import pytest
from pydantic import ValidationError

from app.modules.connectors import __main__ as start
from app.modules.connectors.telegram import BotApi

TOKEN = "1234567890:MADE-UP-TOKEN"


@pytest.fixture(autouse=True)
def no_env_file(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_ENGAGEMENT_ID", raising=False)


def test_empty_settings_are_named(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")  # as in .env.example
    with pytest.raises(SystemExit, match="TELEGRAM_BOT_TOKEN, TELEGRAM_ENGAGEMENT_ID"):
        start.main()


def test_settings_error_does_not_show_the_token(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    with pytest.raises(ValidationError) as err:
        start.TelegramSettings()
    assert "MADE-UP" not in str(err.value)


def test_refused_token_stops_with_telegrams_reason(monkeypatch, r, repo):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_ENGAGEMENT_ID", "eng_1")
    monkeypatch.setattr(start, "PostgresEngagementRepo", lambda url: repo)
    monkeypatch.setattr(start.redis.Redis, "from_url", lambda *a, **k: r)
    refuse = httpx.MockTransport(lambda req: httpx.Response(401, json={"ok": False, "description": "Unauthorized"}))
    monkeypatch.setattr(start, "BotApi", lambda token: BotApi(token, httpx.Client(transport=refuse)))
    with pytest.raises(SystemExit, match="Unauthorized") as err:
        start.main()
    assert "MADE-UP" not in str(err.value)

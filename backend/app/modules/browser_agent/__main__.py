"""Module 4: ``python -m app.modules.browser_agent <command>`` (from ``backend/``).

  demo          dashboard API with the simulated sample case, in memory (no Docker, no LLM)
  demo --shop   the same, plus the browser agent chatting in Shop C on this computer
  run           live browser agent on Redis and Postgres. Set WEBSITE_ENGAGEMENT_ID in .env;
                the engagement's target is the only address the browser may open.
"""

from __future__ import annotations

import argparse
import logging
import os
import threading
from pathlib import Path

import redis
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.api.deps import utcnow
from app.config import Settings
from app.models.engagement import EngagementRepo, EngagementRow, PostgresEngagementRepo
from app.modules.agent.runner import RETRYABLE, Runner
from app.schemas import TERMINAL_STATES, EngagementState, topics

log = logging.getLogger(__name__)
SHOP_C = "http://127.0.0.1:8770"
DEMO_CODE = "thoondil-demo"
OPEN_STATES = {EngagementState.ACTIVE, EngagementState.PAUSED, EngagementState.TAKEN_OVER}


class WebsiteSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_prefix="WEBSITE_")

    engagement_id: str = ""
    headless: bool = False
    data_dir: Path = Path(".browser_agent")  # browser profile and evidence, ignored by git


def approved_engagement(repo: EngagementRepo, engagement_id: str) -> EngagementRow:
    """The engagement, if an officer has approved it and it names a website."""
    row = repo.get(engagement_id)
    if row is None:
        raise SystemExit(f"engagement {engagement_id!r} does not exist; seed it first")
    if row.platform != "website" or not (row.target or "").startswith(("http://", "https://")):
        raise SystemExit(f"{row.id} needs platform 'website' and the shop's address as its target")
    if row.state not in OPEN_STATES:
        raise SystemExit(f"{row.id} is {row.state.value}; the browser opens only approved engagements")
    return row


def run_agent(r: redis.Redis, repo: EngagementRepo, engagement: EngagementRow,
              options: WebsiteSettings) -> None:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    from app.modules.browser_agent.agent import WebsiteAgent
    from app.modules.browser_agent.shop import ShopChat

    home = options.data_dir / engagement.id
    with sync_playwright() as p, ShopChat(p, engagement.target, home / "profile",
                                          headless=options.headless) as chat:
        agent = WebsiteAgent(r, repo, engagement, chat, home / "evidence", clock=utcnow)
        # block_ms=None: the browser needs its turn, so this loop must not sit waiting on Redis
        runner = Runner(r, agent.outbox.handle, (topics.MSG_OUTBOUND_REQUEST,), Settings().model_copy(
            update={"consumer_group": "agent-website", "block_ms": None}))
        runner.ensure_groups()
        while not chat.page.is_closed():
            try:
                if repo.get_state(engagement.id) in TERMINAL_STATES:
                    log.info("%s has ended; closing the browser", engagement.id)
                    return
                agent.poll()
                runner.run_once()
                chat.wait(500)
            except RETRYABLE as exc:
                log.warning("Redis or Postgres is unavailable: %s", exc)
                chat.wait(5000)
            except PlaywrightError as exc:
                if chat.page.is_closed():
                    break
                log.warning("the page did not respond: %s", exc.message.splitlines()[0])
                chat.wait(1000)
        log.warning("the browser window was closed; the agent has ended")


def cmd_demo(args: argparse.Namespace) -> None:
    import uvicorn

    from app.modules.browser_agent.demo_case import build_demo

    os.environ.setdefault("DASHBOARD_ACCESS_CODE", DEMO_CODE)
    app, *runners = build_demo()
    for runner in runners:
        threading.Thread(target=runner.run_forever, daemon=True).start()
    if args.shop:
        repo = app.state.repo
        repo.upsert(EngagementRow("eng_shop_c", "TNCCPS/2026/0142", EngagementState.ACTIVE,
                                  target=SHOP_C, platform="website"))
        threading.Thread(target=run_agent, daemon=True, args=(
            app.state.redis, repo, repo.get("eng_shop_c"), WebsiteSettings())).start()
    print(f"Sample case on http://127.0.0.1:{args.port} (officer console). Dashboard: npm run dev "
          f"in frontend/, then http://localhost:5173, access code {DEMO_CODE}")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


def cmd_run(args: argparse.Namespace) -> None:
    settings, options = Settings(), WebsiteSettings()
    repo = PostgresEngagementRepo(settings.database_url)
    engagement = approved_engagement(repo, options.engagement_id)
    run_agent(redis.Redis.from_url(settings.redis_url, decode_responses=True), repo, engagement,
              options)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="python -m app.modules.browser_agent",
                                     description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("demo")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--shop", action="store_true",
                   help="also chat in Shop C (start test_shops/shop_c/app.py first)")
    p.set_defaults(func=cmd_demo)
    sub.add_parser("run").set_defaults(func=cmd_run)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

"""Command line: ``python -m app <command>``.

  dev               console + agent + stub drafter + DEV stand-in extractor, in-memory
                    (no Docker, no LLM)
  run               live agent: Redis + Postgres checkpointer + configured drafter
  console           live officer console over Redis + Postgres
  seed-engagement   create or update an engagement row (Postgres)
  set-state         move an engagement to a new state (Postgres, transition-checked)
  eval              reply-quality check on fixed scam openers (stub, groq or ollama)
"""

from __future__ import annotations

import argparse
import logging
import sys
import threading

from fastapi import FastAPI
from langgraph.checkpoint.memory import InMemorySaver

from app.schemas import EngagementState, topics
from app.config import Settings
from app.modules.profiling.devextract import DevExtractor
from app.modules.agent.drafter import DrafterError, StubDrafter, make_drafter
from app.models.engagement import EngagementRow, PostgresEngagementRepo
from app.modules.agent.graph import AgentDeps, build_graph
from app.modules.agent.ports import RedisPublisher
from app.modules.agent.runner import Runner
from app.modules.agent.service import ConversationService
from app.modules.agent.stores import (
    RedisCapabilityStore,
    RedisConversationIndex,
    RedisDecoyStore,
    RedisLedgerStore,
    RedisManualTurnStore,
    RedisPersonaStore,
)

STATES = [s.value for s in EngagementState]


def build_dev(seed: bool = True) -> tuple[FastAPI, Runner, Runner]:
    """In-memory console, agent and DEV stand-in extractor sharing one fake Redis;
    nothing heavy runs. Returns (app, agent_runner, extractor_runner)."""
    from app.modules.agent.dev import create_dev_app, seed_demo_inbound

    app = create_dev_app(seed_demo=False)
    settings = Settings(_env_file=None, drafter="stub", block_ms=None, consumer_name="dev")
    publisher = RedisPublisher(app.state.redis)
    ledger = RedisLedgerStore(app.state.redis)
    capabilities = RedisCapabilityStore(app.state.redis)
    manual = RedisManualTurnStore(app.state.redis)
    deps = AgentDeps(
        drafter=StubDrafter(),
        engagements=app.state.repo,
        publisher=publisher,
        max_draft_chars=settings.max_draft_chars,
        ledger=ledger,
        capabilities=capabilities,
        manual=manual,
        personas=RedisPersonaStore(app.state.redis),
        decoys=RedisDecoyStore(app.state.redis),
    )
    service = ConversationService(build_graph(deps, InMemorySaver()), publisher, ledger=ledger,
                                  capabilities=capabilities, manual=manual,
                                  conversations=RedisConversationIndex(app.state.redis))
    app.state.agent_service = service
    runner = Runner(app.state.redis, service.handle, service.streams, settings)
    runner.ensure_groups()
    extractor = Runner(
        app.state.redis, DevExtractor(publisher).handle, (topics.MSG_INBOUND,),
        settings.model_copy(update={"consumer_group": "dev-extractor"}),
    )
    extractor.ensure_groups()
    if seed:
        seed_demo_inbound(app.state.redis)
    return app, runner, extractor


def cmd_dev(args: argparse.Namespace) -> int:
    import uvicorn

    app, runner, extractor = build_dev(seed=True)
    stop = threading.Event()
    threading.Thread(target=runner.run_forever, args=(stop,), daemon=True, name="runner").start()
    threading.Thread(target=extractor.run_forever, args=(stop,), daemon=True,
                     name="dev-extractor").start()
    print(f"Thoondil dev console: http://127.0.0.1:{args.port}  "
          "(in-memory, stub drafter, DEV stand-in extractor)")
    try:
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    finally:
        stop.set()
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    import redis
    from langgraph.checkpoint.postgres import PostgresSaver

    settings = Settings()
    drafter = make_drafter(settings)
    try:
        drafter.check_ready()
    except DrafterError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    r = redis.Redis.from_url(settings.redis_url, decode_responses=True)
    publisher = RedisPublisher(r)
    ledger = RedisLedgerStore(r)
    capabilities = RedisCapabilityStore(r)
    manual = RedisManualTurnStore(r)
    deps = AgentDeps(
        drafter=drafter,
        engagements=PostgresEngagementRepo(settings.database_url),
        publisher=publisher,
        max_draft_chars=settings.max_draft_chars,
        ledger=ledger,
        capabilities=capabilities,
        manual=manual,
        personas=RedisPersonaStore(r),
        decoys=RedisDecoyStore(r),
    )
    with PostgresSaver.from_conn_string(settings.database_url) as saver:
        saver.setup()
        service = ConversationService(build_graph(deps, saver), publisher, ledger=ledger,
                                  capabilities=capabilities, manual=manual,
                                  conversations=RedisConversationIndex(r))
        runner = Runner(r, service.handle, service.streams, settings)
        runner.ensure_groups()
        try:
            runner.run_forever()
        except KeyboardInterrupt:
            pass
    return 0


def cmd_console(args: argparse.Namespace) -> int:
    import redis
    import uvicorn

    from app.main import create_app

    settings = Settings()
    app = create_app(
        redis.Redis.from_url(settings.redis_url, decode_responses=True),
        PostgresEngagementRepo(settings.database_url),
        meta={"mode": "live", "drafter": settings.drafter},
    )
    port = args.port or settings.console_port
    print(f"Thoondil console: http://127.0.0.1:{port}")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


def cmd_seed_engagement(args: argparse.Namespace) -> int:
    repo = PostgresEngagementRepo(Settings().database_url)
    repo.upsert(EngagementRow(args.id, args.case_ref, EngagementState(args.state),
                              target=args.target, platform=args.platform))
    print(f"{args.id}: {args.state}")
    return 0


def cmd_set_state(args: argparse.Namespace) -> int:
    repo = PostgresEngagementRepo(Settings().database_url)
    row = repo.set_state(args.engagement_id, EngagementState(args.state))
    print(f"{row.id}: {row.state.value}")
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    from pathlib import Path

    from app.modules.agent.evals import load_scenarios, render_report, run_eval

    drafter = make_drafter(Settings(drafter=args.drafter))
    try:
        drafter.check_ready()
    except DrafterError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    report = render_report(run_eval(drafter, load_scenarios()), drafter.model_name)
    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(report)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("dev", help="in-memory console + agent + stub drafter")
    p.add_argument("--port", type=int, default=8765)
    p.set_defaults(func=cmd_dev)

    sub.add_parser("run", help="live agent").set_defaults(func=cmd_run)

    p = sub.add_parser("console", help="live officer console")
    p.add_argument("--port", type=int, default=None)
    p.set_defaults(func=cmd_console)

    p = sub.add_parser("seed-engagement", help="create or update an engagement")
    p.add_argument("--id", required=True)
    p.add_argument("--case-ref", required=True)
    p.add_argument("--state", choices=STATES, default="active")
    p.add_argument("--target")
    p.add_argument("--platform", default="simulator")
    p.set_defaults(func=cmd_seed_engagement)

    p = sub.add_parser("set-state", help="move an engagement to a new state")
    p.add_argument("engagement_id")
    p.add_argument("state", choices=STATES)
    p.set_defaults(func=cmd_set_state)

    p = sub.add_parser("eval", help="reply-quality check on fixed scam openers")
    p.add_argument("--drafter", choices=["stub", "groq", "ollama"], default="stub")
    p.add_argument("--out", help="write the markdown report here instead of printing it")
    p.set_defaults(func=cmd_eval)
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = build_parser().parse_args(argv)
    return args.func(args)

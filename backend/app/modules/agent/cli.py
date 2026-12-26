"""Command line: ``python -m app <command>``.

  dev               console + agent + stub drafter + DEV stand-in extractor, in-memory
                    (no Docker, no LLM)
  run               live agent: Redis + Postgres checkpointer + configured drafter
  console           live officer console over Redis + Postgres
  seed-engagement   create or update an engagement row (Postgres)
  set-state         move an engagement to a new state (Postgres, transition-checked)
  eval              reply-quality check on fixed scam openers (stub, groq or ollama)
  simulate          practice chats against a simulated scammer, with scores
  experiment        compare agent behaviours on the same simulated scammers
"""

from __future__ import annotations

import argparse
import logging
import sys
import threading
from pathlib import Path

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
    RedisLessonStore,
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
        lessons=RedisLessonStore(app.state.redis),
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
    drafter = make_drafter(settings, wait_out_limits=False)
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
        lessons=RedisLessonStore(r),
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


def cmd_check(args: argparse.Namespace) -> int:
    import uvicorn

    from app.public import create_public_app

    app = create_public_app()
    print(f"Is this a scam? http://{args.host}:{args.port}  (public check only: no case data, nothing stored)")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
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
    from app.modules.agent.evals import load_scenarios, render_report, run_eval

    drafter = make_drafter(Settings(drafter=args.drafter))
    try:
        drafter.check_ready()
    except DrafterError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _write(render_report(run_eval(drafter, load_scenarios()), drafter.model_name), args.out)
    return 0


def _write(report: str, out: str | None) -> None:
    if out:
        Path(out).write_text(report, encoding="utf-8")
        print(f"wrote {out}")
    else:
        print(report)


def _practice_setup(args: argparse.Namespace):
    """(jobs, drafter, scammer's model call or None). Every model request of the run
    counts against ``--max-requests``."""
    from app.modules.agent.simulator import LimitedDrafter, load_scripts

    scripts = load_scripts()
    chosen = scripts.values() if args.script == "all" else [scripts[args.script]]
    jobs = [(s, seed) for seed in range(args.seeds) for s in chosen]
    settings = Settings(drafter=args.drafter)
    drafter = make_drafter(settings)
    drafter.check_ready()
    if args.drafter == "stub" and args.scammer == "scripted":
        return jobs, drafter, None
    limited = LimitedDrafter(drafter, args.max_requests)
    if args.scammer == "scripted":
        return jobs, limited, None
    # Another model than the agent's: on Groq each model has its own daily allowance.
    scammer = make_drafter(settings.model_copy(update={"drafter": "groq", "groq_model": args.scammer_model}))
    scammer.check_ready()
    return jobs, limited, limited.guard(scammer.complete)


def cmd_simulate(args: argparse.Namespace) -> int:
    from app.modules.agent.simulator import render_report, run_chats

    try:
        jobs, drafter, chat = _practice_setup(args)
    except DrafterError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _write(render_report(*run_chats(jobs, drafter, chat=chat, persona=args.persona)), args.out)
    return 0


def cmd_experiment(args: argparse.Namespace) -> int:
    from app.modules.agent.experiments import BEHAVIOURS, render_experiment, run_experiment
    from app.modules.agent.planner import CURRENT

    try:
        jobs, drafter, chat = _practice_setup(args)
    except DrafterError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    behaviours = [CURRENT, *(BEHAVIOURS[name] for name in args.behaviours if name != CURRENT.name)]
    _write(render_experiment(*run_experiment(behaviours, jobs, drafter, chat=chat)), args.out)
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

    p = sub.add_parser("check", help='the public "Is this a scam?" page on its own')
    p.add_argument("--host", default="127.0.0.1", help="0.0.0.0 lets phones on the same Wi-Fi open it")
    p.add_argument("--port", type=int, default=8770)
    p.set_defaults(func=cmd_check)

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

    from app.modules.agent.experiments import BEHAVIOURS
    from app.modules.agent.personas import DEFAULT_PERSONA, PERSONAS
    from app.modules.agent.simulator import load_scripts

    trials = [name for name in BEHAVIOURS if name != "current"]
    for name, func, seeds, text in (("simulate", cmd_simulate, 1, "practice chats with scores"),
                                    ("experiment", cmd_experiment, 5, "compare agent behaviours")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--drafter", choices=["stub", "groq", "ollama"], default="stub")
        p.add_argument("--scammer", choices=["scripted", "model"], default="scripted",
                       help="model: Groq rewords the scammer's lines")
        p.add_argument("--scammer-model", default="openai/gpt-oss-20b")
        p.add_argument("--script", choices=["all", *load_scripts()], default="all")
        p.add_argument("--seeds", type=int, default=seeds, help="different scammers per script")
        p.add_argument("--max-requests", type=int, default=40, help="stop after this many model requests")
        p.add_argument("--out", help="write the markdown report here instead of printing it")
        p.set_defaults(func=func)
        if name == "simulate":
            p.add_argument("--persona", choices=list(PERSONAS), default=DEFAULT_PERSONA)
        else:
            p.add_argument("--behaviours", nargs="+", choices=trials, default=trials)
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = build_parser().parse_args(argv)
    return args.func(args)

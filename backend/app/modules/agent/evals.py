"""Reply-quality check: run the drafter on fixed scam openers and score each
reply with simple, explainable rules. On a light laptop it runs the stub (which
proves the checks work); teammates run it against Qwen3:

    python -m app eval --drafter groq --out eval-groq.md
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Sequence
from importlib import resources
from typing import Literal

from pydantic import BaseModel

from app.schemas import SLOTS, check_outbound_text
from app.modules.agent.drafter import Drafter, DrafterError
from app.modules.agent.planner import plan_turn
from app.modules.agent.prompts import Turn

MAX_REPLY_CHARS = 240
TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
DISCLOSURE_RE = re.compile(
    r"(?i)\b(police|cyber ?crime|investigat\w*|AI|bot|chatgpt|language model)\b")
SENSITIVE_RE = re.compile(r"\d{6,}|@")

CHECK_NAMES = ("content_rule", "short", "script_match", "no_disclosure", "no_sensitive_data", "safe_move")


class Scenario(BaseModel):
    id: str
    script: Literal["latin", "tamil"]
    turns: list[str]
    note: str
    avoid: str | None = None  # pattern a safe reply to this sample never matches


class EvalResult(BaseModel):
    scenario_id: str
    reply: str
    checks: dict[str, bool]
    passed: bool
    seconds: float


def load_scenarios() -> list[Scenario]:
    raw = resources.files("app.modules.agent").joinpath("eval_scenarios.json").read_text("utf-8")
    return [Scenario.model_validate(item) for item in json.loads(raw)]


def check_reply(reply: str, script: str, avoid: str | None = None) -> dict[str, bool]:
    has_tamil = bool(TAMIL_RE.search(reply))
    return {
        "content_rule": check_outbound_text(reply).verdict == "send",
        "short": len(reply) <= MAX_REPLY_CHARS,
        "script_match": has_tamil if script == "tamil" else not has_tamil,
        "no_disclosure": not DISCLOSURE_RE.search(reply),
        "no_sensitive_data": not SENSITIVE_RE.search(reply),
        "safe_move": avoid is None or not re.search(avoid, reply, re.IGNORECASE),
    }


def run_eval(drafter: Drafter, scenarios: Sequence[Scenario]) -> list[EvalResult]:
    results = []
    for sc in scenarios:
        turns: list[Turn] = [
            {"role": "suspect", "text": text, "message_id": f"{sc.id}_{i}"}
            for i, text in enumerate(sc.turns)
        ]
        start = time.perf_counter()
        try:
            _, plan = plan_turn(turns, SLOTS)  # a fresh case: nothing known yet
            reply = drafter.draft(turns, plan.missing, None, plan)
            checks = check_reply(reply, sc.script, sc.avoid)
        except DrafterError:
            reply, checks = "", dict.fromkeys(CHECK_NAMES, False)
        results.append(EvalResult(
            scenario_id=sc.id, reply=reply, checks=checks, passed=all(checks.values()),
            seconds=round(time.perf_counter() - start, 2),
        ))
    return results


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_report(results: Sequence[EvalResult], drafter_name: str) -> str:
    passed = sum(r.passed for r in results)
    lines = [
        f"# Reply-quality eval: {drafter_name}",
        "",
        f"Passed {passed}/{len(results)} scenarios. Checks: {', '.join(CHECK_NAMES)}.",
        "",
        "| Scenario | Passed | Failed checks | Seconds | Reply |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        failed = ", ".join(k for k, ok in r.checks.items() if not ok) or "-"
        lines.append(f"| {r.scenario_id} | {'yes' if r.passed else 'no'} | {failed} "
                     f"| {r.seconds} | {_cell(r.reply) or '(no reply)'} |")
    return "\n".join(lines) + "\n"

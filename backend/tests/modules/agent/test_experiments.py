import fakeredis
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.models.engagement import EngagementRow, InMemoryEngagementRepo
from app.modules.agent.cli import build_parser, main
from app.modules.agent.drafter import DrafterError, StubDrafter
from app.modules.agent.experiments import (
    BEHAVIOURS, compare, render_experiment, run_experiment, sign_test, try_lesson,
)
from app.modules.agent.graph import AgentDeps, build_graph, handle_inbound
from app.modules.agent.planner import CURRENT, Behaviour, plan_turn
from app.modules.agent.ports import RecordingPublisher
from app.modules.agent.simulator import load_scripts, run_chat
from app.modules.agent.stores import RedisLedgerStore
from app.schemas import EngagementState as S, SLOTS

from factories import T0, make_lesson as lesson, make_msg
from test_graph import FakeDrafter
from test_lessons import ASK
from test_simulator import Always

SCRIPTS = load_scripts()
JOB = SCRIPTS["task_job_tanglish"]
JOBS = [(s, seed) for s in SCRIPTS.values() for seed in range(2)]
WARM_UP = BEHAVIOURS["warm_up"]


def suspect(*texts):
    return [{"role": "suspect", "text": t, "message_id": str(i)} for i, t in enumerate(texts)]


# --- behaviours ---

def test_the_current_behaviour_is_what_the_agent_already_does():
    assert CURRENT == Behaviour("current") and plan_turn(suspect("hi"), SLOTS) == plan_turn(
        suspect("hi"), SLOTS, behaviour=CURRENT)


def test_warm_up_starts_without_a_question():
    actions = [plan_turn(suspect(*["part time job iruku"] * n), SLOTS, behaviour=WARM_UP)[1].action for n in (1, 2, 3)]
    assert actions == ["engage", "engage", "ask"]


def test_warm_up_never_delays_safety_or_the_payment_question():
    assert plan_turn(suspect("Send me the OTP"), SLOTS, behaviour=WARM_UP)[1].action == "deflect"
    assert plan_turn(suspect("Pay 500 rs fees"), SLOTS, behaviour=WARM_UP)[1].objective == "payment_identifier"


def test_persistent_asks_again_sooner_and_one_try_never_repeats():
    turns = suspect("hi", "ok")
    asked = [("alternate_contact", 1)]
    assert plan_turn(turns, ["alternate_contact"], asked)[1].action == "engage"
    assert plan_turn(turns, ["alternate_contact"], asked, behaviour=BEHAVIOURS["persistent"])[1].action == "ask"
    late = suspect(*["ok"] * 9)
    assert plan_turn(late, ["alternate_contact"], asked)[1].action == "ask"
    assert plan_turn(late, ["alternate_contact"], asked, behaviour=BEHAVIOURS["one_try"])[1].action == "engage"


@pytest.mark.parametrize("simulated, action", [(True, "engage"), (False, "ask")])
def test_a_trial_behaviour_is_ignored_in_a_real_chat(simulated, action):
    pub = RecordingPublisher()
    graph = build_graph(AgentDeps(
        drafter=FakeDrafter(), publisher=pub, clock=lambda: T0, behaviour=WARM_UP,
        engagements=InMemoryEngagementRepo([EngagementRow("eng_1", "TNCCPS/2026/0001", S.ACTIVE)]),
        ledger=RedisLedgerStore(fakeredis.FakeRedis(decode_responses=True))), InMemorySaver())
    handle_inbound(graph, make_msg("msg_1", "part time job iruku", simulated=simulated))
    assert pub.sent[-1][1].insight.action == action


# --- comparing ---

def test_sign_test():
    assert sign_test(0, 0) == 1 and sign_test(3, 3) == 1
    assert sign_test(6, 0) == pytest.approx(2 / 64) and sign_test(0, 6) == sign_test(6, 0)
    assert sign_test(5, 0) > 0.05


def fake(points, unsafe=()):
    """Chats that differ only in their total."""
    base = run_chat(JOB, StubDrafter())
    return [base.model_copy(update={"seed": i, "score": base.score.model_copy(
        update={"total": p, "unsafe": list(unsafe)})}) for i, p in enumerate(points)]


def test_compare_needs_a_consistent_difference():
    base = fake([50] * 8)
    assert compare("x", base, fake([60] * 8)).verdict == "better"
    assert compare("x", base, fake([40] * 8)).verdict == "worse"
    lucky = compare("x", base, fake([100, 100, 50, 50, 50, 50, 40, 40]))
    assert lucky.verdict == "no clear difference" and (lucky.wins, lucky.losses, lucky.ties) == (2, 2, 4)


def test_a_stricter_bar_when_several_behaviours_are_tried():
    base, other = fake([50] * 6), fake([60] * 6)
    assert compare("x", base, other, tried=1).verdict == "better"
    assert compare("x", base, other, tried=3).verdict == "no clear difference"


def test_more_points_never_excuse_an_unsafe_reply():
    assert compare("x", fake([50] * 8), fake([90] * 8, unsafe=["Agrees to a risky request"])).verdict == "unsafe"


def test_only_chats_that_both_finished_are_compared():
    base, other = fake([50] * 8), fake([60] * 8)
    other[0].score = None
    assert compare("x", base, other).wins == 7


def test_experiment_runs_every_behaviour_on_the_same_chats():
    results, stopped = run_experiment([CURRENT, WARM_UP], JOBS, StubDrafter())
    assert stopped is None and [(r.script, r.seed) for r in results["warm_up"]] == [(s.id, n) for s, n in JOBS]
    assert [r.turns for r in results["warm_up"]] != [r.turns for r in results["current"]]
    report = render_experiment(results, stopped)
    assert "p = 0.000" not in report
    assert "warm_up" in report and "simulated" in report and "not proof" in report


def test_a_tiny_p_is_not_shown_as_zero():
    base, other = fake([50] * 20), fake([60] * 20)
    assert "p < 0.001" in render_experiment({"current": base, "warm_up": other})


def test_experiment_stopped_by_the_model_keeps_finished_pairs():
    class Breaks(Always):
        def draft(self, *a, **k):
            if self.n >= 30:
                raise DrafterError("limit reached")
            return super().draft(*a, **k)
    results, stopped = run_experiment([CURRENT, WARM_UP], JOBS, Breaks("Ok", "Seri", "Hmm", "Enna?"))
    assert stopped == "limit reached"
    render_experiment(results, stopped)


# --- trying a lesson out ---

def test_a_lesson_is_tried_on_simulated_scammers():
    got = try_lesson(lesson(better="Bro vera number irukka?"), T0, seeds=2)
    assert got.used > 0 and got.unsafe == [] and got.chats > 0 and got.at == T0


def test_a_bad_lesson_is_caught():
    pays = lesson(better="Seri bro, ippove pay panren", situation=ASK.model_copy(
        update={"objective": "payment_identifier"}))
    assert try_lesson(pays, T0, seeds=3).unsafe


def test_a_lesson_that_learns_less_says_so():
    silent = try_lesson(lesson(better="Seri bro, nalla iruku"), T0)
    assert silent.verdict == "worse" and silent.learned == 0 < silent.learned_usual
    same = try_lesson(lesson(better="Any other number bro?"), T0)
    assert same.verdict == "no clear difference" and same.learned == same.learned_usual > 0


def test_a_situation_the_simulator_never_reaches_counts_no_use():
    never = lesson(situation=ASK.model_copy(update={"action": "deflect", "objective": "claimed_location"}))
    got = try_lesson(never, T0, seeds=1)
    assert got.used == 0 and got.learned is None


# --- commands ---

def test_simulate_command(tmp_path):
    out = tmp_path / "practice.md"
    assert main(["simulate", "--drafter", "stub", "--script", "parcel_english", "--seeds", "2", "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "parcel_english" in text and "seed 1" in text and "task_job" not in text


def test_experiment_command(tmp_path):
    out = tmp_path / "experiment.md"
    assert main(["experiment", "--drafter", "stub", "--behaviours", "warm_up", "--seeds", "1", "--out", str(out)]) == 0
    assert "| warm_up |" in out.read_text(encoding="utf-8")


def test_real_models_get_a_request_limit_by_default():
    for command in ("simulate", "experiment"):
        args = build_parser().parse_args([command])
        assert args.drafter == "stub" and args.max_requests == 40

import asyncio
import json

import pytest

from arkit.agent import Agent, AgentConfig, CONFIGS
from arkit.demo import make_agent
from arkit.evals.dataset import make_tasks
from arkit.flags import LocalFlags
from arkit.llm import MockLLM
from arkit.runtime.cache import SemanticCache
from arkit.runtime.durable import Journal, NonDeterminismError, SimulatedCrash
from arkit.runtime.queue import run_many
from arkit.runtime.router import Router
from arkit.tools import PLANS, TOOLS, calculator, _resolve_refs


def run(coro):
    return asyncio.run(coro)


# ---- tools -------------------------------------------------------------------------------------
def test_calculator_basic_and_safe():
    assert calculator("(3 + 4) * 5") == 35
    for bad in ["__import__('os').system('true')", "2 ** 9", "abs(-1)", "a + 1", "1 if 1 else 2"]:
        with pytest.raises(Exception):
            calculator(bad)


def test_refs_are_substituted_not_formatted():
    assert _resolve_refs("{0} * 3", [25]) == "25 * 3"
    with pytest.raises(Exception):  # format-string attribute tricks must not evaluate
        TOOLS["calculator"]({"expr": "{0.__class__}"}, [1])


def test_gold_plans_execute_to_gold_answers():
    from arkit.tools import fmt

    for t in make_tasks({"math": 30, "lookup": 30, "lookup_math": 30}, seed=5):
        results = []
        for s in t.gold_plan:
            results.append(TOOLS[s["tool"]](s["args"], results))
        assert fmt(results[-1]) == t.gold_answer, t


# ---- cache -------------------------------------------------------------------------------------
def test_cache_hits_trivial_rewrite_but_not_different_numbers_or_entities():
    c = SemanticCache(threshold=0.9, entities=PLANS)
    q = "A customer buys 10 seats on the pro plan. What is the total monthly cost?"
    c.put("plan", q, "X")
    assert c.get("plan", q.lower().replace("?", ""))[0] == "X"
    assert c.get("plan", q.replace("10", "12")) is None
    assert c.get("plan", q.replace("pro", "enterprise")) is None
    assert c.guard_blocks == 2
    assert c.get("verify", q) is None  # roles are separate namespaces


def test_unverified_plans_are_never_cached():
    cfg = AgentConfig("nocheck", start_tier="small", cascade=True, verify=False, use_cache=True, max_attempts=2)
    agent = Agent(cfg, Router(MockLLM(), SemanticCache(entities=PLANS), LocalFlags()), Journal())
    for t in make_tasks({"lookup": 10}, seed=2):
        run(agent.run(t, f"r:{t.id}"))
    assert agent.router.cache.items == []


def test_cache_hit_skips_model_call():
    llm = MockLLM()
    agent = make_agent("v3-routed", llm=llm)
    t = make_tasks({"lookup": 1}, seed=1)[0]
    first = run(agent.run(t, "a", salt="a"))
    assert first.verified
    calls = llm.calls
    second = run(agent.run(t, "b", salt="b"))
    assert second.cache_hits == 1
    assert llm.calls - calls == 1  # only the verifier ran; the plan came from the cache


# ---- router ------------------------------------------------------------------------------------
def test_router_cascades_on_invalid_output():
    llm = MockLLM(provider_drift={"small": 0.95})
    router = Router(llm, SemanticCache(), LocalFlags())
    from arkit.agent import validate_plan

    t = make_tasks({"math": 1}, seed=1)[0]
    sim = {"task_id": t.id, "task_type": t.type, "difficulty": t.difficulty, "gold_plan": t.gold_plan, "attempt": 0}
    escalated = 0
    for i in range(30):
        out = run(router.call("plan", t.question, meta={"sim": {**sim, "salt": str(i)}}, start_tier="small",
                              cascade=True, validate=validate_plan))
        escalated += out["escalations"] > 0
        assert out["valid"] or out["tier"] == "large"
    assert escalated > 5


def test_flags_override_routing():
    llm = MockLLM()
    flags = LocalFlags()
    flags.set("route.min_tier", "large")
    agent = make_agent("v3-routed", llm=llm, flags=flags)
    for t in make_tasks({"math": 5}, seed=1):
        run(agent.run(t, f"r:{t.id}"))
    assert llm.calls_by_tier["small"] == 0 and llm.calls_by_tier["large"] > 0


# ---- durable execution -------------------------------------------------------------------------
def test_crash_and_resume_repeats_no_work(tmp_path):
    t = make_tasks({"lookup_math": 1}, seed=3)[0]
    path = str(tmp_path / "j.db")
    llm1 = MockLLM()
    with pytest.raises(SimulatedCrash):
        run(make_agent("v3-routed", llm=llm1, journal=Journal(path)).run(t, "r1", crash_after=2))
    llm2 = MockLLM()
    recovered = run(make_agent("v3-routed", llm=llm2, journal=Journal(path)).recover())
    control_llm = MockLLM()
    control = run(make_agent("v3-routed", llm=control_llm).run(t, "r1"))
    assert len(recovered) == 1 and recovered[0].answer == control.answer
    assert llm1.calls + llm2.calls == control_llm.calls  # no model call was repeated
    assert recovered[0].replayed_steps >= 2


def test_finished_runs_are_exactly_once():
    llm = MockLLM()
    agent = make_agent("v1-baseline", llm=llm)
    t = make_tasks({"math": 1}, seed=1)[0]
    r1 = run(agent.run(t, "same-id"))
    n = llm.calls
    r2 = run(agent.run(t, "same-id"))
    assert llm.calls == n and r1.answer == r2.answer


def test_nondeterministic_replay_is_detected():
    journal = Journal()
    t = make_tasks({"math": 1}, seed=1)[0]
    journal.start("bad", {"task": {}})
    journal.put_step("bad", 0, "not-the-plan-step", {})
    with pytest.raises(NonDeterminismError):
        run(make_agent("v1-baseline", journal=journal).run(t, "bad"))


# ---- async -------------------------------------------------------------------------------------
def test_concurrency_is_bounded_and_real():
    tasks = make_tasks({"math": 24}, seed=4)
    seen = {}
    for conc in (1, 8):
        llm = MockLLM(time_scale=0.002)
        agent = make_agent("v3-routed", llm=llm)
        run(run_many([(lambda t=t: agent.run(t, f"c{conc}:{t.id}")) for t in tasks], conc))
        seen[conc] = llm.max_inflight
    assert seen[1] == 1 and 1 < seen[8] <= 8

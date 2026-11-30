import asyncio

from arkit.demo import make_agent
from arkit.evals.dataset import make_tasks
from arkit.evals.harness import evaluate
from arkit.evals.metrics import edit_sim, summarize, wilson
from arkit.evals.regression import compare, paired_bootstrap
from arkit.llm import MockLLM

TASKS = make_tasks(seed=1)


def ev(name, llm=None, tasks=TASKS):
    scores, results = asyncio.run(evaluate(lambda: make_agent(name, llm=llm), tasks))
    return scores


def test_edit_sim_and_wilson():
    assert edit_sim(["a", "b"], ["a", "b"]) == 1.0
    assert edit_sim(["a"], ["b"]) == 0.0
    assert edit_sim(["a", "b"], ["a"]) == 0.5
    lo, hi = wilson(95, 100)
    assert 0.88 < lo < 0.95 < hi < 0.99


def test_bootstrap_degenerate_and_signed():
    assert paired_bootstrap([0.0] * 50) == (0.0, 0.0, 0.0)
    mean, lo, hi = paired_bootstrap([-1.0] * 30 + [0.0] * 70)
    assert abs(mean + 0.3) < 1e-9 and hi < 0


def test_identical_agents_pass_the_gate():
    a, b = ev("v1-baseline"), ev("v1-baseline")
    g = compare(a, b)
    assert g.passed and not g.reasons and not g.warnings


def test_cost_cutting_regression_is_caught_per_group_and_overall():
    g = compare(ev("v1-baseline"), ev("v2-cost-cut"))
    assert not g.passed
    text = " ".join(g.reasons)
    assert "'overall'" in text and "'math'" in text and g.cost_change < -0.5


def test_routed_agent_is_cheaper_without_quality_loss():
    base = ev("v1-baseline")
    g = compare(base, ev("v3-routed"))
    assert g.passed and g.cost_change < -0.1


def test_gate_localizes_a_silent_regression_to_one_task_type():
    # No verification or retries, so a model that got worse on one task type shows up as a quality drop there only.
    degraded = MockLLM(degrade={("small", "lookup_math"): 0.45})
    g = compare(ev("v2-cost-cut"), ev("v2-cost-cut", llm=degraded))
    assert not g.passed
    text = " ".join(g.reasons)
    assert "in 'lookup_math':" in text and "in 'math':" not in text and "in 'lookup':" not in text


def test_retries_can_hide_a_quality_regression_behind_a_cost_regression():
    # Verifier + retry on a stronger tier absorbs the degraded model, so quality holds but spend jumps.
    degraded = MockLLM(degrade={("medium", "lookup_math"): 0.45})
    g = compare(ev("v1-baseline"), ev("v1-baseline", llm=degraded))
    assert not g.passed
    assert any(r.startswith("cost up") for r in g.reasons)
    assert not any(r.startswith("success regressed") for r in g.reasons)


def test_trajectory_metrics_see_what_success_misses():
    s = summarize(ev("v2-cost-cut"))["overall"]
    assert s["tool_sim"] > s["success"]  # many failures still call the right tools; args/steps were wrong
    assert 0 < s["efficiency"] <= 1

import asyncio
import json
from dataclasses import asdict

from arkit.demo import make_agent, run_window
from arkit.evals.dataset import traffic
from arkit.flags import LocalFlags
from arkit.llm import MockLLM
from arkit.monitor.drift import detect
from arkit.monitor.incidents import IncidentLoop
from arkit.monitor.store import TraceStore


def run(c):
    return asyncio.run(c)


def setup(llm=None, flags=None):
    llm = llm or MockLLM()
    flags = flags or LocalFlags()
    agent = make_agent("v3-routed", llm=llm, flags=flags)
    run(run_window(agent, traffic(300, 100), 0, 1000, None, "warm"))
    base = run(run_window(agent, traffic(400, 101), 1000, 1000, None, "base"))
    return llm, flags, agent, base


def window(agent, seed, n=300, tag=None, **kw):
    return run(run_window(agent, traffic(n, seed, **kw), 5000, 1000, None, tag or f"w{seed}"))


def test_no_alarm_on_same_distribution():
    llm, flags, agent, base = setup()
    for seed in (102, 103, 104):
        assert [s.feature for s in detect(base, window(agent, seed)) if s.kind != "traffic"] == []


def test_mix_shift_is_input_drift_not_behavior_drift():
    llm, flags, agent, base = setup()
    w = window(agent, 105, mix={"math": 0.7, "lookup": 0.15, "lookup_math": 0.15})
    kinds = {s.kind for s in detect(base, w)}
    assert "input" in kinds and "behavior" not in kinds


def test_tier_degradation_is_detected_without_labels():
    llm, flags, agent, base = setup()
    llm.provider_drift = {"small": 0.6}
    w = window(agent, 106)
    feats = {s.feature for s in detect(base, w)}
    assert "tier_first_valid:small" in feats


def test_too_little_data_is_not_judged():
    llm, flags, agent, base = setup()
    assert detect(base, window(agent, 107, n=10)) == []


def test_drift_code_never_reads_ground_truth():
    llm, flags, agent, base = setup()
    llm.provider_drift = {"small": 0.6}
    w = window(agent, 108)
    out_true = detect(base, w)
    for r in w + base:  # scramble the simulator-only label; detection must not change
        r.success = not r.success
    assert [s.to_dict() for s in detect(base, w)] == [s.to_dict() for s in out_true]


def test_incident_lifecycle_mitigate_recover_release_learn(tmp_path):
    llm, flags, agent, base = setup()
    loop = IncidentLoop(base, flags, tmp_path)
    assert loop.observe(window(agent, 110), 1)["event"] == "ok"

    llm.provider_drift = {"small": 0.6}
    out = loop.observe(window(agent, 111), 2)
    assert out["event"] == "incident_opened" and flags.get("route.min_tier") == "medium"
    assert loop.pending_labels()

    events = [loop.observe(window(agent, s), 3) ["event"] for s in (112, 113)]
    assert events[-1] == "incident_stable"

    known = {}
    for r in loop.pending_labels():
        known[r["task_id"]] = {"id": r["task_id"], "type": r["task_type"], "question": r["question"], "difficulty": 1,
                               "gold_plan": [], "gold_answer": "?"}
    path = tmp_path / "reg.jsonl"
    n = loop.ingest_labeled(lambda c: known[c["task_id"]], path)
    assert n == len(known) and loop.pending_labels() == []
    assert loop.ingest_labeled(lambda c: None, path) == 0

    assert loop.release() == ["route.min_tier"] and flags.get("route.min_tier") is None


def test_input_shift_alone_does_not_touch_routing(tmp_path):
    llm, flags, agent, base = setup()
    loop = IncidentLoop(base, flags, tmp_path)
    out = loop.observe(window(agent, 120, mix={"math": 0.7, "lookup": 0.15, "lookup_math": 0.15}), 1)
    assert out["event"] == "input_shift" and flags.snapshot() == {}


def test_trace_store_roundtrip(tmp_path):
    llm, flags, agent, base = setup()
    store = TraceStore(str(tmp_path / "t.db"))
    for r in base[:20]:
        store.add(r)
    got = store.window(0, 10**9)
    assert len(got) == 20 and got[0].events == base[0].events

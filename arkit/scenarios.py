"""The 5 demo scenarios as structured event streams.

Each `*_events()` function is an async generator yielding small JSON-safe dicts (one event per
thing `arkit.demo` prints a line for). This is the single source of truth for the simulation
walkthrough: `arkit.demo` prints from these events, and `arkit.api` streams them over SSE.
Every generator's last event is `{"type": "complete"}`; an exception is caught and turned into
`{"type": "error", "message": ...}` before the generator stops, so any consumer gets an explicit
terminal signal instead of relying on the stream just closing.
"""
from __future__ import annotations

import os
import tempfile
import time
from dataclasses import asdict
from pathlib import Path

from .agent import CONFIGS, Agent, validate_plan
from .evals.dataset import load_tasks, make_tasks, traffic
from .evals.harness import evaluate
from .evals.metrics import summarize
from .evals.regression import compare
from .flags import LocalFlags
from .llm import MockLLM
from .monitor.incidents import IncidentLoop
from .monitor.store import TraceStore
from .runtime.cache import SemanticCache
from .runtime.durable import Journal, SimulatedCrash
from .runtime.queue import run_many
from .runtime.router import Router
from .tools import PLANS


def _default_llm():
    """ARKIT_LLM=ollama opts every scenario's default agent into a real local model instead of
    MockLLM (ARKIT_OLLAMA_MODEL picks which one, default qwen2.5:3b). Unset by default, so
    `python -m arkit.demo`, the dashboard, and every test (which all pass `llm=` explicitly
    anyway) keep using the deterministic simulator unless you opt in."""
    if os.environ.get("ARKIT_LLM") == "ollama":
        from .providers.ollama import OllamaLLM
        return OllamaLLM(model=os.environ.get("ARKIT_OLLAMA_MODEL", "qwen2.5:3b"))
    return MockLLM()


def make_agent(name: str, llm=None, flags=None, journal=None) -> Agent:
    llm = llm or _default_llm()
    return Agent(CONFIGS[name], Router(llm, SemanticCache(entities=PLANS), flags or LocalFlags()), journal or Journal())


async def run_window(agent, tasks, t0: float, span: float, store: TraceStore | None, tag: str):
    async def one(i, t):
        rid = f"{tag}:{i}:{t.id}"
        r = await agent.run(t, rid, salt=rid, source="prod", ts=t0 + span * i / len(tasks))
        if store:
            store.add(r)
        return r

    return await run_many([(lambda i=i, t=t: one(i, t)) for i, t in enumerate(tasks)], 16)


async def _guarded(gen):
    try:
        async for e in gen:
            yield e
        yield {"type": "complete"}
    except Exception as exc:  # surface to any consumer (terminal or browser) instead of crashing silently
        yield {"type": "error", "message": f"{type(exc).__name__}: {exc}"}


async def evals_events():
    async def gen():
        tasks = make_tasks(seed=1)
        scores = {}
        for name in CONFIGS:
            scores[name], _ = await evaluate(lambda n=name: make_agent(n), tasks)
            yield {"type": "config", "name": name, "summary": summarize(scores[name])["overall"]}
        for cand in ("v2-cost-cut", "v3-routed"):
            g = compare(scores["v1-baseline"], scores[cand])
            yield {
                "type": "gate", "candidate": cand, "passed": g.passed, "cost_change": g.cost_change,
                "reasons": g.reasons[:3], "warnings": g.warnings, "deltas": [asdict(d) for d in g.deltas],
            }

    async for e in _guarded(gen()):
        yield e


async def durable_events():
    async def gen():
        task = make_tasks({"lookup_math": 1}, seed=3)[0]
        with tempfile.TemporaryDirectory() as d:
            path = f"{d}/journal.db"
            llm = MockLLM()
            journal1 = Journal(path)
            a = make_agent("v3-routed", llm=llm, journal=journal1)
            try:
                await a.run(task, "run-1", crash_after=2)
            except SimulatedCrash as e:
                yield {"type": "crash", "message": str(e), "model_calls": llm.calls}
            # "restart": new process, same journal file
            llm2 = MockLLM()
            journal2 = Journal(path)
            a2 = make_agent("v3-routed", llm=llm2, journal=journal2)
            recovered = await a2.recover()
            r = recovered[0]
            control_llm = MockLLM()
            control_journal = Journal()
            control = await make_agent("v3-routed", llm=control_llm, journal=control_journal).run(task, "run-1")
            yield {
                "type": "recovered", "replayed_steps": r.replayed_steps, "new_calls": llm2.calls,
                "uninterrupted_calls": control_llm.calls, "answer": r.answer, "match": r.answer == control.answer,
            }
            before = llm2.calls
            again = await a2.run(task, "run-1")
            yield {"type": "exactly_once", "new_calls": llm2.calls - before, "match": again.answer == r.answer}
            control_journal.close()
            journal1.close()
            journal2.close()  # must close before the TemporaryDirectory cleans up, or Windows raises on delete

    async for e in _guarded(gen()):
        yield e


async def cache_events():
    async def gen():
        c = SemanticCache(threshold=0.9, entities=PLANS)
        q10 = "A customer buys 10 seats on the pro plan. What is the total monthly cost?"
        c.put("plan", q10, "PLAN_FOR_10_SEATS")
        yield {"type": "lookup", "label": "same question, new casing/punctuation",
               "hit": bool(c.get("plan", q10.lower().replace("?", ""))), "guard_blocks": c.guard_blocks}
        yield {"type": "lookup", "label": "12 seats instead of 10",
               "hit": bool(c.get("plan", q10.replace("10", "12"))), "guard_blocks": c.guard_blocks}
        yield {"type": "lookup", "label": "enterprise instead of pro",
               "hit": bool(c.get("plan", q10.replace("pro", "enterprise"))), "guard_blocks": c.guard_blocks}

    async for e in _guarded(gen()):
        yield e


async def async_events():
    async def gen():
        tasks = make_tasks({"math": 40}, seed=4)
        for conc in (1, 16):
            llm = MockLLM(time_scale=0.01)
            agent = make_agent("v3-routed", llm=llm)
            t0 = time.perf_counter()
            await run_many([(lambda t=t: agent.run(t, f"c{conc}:{t.id}")) for t in tasks], conc)
            yield {"type": "concurrency", "concurrency": conc, "wall_seconds": time.perf_counter() - t0,
                   "max_inflight": llm.max_inflight}

    async for e in _guarded(gen()):
        yield e


PROD_PLAN = [
    ("normal traffic", dict(seed=102), {}),
    ("input shift: traffic mix changes (math-heavy)", dict(seed=103, mix={"math": 0.6, "lookup": 0.2, "lookup_math": 0.2}), {}),
    ("PROVIDER DEGRADES the small tier silently", dict(seed=104), {"small": 0.35}),
    ("same degradation, mitigation active", dict(seed=105), None),
    ("same degradation, mitigation active", dict(seed=106), None),
]


async def prod_events():
    async def gen():
        work = Path(tempfile.mkdtemp(prefix="arkit_demo_"))
        llm, flags, store = MockLLM(), LocalFlags(work / "flags.json"), TraceStore(str(work / "traces.db"))
        agent = make_agent("v3-routed", llm=llm, flags=flags)
        known = {}

        def traffic_for(n, seed, **kw):
            ts = traffic(n, seed, **kw)
            known.update({t.id: t for t in ts})
            return ts

        await run_window(agent, traffic_for(300, 100), 0, 1000, None, "warm")  # warm the cache, not used as baseline
        base = await run_window(agent, traffic_for(400, 101), 1000, 1000, store, "base")
        loop = IncidentLoop(base, flags, work)
        yield {"type": "baseline", "runs": len(base), "flags": flags.snapshot()}

        for i, (label, kw, drift) in enumerate(PROD_PLAN):
            if drift is not None:
                llm.provider_drift = drift
            t0 = 2000 + 1000 * i
            w = await run_window(agent, traffic_for(300, **kw), t0, 1000, store, f"w{i}")
            out = loop.observe(w, now=t0 + 1000)
            acc = sum(r.success for r in w) / len(w)
            ev = {
                "type": "window", "index": i, "label": label, "event": out["event"], "true_success": acc,
                "flags": flags.snapshot(), "signals": out["signals"], "actions": out.get("actions", []),
            }
            if "cause_hint" in out:
                ev["cause_hint"] = out["cause_hint"]
            yield ev

        yield {"type": "section", "title": "5b. Close the loop"}
        n = loop.ingest_labeled(lambda c: asdict(known[c["task_id"]]), work / "regression.jsonl")
        reg = load_tasks(work / "regression.jsonl")
        yield {"type": "labeling", "labeled": n, "regression_total": len(reg)}

        async def canary(n=100):
            """Probe the degraded tier directly (bypassing the flag) and report first-attempt validity."""
            probe, ok = Router(llm, SemanticCache(), LocalFlags()), 0
            for t in make_tasks({"math": n}, seed=7):
                sim = {"task_id": t.id, "task_type": t.type, "difficulty": t.difficulty, "gold_plan": t.gold_plan,
                       "attempt": 0, "salt": "canary"}
                ok += (await probe.call("plan", t.question, meta={"sim": sim}, start_tier="small", cascade=False,
                                        validate=validate_plan))["valid"]
            return ok / n

        llm.provider_drift = {}
        healthy = await canary()  # reference: what the tier looks like when healthy
        llm.provider_drift = {"small": 0.35}
        during = await canary()
        yield {"type": "canary", "healthy": healthy, "during": during, "release_recommended": during >= healthy - 0.08}

        llm.provider_drift = {}
        after = await canary()
        release_recommended = after >= healthy - 0.08
        released = loop.release() if release_recommended else None
        yield {"type": "canary_after", "after": after, "release_recommended": release_recommended,
               "released": released, "flags": flags.snapshot()}
        yield {"type": "artifacts", "workdir": str(work)}

    async for e in _guarded(gen()):
        yield e


SCENARIOS = {"evals": evals_events, "durable": durable_events, "cache": cache_events,
             "async": async_events, "prod": prod_events}

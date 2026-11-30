"""End-to-end walkthrough.  Run:  python -m arkit.demo [all|evals|durable|cache|async|prod]

Every number printed here comes from the SIMULATED model. It demonstrates that the machinery
(gate, journal, cache guard, drift detector, incident loop) behaves correctly. It says nothing
about how real models would perform.

The scenarios themselves live in `arkit.scenarios` as event-yielding generators; this module just
prints them. `arkit.api` streams the same generators over SSE for the web dashboard.
"""
from __future__ import annotations

import asyncio
import sys

from .scenarios import async_events, cache_events, durable_events, evals_events, make_agent, prod_events, run_window

__all__ = ["make_agent", "run_window"]  # re-exported: tests import these from arkit.demo


def hr(title: str) -> None:
    print(f"\n{'=' * 8} {title} {'=' * 8}")


async def _raise_on_error(events):
    async for e in events:
        if e["type"] == "error":
            raise RuntimeError(e["message"])
        if e["type"] != "complete":
            yield e


async def demo_evals():
    hr("1. Trajectory evals + regression gate (v1 baseline vs two candidates)")
    async for e in _raise_on_error(evals_events()):
        if e["type"] == "config":
            s = e["summary"]
            lo, hi = s["success_ci"]
            print(f"{e['name']:<12} success {s['success']:.1%} [{lo:.1%},{hi:.1%}]  step_acc {s['step_acc']:.2f}  "
                  f"efficiency {s['efficiency']:.2f}  cost/run ${s['cost_per_run']:.5f}  escalated {s['escalation_rate']:.0%}")
        elif e["type"] == "gate":
            print(f"\nGATE v1-baseline -> {e['candidate']}: {'PASS' if e['passed'] else 'FAIL'}   cost {e['cost_change']:+.0%}")
            for r in e["reasons"]:
                print("  -", r)
            for w in e["warnings"]:
                print("  ~", w)


async def demo_durable():
    hr("2. Durable execution: crash mid-run, resume, no repeated work")
    async for e in _raise_on_error(durable_events()):
        if e["type"] == "crash":
            print(f"process died: {e['message']}; model calls so far: {e['model_calls']}")
        elif e["type"] == "recovered":
            print(f"after restart: replayed {e['replayed_steps']} journaled events, made {e['new_calls']} new model calls "
                  f"(an uninterrupted run makes {e['uninterrupted_calls']})")
            print(f"answer after recovery == uninterrupted run: {e['match']} ({e['answer']})")
        elif e["type"] == "exactly_once":
            print(f"re-submitting finished run-1 makes {e['new_calls']} new calls (exactly-once): {e['match']}")


async def demo_cache():
    hr("3. Guarded semantic cache")
    async for e in _raise_on_error(cache_events()):
        if e["label"] == "same question, new casing/punctuation":
            print("same question, new casing/punctuation ->", e["hit"])
        elif e["label"] == "12 seats instead of 10":
            print("12 seats instead of 10                 ->", e["hit"],
                  f"(guard blocked {e['guard_blocks']} near-duplicate with different numbers)")
        else:
            print("enterprise instead of pro              ->", e["hit"], f"(guard blocks so far: {e['guard_blocks']})")


async def demo_async():
    hr("4. Bounded async concurrency")
    async for e in _raise_on_error(async_events()):
        print(f"concurrency {e['concurrency']:>2}: {e['wall_seconds']:5.2f}s wall, max in-flight model calls {e['max_inflight']}")


async def demo_prod():
    hr("5. Production telemetry -> drift -> incident -> mitigation -> learning loop")
    async for e in _raise_on_error(prod_events()):
        if e["type"] == "baseline":
            print(f"baseline window: {e['runs']} runs; flags={e['flags']}")
        elif e["type"] == "window":
            cause = f"  ({e['cause_hint']})" if "cause_hint" in e else ""
            print(f"\n[window {e['index']}] {e['label']}\n  detector: {e['event']}{cause}"
                  f"\n  simulator-only ground truth: true success {e['true_success']:.1%}; flags={e['flags']}")
            for s in e["signals"]:
                print(f"    - {s['kind']:<8} {s['feature']:<24} {s['detail'] or s['score']}")
            for a in e["actions"]:
                print(f"    -> {a}")
        elif e["type"] == "section":
            hr(e["title"])
        elif e["type"] == "labeling":
            print(f"labeled {e['labeled']} suspect production traces and promoted them to the regression set "
                  f"({e['regression_total']} cases)")
        elif e["type"] == "canary":
            print(f"canary of the 'small' tier  healthy={e['healthy']:.0%}  now (still degraded)={e['during']:.0%}")
            print("  release? ", "yes" if e["release_recommended"] else "no, keep mitigation")
        elif e["type"] == "canary_after":
            print(f"provider recovers -> canary={e['after']:.0%}  release? {'yes' if e['release_recommended'] else 'no'}")
            if e["released"] is not None:
                print("  released:", e["released"], "-> flags =", e["flags"])
        elif e["type"] == "artifacts":
            print(f"artifacts in {e['workdir']}: incidents.jsonl, needs_label.jsonl, regression.jsonl, traces.db, flags.json")


SECTIONS = {"evals": demo_evals, "durable": demo_durable, "cache": demo_cache, "async": demo_async, "prod": demo_prod}


def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    for name, fn in SECTIONS.items():
        if which in ("all", name):
            asyncio.run(fn())


if __name__ == "__main__":
    main()

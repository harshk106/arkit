"""Trajectory-level scoring: not just 'was the answer right' but 'was the path right and efficient'."""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

from ..core import RunResult, Task


def edit_sim(a: list, b: list) -> float:
    """1 - normalized Levenshtein distance between two sequences."""
    if not a and not b:
        return 1.0
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return 1 - prev[-1] / max(len(a), len(b))


def wilson(k: float, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


@dataclass
class CaseScore:
    task_id: str
    task_type: str
    success: float  # final answer correct
    tool_sim: float  # tool-name sequence similarity to gold
    step_acc: float  # tool + arguments match gold, position by position
    efficiency: float  # gold steps / tool calls actually made (retries lower it)
    cost: float
    latency_ms: float
    escalations: int
    attempts: int
    cache_hits: int
    lucky: float  # right answer via a wrong path


def score_case(r: RunResult, t: Task) -> CaseScore:
    gold_tools = [s["tool"] for s in t.gold_plan]
    n_tool_calls = sum(1 for e in r.events if e["kind"] == "tool")
    matches = sum(1 for g, a in zip(t.gold_plan, r.plan) if g == a)
    step_acc = matches / max(len(t.gold_plan), len(r.plan)) if r.plan else 0.0
    success = float(r.success)
    return CaseScore(
        task_id=t.id, task_type=t.type, success=success, tool_sim=edit_sim(r.tools, gold_tools), step_acc=step_acc,
        efficiency=min(1.0, len(gold_tools) / n_tool_calls) if n_tool_calls else 0.0, cost=r.cost,
        latency_ms=r.latency_ms, escalations=r.escalations, attempts=r.attempts, cache_hits=r.cache_hits,
        lucky=float(success == 1.0 and step_acc < 1.0),
    )


def summarize(scores: list[CaseScore]) -> dict:
    groups = defaultdict(list)
    for s in scores:
        groups["overall"].append(s)
        groups[s.task_type].append(s)
    out = {}
    for g, ss in groups.items():
        n = len(ss)
        k = sum(s.success for s in ss)
        lo, hi = wilson(k, n)
        mean = lambda f: sum(f(s) for s in ss) / n
        out[g] = {
            "n": n, "success": k / n, "success_ci": (lo, hi), "tool_sim": mean(lambda s: s.tool_sim),
            "step_acc": mean(lambda s: s.step_acc), "efficiency": mean(lambda s: s.efficiency),
            "cost_per_run": mean(lambda s: s.cost), "latency_ms": mean(lambda s: s.latency_ms),
            "escalation_rate": mean(lambda s: s.escalations > 0), "lucky": mean(lambda s: s.lucky),
        }
    return out

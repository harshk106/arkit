"""Label-free drift detection on behavioral features.

Production has no ground truth, so we watch what the agent DOES: escalation / reject / retry rates,
per-tier output validity, steps per run, cost. To avoid confusing "traffic changed" with "the system
changed", every comparison is mix-adjusted: the baseline is re-weighted to the current task-type mix
(post-stratification) before testing. Task-mix change itself is reported separately as INPUT drift.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass

from ..core import TIERS

QUALITY_RATES = ("escalation_rate", "reject_rate", "unverified_rate", "retry_rate")


@dataclass
class DriftSignal:
    feature: str
    kind: str  # input | behavior | traffic
    score: float  # z for rates/cost, PSI for distributions
    baseline: float
    current: float
    detail: str = ""

    @property
    def is_quality(self) -> bool:
        return self.feature in QUALITY_RATES or self.feature.startswith("tier_first_valid:")

    def to_dict(self) -> dict:
        return {**asdict(self), "is_quality": self.is_quality}


def _norm(c: Counter) -> dict:
    t = sum(c.values()) or 1
    return {k: v / t for k, v in c.items()}


def _psi(p: dict, q: dict, eps: float = 1e-4) -> float:
    s = 0.0
    for k in set(p) | set(q):
        a, b = max(p.get(k, 0.0), eps), max(q.get(k, 0.0), eps)
        s += (b - a) * math.log(b / a)
    return s


def _p_two_sided(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2))


def _adjusted(base_items, cur_items, min_type_n: int = 10):
    """Expected value of the baseline under the CURRENT type mix vs the observed current value."""
    bt = defaultdict(list)
    for t, v in base_items:
        bt[t].append(float(v))
    covered = [(t, float(v)) for t, v in cur_items if len(bt.get(t, ())) >= min_type_n]
    if not covered:
        return None
    ct = Counter(t for t, _ in covered)
    exp = sum(c * (sum(bt[t]) / len(bt[t])) for t, c in ct.items()) / len(covered)
    obs = sum(v for _, v in covered) / len(covered)
    nb = sum(len(bt[t]) for t in ct)
    return exp, obs, len(covered), nb, [v for _, v in covered]


def _rate_signal(name, kind, base_items, cur_items, alpha, min_delta, min_n, direction="both"):
    r = _adjusted(base_items, cur_items)
    if not r:
        return None
    exp, obs, n, nb, _ = r
    if n < min_n:
        return None
    var = max(exp * (1 - exp), 0.01) * (1 / n + 1 / max(nb, 1))
    z = (obs - exp) / math.sqrt(var)
    if (direction == "down" and obs >= exp) or (direction == "up" and obs <= exp):
        return None  # only the harmful direction raises an alarm
    if _p_two_sided(z) < alpha and abs(obs - exp) >= min_delta:
        return DriftSignal(name, kind, round(z, 2), round(exp, 3), round(obs, 3), f"{exp:.1%} -> {obs:.1%} (mix-adjusted)")
    return None


def detect(base, cur, *, psi_thresh: float = 0.2, input_psi: float = 0.1, alpha: float = 0.001, min_delta: float = 0.05,
           min_n: int = 30, cost_rel: float = 0.3) -> list[DriftSignal]:
    if len(base) < min_n or len(cur) < min_n:
        return []
    sig: list[DriftSignal] = []

    bt, ct = Counter(r.task_type for r in base), Counter(r.task_type for r in cur)
    psi = _psi(_norm(bt), _norm(ct))
    new_types = set(ct) - set(bt)
    if psi > input_psi or new_types:  # PSI 0.1-0.25 is conventionally a 'moderate' shift
        sig.append(DriftSignal("task_mix", "input", round(psi, 3), 0.0, 0.0, f"PSI={psi:.2f} new_types={sorted(new_types)}"))

    run_rates = {
        "escalation_rate": lambda r: r.escalations > 0,
        "reject_rate": lambda r: r.rejects > 0,
        "unverified_rate": lambda r: not r.verified,
        "retry_rate": lambda r: r.attempts > 1,
    }
    for name, fn in run_rates.items():
        s = _rate_signal(name, "behavior", [(r.task_type, fn(r)) for r in base], [(r.task_type, fn(r)) for r in cur],
                         alpha, min_delta, min_n, direction="up")
        if s:
            sig.append(s)

    def plan_calls(runs, tier=None):
        return [(r.task_type, e) for r in runs for e in r.events
                if e["kind"] == "llm" and e["role"] == "plan" and not e["cache_hit"] and (tier is None or e["first_tier"] == tier)]

    for tier in TIERS:  # a DROP in first-attempt validity at a tier = that tier's outputs got worse
        s = _rate_signal(f"tier_first_valid:{tier}", "behavior", [(t, e["first_valid"]) for t, e in plan_calls(base, tier)],
                         [(t, e["first_valid"]) for t, e in plan_calls(cur, tier)], alpha, min_delta, min_n, direction="down")
        if s:
            sig.append(s)

    s = _rate_signal("cache_hit_rate", "traffic",
                     [(r.task_type, e["cache_hit"]) for r in base for e in r.events if e["kind"] == "llm" and e["role"] == "plan"],
                     [(r.task_type, e["cache_hit"]) for r in cur for e in r.events if e["kind"] == "llm" and e["role"] == "plan"],
                     alpha, 0.10, min_n)
    if s:
        sig.append(s)

    # Steps per run: PSI of mix-adjusted baseline vs current.
    def steps(r):
        return min(sum(1 for e in r.events if e["kind"] == "tool"), 6)

    bdist = defaultdict(Counter)
    for r in base:
        bdist[r.task_type][steps(r)] += 1
    covered = [r for r in cur if sum(bdist[r.task_type].values()) >= 10]
    if len(covered) >= min_n:
        w = Counter(r.task_type for r in covered)
        adj: Counter = Counter()
        for t, c in w.items():
            for k, p in _norm(bdist[t]).items():
                adj[k] += c / len(covered) * p
        p_steps = _psi(dict(adj), _norm(Counter(steps(r) for r in covered)))
        if p_steps > psi_thresh:
            sig.append(DriftSignal("steps_per_run", "behavior", round(p_steps, 3), 0.0, 0.0, f"PSI={p_steps:.2f}"))

    r = _adjusted([(x.task_type, x.cost) for x in base], [(x.task_type, x.cost) for x in cur])
    if r and r[0] > 0:
        exp, obs, n, _, vals = r
        sd = math.sqrt(sum((v - obs) ** 2 for v in vals) / max(n - 1, 1)) or 1e-9
        z, rel = (obs - exp) / (sd / math.sqrt(n)), (obs - exp) / exp
        if abs(rel) > cost_rel and abs(z) > 3:
            sig.append(DriftSignal("cost_per_run", "behavior", round(z, 2), round(exp, 5), round(obs, 5), f"{rel:+.0%} (mix-adjusted)"))
    return sig

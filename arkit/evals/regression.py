"""Regression gate with statistics, not eyeballing.

For each metric and task-type group we compute the paired per-task difference (candidate - baseline)
and a 95% bootstrap CI. Rules:
  FAIL  if the CI of `success` sits entirely below 0 in any group with n >= min_group_n,
        or the CI of overall `step_acc` sits entirely below 0
  FAIL  if cost rises > max_cost_increase without a significant success gain
  WARN  if the mean drop exceeds `tolerance` but the CI still includes 0 (underpowered)
Per-group checks run several comparisons; treat a lone borderline group failure as a prompt to
collect more cases, not as proof.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

METRICS = ("success", "step_acc", "tool_sim")


def paired_bootstrap(diffs: list[float], n_boot: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    n = len(diffs)
    if n == 0:
        return 0.0, 0.0, 0.0
    mean = sum(diffs) / n
    if all(d == diffs[0] for d in diffs):
        return mean, mean, mean
    rng = random.Random(seed)
    boots = sorted(sum(rng.choice(diffs) for _ in range(n)) / n for _ in range(n_boot))
    return mean, boots[int(0.025 * n_boot)], boots[int(0.975 * n_boot) - 1]


@dataclass
class Delta:
    group: str
    metric: str
    n: int
    mean: float
    lo: float
    hi: float
    verdict: str


@dataclass
class GateResult:
    passed: bool
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    deltas: list[Delta] = field(default_factory=list)
    cost_change: float = 0.0

    def table(self) -> str:
        rows = [f"{'group':<12}{'metric':<10}{'n':>4}  {'delta':>8}  {'95% CI':<20}verdict"]
        for d in self.deltas:
            rows.append(f"{d.group:<12}{d.metric:<10}{d.n:>4}  {d.mean:>+8.3f}  [{d.lo:>+7.3f},{d.hi:>+7.3f}]  {d.verdict}")
        return "\n".join(rows)


def compare(base, cand, *, tolerance: float = 0.05, max_cost_increase: float = 0.25,
            min_group_n: int = 20, seed: int = 0) -> GateResult:
    b, c = {s.task_id: s for s in base}, {s.task_id: s for s in cand}
    ids = sorted(set(b) & set(c))
    groups = {"overall": ids}
    for i in ids:
        groups.setdefault(b[i].task_type, []).append(i)

    res = GateResult(passed=True)
    improved_overall = False
    for g, gids in groups.items():
        for m in METRICS:
            diffs = [getattr(c[i], m) - getattr(b[i], m) for i in gids]
            mean, lo, hi = paired_bootstrap(diffs, seed=seed)
            verdict = "ok"
            if len(gids) >= min_group_n:
                if hi < 0:
                    verdict = "REGRESSION"
                elif mean < -tolerance:
                    verdict = "warn"
                elif lo > 0:
                    verdict = "improved"
            res.deltas.append(Delta(g, m, len(gids), mean, lo, hi, verdict))
            if m == "success" and g == "overall" and verdict == "improved":
                improved_overall = True
            if verdict == "REGRESSION" and (m == "success" or (m == "step_acc" and g == "overall")):
                res.passed = False
                res.reasons.append(f"{m} regressed in '{g}': {mean:+.3f} (95% CI {lo:+.3f}..{hi:+.3f}, n={len(gids)})")
            elif verdict == "warn":
                res.warnings.append(f"{m} dropped {mean:+.3f} in '{g}' but CI includes 0 (n={len(gids)}); collect more cases")

    base_cost = sum(b[i].cost for i in ids) / max(1, len(ids))
    cand_cost = sum(c[i].cost for i in ids) / max(1, len(ids))
    res.cost_change = (cand_cost / base_cost - 1) if base_cost > 0 else 0.0
    if res.cost_change > max_cost_increase and not improved_overall:
        res.passed = False
        res.reasons.append(f"cost up {res.cost_change:+.0%} without a significant quality gain")
    return res

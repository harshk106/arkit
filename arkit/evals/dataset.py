"""Synthetic tasks with gold trajectories (gold plan + gold answer) and a traffic generator."""
from __future__ import annotations

import math
import random

from ..core import Task
from ..tools import KB, PLANS, calculator, fmt

REFUND_T = [
    "What is the refund window in days for the {p} plan?",
    "How many days is the refund window on the {p} plan?",
    "For the {p} plan, how long is the refund period in days?",
]
SEAT_T = [
    "What is the maximum number of seats on the {p} plan?",
    "How many seats can the {p} plan have at most?",
]
DEFAULT_COUNTS = {"math": 40, "lookup": 40, "lookup_math": 40}
DEFAULT_WEIGHTS = {"math": [0.4, 0.4, 0.2], "lookup": [1, 0, 0], "lookup_math": [0.6, 0.4, 0.0]}


def _make_one(typ: str, d: int, rng: random.Random, tid: str) -> Task:
    if typ == "math":
        a, b, c, e = (rng.randint(2, 19) for _ in range(4))
        expr = [f"{a} + {b}", f"({a} + {b}) * {c}", f"(({a} + {b}) * {c}) - {e}"][d - 1]
        return Task(tid, typ, f"What is {expr}?", d, [{"tool": "calculator", "args": {"expr": expr}}], fmt(calculator(expr)))
    if typ == "lookup":
        field = rng.choice(["refund_days", "seat_limit"])
        p = rng.choice(PLANS)
        q = rng.choice(REFUND_T if field == "refund_days" else SEAT_T).format(p=p)
        return Task(tid, typ, q, 1, [{"tool": "kb_lookup", "args": {"field": field, "plan": p}}], fmt(KB[field][p]))
    p, n = rng.choice(PLANS), rng.randint(2, 40)
    price = KB["price"][p]
    lookup = {"tool": "kb_lookup", "args": {"field": "price", "plan": p}}
    if d == 1:
        q = f"A customer buys {n} seats on the {p} plan. What is the total monthly cost?"
        expr, ans = f"{{0}} * {n}", price * n
    else:
        k = rng.randint(1, 5)
        q = f"A customer buys {n} seats on the {p} plan with a discount of {k} per seat. What is the total monthly cost?"
        expr, ans = f"({{0}} - {k}) * {n}", (price - k) * n
    return Task(tid, typ, q, d, [lookup, {"tool": "calculator", "args": {"expr": expr}}], fmt(ans))


def make_tasks(counts: dict | None = None, seed: int = 0, weights: dict | None = None, prefix: str = "t") -> list[Task]:
    rng = random.Random(seed)
    counts, weights = counts or DEFAULT_COUNTS, weights or DEFAULT_WEIGHTS
    tasks = []
    for typ, n in counts.items():
        for i in range(n):
            d = rng.choices([1, 2, 3], weights=weights[typ])[0]
            tasks.append(_make_one(typ, d, rng, f"{prefix}-{typ}-{i:04d}"))
    return tasks


def traffic(n: int, seed: int, mix: dict | None = None, weights: dict | None = None, repeat_prob: float = 0.35,
            prefix: str = "p") -> list[Task]:
    """n requests; `mix` = task-type fractions; a fraction of requests repeat recent ones (cache-relevant)."""
    mix = mix or {"math": 0.34, "lookup": 0.33, "lookup_math": 0.33}
    counts = {t: math.ceil(n * f) + 5 for t, f in mix.items()}
    pool = make_tasks(counts, seed, weights, prefix)
    rng = random.Random(seed + 1)
    rng.shuffle(pool)
    out, hist, it = [], [], iter(pool)
    for _ in range(n):
        t = rng.choice(hist[-60:]) if hist and rng.random() < repeat_prob else next(it)
        hist.append(t)
        out.append(t)
    return out


def load_tasks(path) -> list[Task]:
    """Load a jsonl regression set (e.g. cases promoted from production incidents)."""
    import json
    from pathlib import Path

    p = Path(path)
    if not p.exists():
        return []
    return [Task(**json.loads(x)) for x in p.read_text().splitlines() if x.strip()]

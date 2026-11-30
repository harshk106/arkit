"""Model interface plus a deterministic simulator.

`MockLLM` stands in for real providers. It receives oracle hints under `meta["sim"]`
(gold plan, whether the answer is correct) and corrupts them with tier-dependent
probability. A real provider adapter would implement the same `complete()` and ignore
`meta["sim"]`. Everything downstream (router, cache, evals, drift) is provider-agnostic.
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import random
import re
from dataclasses import dataclass, field

from .tools import PLANS

TIER_COST = {"small": 0.0002, "medium": 0.003, "large": 0.015}  # $ per 1k tokens
TIER_LAT = {"small": 80.0, "medium": 250.0, "large": 700.0}  # ms, simulated
BASE_ERR = {"small": 0.30, "medium": 0.10, "large": 0.02}

_NUM = re.compile(r"(?<![{\d])\d+(?![\d}])")


@dataclass
class LLMRequest:
    role: str
    prompt: str
    tier: str
    meta: dict = field(default_factory=dict)


@dataclass
class LLMResponse:
    text: str
    tier: str
    tokens_in: int
    tokens_out: int
    cost: float
    latency_ms: float


def _corrupt(plan: list, rng: random.Random) -> str:
    r = rng.random()
    if r < 0.30:  # detectable: unknown tool
        return json.dumps([{"tool": "calc", "args": {}}])
    if r < 0.45:  # detectable: malformed JSON
        return "{not valid json"
    # silent: well-formed but wrong
    plan = copy.deepcopy(plan)
    if rng.random() < 0.35 and len(plan) > 1:
        return json.dumps(plan[:-1])
    for s in plan:
        if s["tool"] == "calculator" and _NUM.search(s["args"]["expr"]):
            s["args"]["expr"] = _NUM.sub(lambda m: str(int(m.group()) + 1), s["args"]["expr"], count=1)
            return json.dumps(plan)
    for s in plan:
        if s["tool"] == "kb_lookup":
            s["args"]["plan"] = rng.choice([p for p in PLANS if p != s["args"]["plan"]])
            return json.dumps(plan)
    return json.dumps(plan[:-1] or plan)


class MockLLM:
    def __init__(self, time_scale: float = 0.0, degrade: dict | None = None, provider_drift: dict | None = None):
        self.time_scale = time_scale
        self.degrade = degrade or {}  # {(tier, task_type): extra_error}  simulates a bad prompt/version
        self.provider_drift = provider_drift or {}  # {tier: extra_error}   simulates a silent provider change
        self.calls = 0
        self.calls_by_tier = {"small": 0, "medium": 0, "large": 0}
        self.inflight = 0
        self.max_inflight = 0

    @staticmethod
    def _rng(role: str, tier: str, sim: dict) -> random.Random:
        key = f"{sim.get('task_id')}|{role}|{tier}|{sim.get('attempt')}|{sim.get('salt', '')}"
        return random.Random(int(hashlib.md5(key.encode()).hexdigest()[:12], 16))

    async def complete(self, req: LLMRequest) -> LLMResponse:
        sim = req.meta.get("sim", {})
        rng = self._rng(req.role, req.tier, sim)
        self.calls += 1
        self.calls_by_tier[req.tier] += 1
        if req.role == "plan":
            d = sim.get("difficulty", 1)
            p = BASE_ERR[req.tier] * (1 + 0.6 * (d - 1))
            p += self.degrade.get((req.tier, sim.get("task_type")), 0.0)
            p += self.provider_drift.get(req.tier, 0.0)
            p = min(0.95, p)
            text = json.dumps(sim["gold_plan"]) if rng.random() >= p else _corrupt(sim["gold_plan"], rng)
        elif req.role == "verify":
            err = min(0.5, BASE_ERR[req.tier] * 0.5)
            correct = bool(sim["correct"])
            verdict = correct if rng.random() >= err else (not correct)
            text = json.dumps({"verdict": "accept" if verdict else "reject"})
        else:
            raise ValueError(f"unknown role {req.role}")
        tin, tout = len(req.prompt) // 4 + 1, len(text) // 4 + 1
        cost = (tin + tout) / 1000 * TIER_COST[req.tier]
        lat = TIER_LAT[req.tier] * (1 + tout / 200)
        self.inflight += 1
        self.max_inflight = max(self.max_inflight, self.inflight)
        try:
            if self.time_scale > 0:
                await asyncio.sleep(lat / 1000 * self.time_scale)
        finally:
            self.inflight -= 1
        return LLMResponse(text, req.tier, tin, tout, cost, lat)

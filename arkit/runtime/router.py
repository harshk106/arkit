"""Cascade router: start cheap, escalate on invalid output, respect flag overrides.

Flags read on every call (so an incident can change routing without a deploy):
  route.min_tier  - floor tier; requests never start below it
  route.cascade   - set False to disable escalation (debugging / cost freeze)
"""
from __future__ import annotations

from ..core import TIERS
from ..llm import LLMRequest


class Router:
    def __init__(self, llm, cache, flags):
        self.llm, self.cache, self.flags = llm, cache, flags

    async def call(
        self,
        role: str,
        prompt: str,
        *,
        cache_text: str | None = None,
        meta: dict | None = None,
        start_tier: str = "small",
        cascade: bool = True,
        use_cache: bool = False,
        validate=None,
    ) -> dict:
        floor = self.flags.get("route.min_tier", "small")
        idx = max(TIERS.index(start_tier), TIERS.index(floor))
        cascade = cascade and bool(self.flags.get("route.cascade", True))

        if use_cache and cache_text:
            hit = self.cache.get(role, cache_text)
            if hit:
                value, sim = hit
                return {
                    "text": value, "tier": "cache", "cost": 0.0, "latency_ms": 1.0, "cache_hit": True,
                    "escalations": 0, "valid": True, "tried": [], "first_tier": "cache", "first_valid": True,
                    "sim": round(sim, 3),
                }

        cost = lat = 0.0
        esc = 0
        tried: list[str] = []
        first_tier = TIERS[idx]
        first_valid = None
        while True:
            tier = TIERS[idx]
            resp = await self.llm.complete(LLMRequest(role, prompt, tier, meta or {}))
            cost += resp.cost
            lat += resp.latency_ms
            tried.append(tier)
            valid = validate(resp.text) if validate else True
            if first_valid is None:
                first_valid = valid
            if valid or not cascade or idx == len(TIERS) - 1:
                return {
                    "text": resp.text, "tier": tier, "cost": cost, "latency_ms": lat, "cache_hit": False,
                    "escalations": esc, "valid": valid, "tried": tried,
                    "first_tier": first_tier, "first_valid": first_valid,
                }
            idx += 1
            esc += 1

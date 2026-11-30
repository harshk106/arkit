"""Real provider adapter: routes LLMRequest to a local Ollama model over its HTTP API.

Implements the same `complete(LLMRequest) -> LLMResponse` contract as `MockLLM`, so it drops
into `Router`/`Agent` unchanged -- see the README's "Next steps". It deliberately never reads
`req.meta["sim"]`: that's the simulator's oracle (gold plan, whether the answer is correct), and
a real model never gets that.

Zero extra dependencies: `urllib` (stdlib) run off the event loop via `asyncio.to_thread`.
"""
from __future__ import annotations

import asyncio
import json
import time
import urllib.error
import urllib.request

from ..core import TIERS
from ..llm import LLMRequest, LLMResponse

# Deliberately NOT using Ollama's `format: "json"` here: on this model/version it biases output
# toward wrapping in an arbitrary object (e.g. `{}` or `{"numbers": [...]}`)  even when the prompt
# asks for a bare array. A clear system instruction plus the schema+example in agent.PLAN_PROMPT
# gets a clean, unwrapped array far more reliably -- verified empirically against qwen2.5:3b.
SYSTEM = {
    "plan": "You are a tool-planning engine. Even for trivial arithmetic, express the computation "
            "as a calculator tool call -- never answer directly. Output ONLY the JSON array "
            "described in the prompt. No prose, no markdown code fences, no explanation.",
    "verify": "You are a strict answer checker. Output ONLY the JSON object described in the prompt. "
              "No prose, no markdown code fences.",
}


class OllamaLLM:
    """One real local model stands in for all 3 simulated tiers (no real cascade available).

    cost is always 0.0 (local inference, not metered) -- cost-based comparisons in evals.regression
    won't mean anything run against this provider; look at success/step_acc/escalation instead.
    """

    def __init__(self, model: str = "qwen2.5:3b", host: str = "http://localhost:11434", timeout: float = 120.0):
        self.model, self.host, self.timeout = model, host, timeout
        self.calls = 0
        self.calls_by_tier = {t: 0 for t in TIERS}

    async def complete(self, req: LLMRequest) -> LLMResponse:
        self.calls += 1
        self.calls_by_tier[req.tier] = self.calls_by_tier.get(req.tier, 0) + 1
        t0 = time.perf_counter()
        data = await asyncio.to_thread(self._generate, SYSTEM.get(req.role, ""), req.prompt)
        latency_ms = (time.perf_counter() - t0) * 1000
        text = data.get("response", "").strip()
        tin = data.get("prompt_eval_count") or len(req.prompt) // 4 + 1
        tout = data.get("eval_count") or len(text) // 4 + 1
        return LLMResponse(text, req.tier, tin, tout, 0.0, latency_ms)

    def _generate(self, system: str, prompt: str) -> dict:
        body = json.dumps({
            # temperature > 0: at 0.0 every retry on this one real model reproduces the exact same
            # output, so a malformed first attempt can never self-correct -- the retry machinery
            # the rest of arkit relies on needs some variance to have a chance of working here.
            "model": self.model, "system": system, "prompt": prompt,
            "stream": False, "options": {"temperature": 0.3},
        }).encode()
        req = urllib.request.Request(f"{self.host}/api/generate", data=body,
                                      headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.URLError as exc:
            raise ConnectionError(
                f"can't reach Ollama at {self.host} -- is `ollama serve` running and is "
                f"'{self.model}' pulled (`ollama pull {self.model}`)?"
            ) from exc

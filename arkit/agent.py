"""Reference agent: plan -> execute tools -> verify -> (retry on a stronger tier).

Small on purpose. The point is the machinery around it: every model/tool call is a
durable step, routed through the cascade router, and recorded as a trajectory event.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass

from .core import TIERS, RunResult, Task
from .runtime.durable import Durable, Journal, SimulatedCrash
from .tools import KB, REQUIRED, TOOLS, fmt


# Full schema + an example, not just tool names: MockLLM ignores this entirely (it answers from
# meta["sim"]'s oracle hints), but a real provider needs this much detail to reliably produce a
# plan `validate_plan` will accept.
PLAN_PROMPT = """\
Plan tool calls to answer this question: {question}

Reply with ONLY a JSON array of steps, no prose, no markdown fences. Each step is an OBJECT
{{"tool": <name>, "args": {{...}}}} -- never a bare [tool_name, args] pair, even for a single step.
Even a trivial arithmetic question must be expressed as a calculator call -- never answer directly.

Tools:
  calculator(expr) -- a +-*/ arithmetic expression over plain numbers; use {{0}}, {{1}}, ... to
    refer to an earlier step's result.
  kb_lookup(field, plan) -- field is one of price, refund_days, seat_limit; plan is one of
    basic, pro, enterprise.

Example (arithmetic only): [{{"tool": "calculator", "args": {{"expr": "2 + 3"}}}}]
Example (lookup then arithmetic): [{{"tool": "kb_lookup", "args": {{"field": "price", "plan": "pro"}}}}, \
{{"tool": "calculator", "args": {{"expr": "{{0}} * 3"}}}}]"""

VERIFY_PROMPT = """\
Question: {question}
Plan: {plan}
Answer: {answer}
Is this answer correct? Reply with ONLY {{"verdict": "accept"}} or {{"verdict": "reject"}}, no prose."""


@dataclass
class AgentConfig:
    name: str
    start_tier: str = "medium"
    cascade: bool = False
    verify: bool = True
    use_cache: bool = False
    max_attempts: int = 2
    verify_tier: str = "medium"


CONFIGS = {
    # Always-medium, verified, one retry. The reference everything else is compared to.
    "v1-baseline": AgentConfig("v1-baseline", start_tier="medium", cascade=False, verify=True, max_attempts=2),
    # "Optimization": cheapest tier, no verification, one shot. Cheap and fragile.
    "v2-cost-cut": AgentConfig("v2-cost-cut", start_tier="small", cascade=False, verify=False, max_attempts=1),
    # Cascade + guarded cache + verification + retries that climb tiers.
    "v3-routed": AgentConfig("v3-routed", start_tier="small", cascade=True, verify=True, use_cache=True, max_attempts=3),
}


def validate_plan(text: str) -> bool:
    try:
        plan = json.loads(text)
    except Exception:
        return False
    if not isinstance(plan, list) or not plan or len(plan) > 4:
        return False
    for s in plan:
        if not isinstance(s, dict) or s.get("tool") not in TOOLS:
            return False
        args = s.get("args")
        if not isinstance(args, dict) or any(k not in args for k in REQUIRED[s["tool"]]):
            return False
        if s["tool"] == "kb_lookup" and (args["field"] not in KB or args["plan"] not in KB["price"]):
            return False
    return True


class Agent:
    def __init__(self, cfg: AgentConfig, router, journal: Journal):
        self.cfg, self.router, self.journal = cfg, router, journal

    async def run(self, task: Task, run_id: str, *, salt: str = "", crash_after: int | None = None,
                  source: str = "eval", ts: float | None = None) -> RunResult:
        done = self.journal.result(run_id)
        if done:  # exactly-once: finished runs are returned, never re-executed
            return RunResult.from_dict(done)
        self.journal.start(run_id, {"task": asdict(task), "salt": salt, "source": source, "ts": ts})
        dur = Durable(self.journal, run_id, crash_after)
        try:
            result = await self._execute(task, run_id, salt, dur, source, ts if ts is not None else time.time())
        except SimulatedCrash:
            raise  # leave status='running' so recover() picks it up, like a real process death
        except Exception:
            self.journal.finish(run_id, "failed")
            raise
        self.journal.finish(run_id, "done", result.to_dict())
        return result

    async def recover(self) -> list[RunResult]:
        out = []
        for run_id, payload in self.journal.incomplete():
            t = Task(**payload["task"])
            out.append(await self.run(t, run_id, salt=payload["salt"], source=payload["source"], ts=payload["ts"]))
        return out

    async def _execute(self, task: Task, run_id: str, salt: str, dur: Durable, source: str, ts: float) -> RunResult:
        cfg = self.cfg
        ev: list[dict] = []
        acc = dict(cost=0.0, lat=0.0, calls=0, hits=0, esc=0, rejects=0, replayed=0)

        def account(out: dict, rep: bool, role: str, attempt: int) -> dict:
            e = {
                "kind": "llm", "role": role, "attempt": attempt, "tier": out["tier"], "valid": out["valid"],
                "cache_hit": out["cache_hit"], "first_tier": out["first_tier"], "first_valid": out["first_valid"],
                "esc": out["escalations"], "replayed": rep,
            }
            ev.append(e)
            acc["hits"] += int(out["cache_hit"])
            acc["esc"] += out["escalations"]
            if rep:
                acc["replayed"] += 1
            else:
                acc["cost"] += out["cost"]
                acc["lat"] += out["latency_ms"]
                acc["calls"] += len(out["tried"])
            return e

        base_idx = TIERS.index(cfg.start_tier)
        answer, verified, attempts, plan_used = "", False, 0, []
        for attempt in range(cfg.max_attempts):
            attempts += 1
            start = TIERS[min(base_idx + attempt, len(TIERS) - 1)]
            sim = {"task_id": task.id, "task_type": task.type, "difficulty": task.difficulty,
                   "gold_plan": task.gold_plan, "attempt": attempt, "salt": salt}
            prompt = PLAN_PROMPT.format(question=task.question)
            out, rep = await dur.step(
                f"plan:{attempt}",
                lambda: self.router.call(
                    "plan", prompt, cache_text=task.question, meta={"sim": sim}, start_tier=start,
                    cascade=cfg.cascade, use_cache=cfg.use_cache and attempt == 0, validate=validate_plan),
            )
            account(out, rep, "plan", attempt)
            if not out["valid"]:
                continue

            plan = json.loads(out["text"])
            results: list = []
            tools_ok = True
            for i, step in enumerate(plan):
                async def run_tool(step=step, results=results):
                    try:
                        return {"ok": True, "value": TOOLS[step["tool"]](step["args"], results)}
                    except Exception as exc:  # tool errors are data, not crashes
                        return {"ok": False, "error": type(exc).__name__}

                t_out, t_rep = await dur.step(f"tool:{attempt}:{i}", run_tool)
                ev.append({"kind": "tool", "tool": step["tool"], "ok": t_out["ok"], "attempt": attempt, "replayed": t_rep})
                if t_rep:
                    acc["replayed"] += 1
                if not t_out["ok"]:
                    tools_ok = False
                    break
                results.append(t_out["value"])
            plan_used = plan
            if not tools_ok:
                continue
            answer = fmt(results[-1])

            if not cfg.verify:
                break
            vsim = {**sim, "correct": answer == task.gold_answer}
            vprompt = VERIFY_PROMPT.format(question=task.question, plan=out["text"], answer=answer)
            v, vrep = await dur.step(
                f"verify:{attempt}",
                lambda: self.router.call("verify", vprompt, meta={"sim": vsim}, start_tier=cfg.verify_tier,
                                         cascade=False, use_cache=False),
            )
            e = account(v, vrep, "verify", attempt)
            verdict = json.loads(v["text"])["verdict"]
            e["verdict"] = verdict
            if verdict == "accept":
                verified = True
                if cfg.use_cache and not out["cache_hit"]:
                    # Only verified plans are cached, so a silently wrong plan never poisons the cache.
                    self.router.cache.put("plan", task.question, out["text"])
                break
            acc["rejects"] += 1

        last_tools = [e["tool"] for e in ev if e["kind"] == "tool" and e["attempt"] == max((x["attempt"] for x in ev if x["kind"] == "tool"), default=0)]
        return RunResult(
            run_id=run_id, task_id=task.id, task_type=task.type, agent=cfg.name, question=task.question,
            answer=answer, success=answer == task.gold_answer, verified=verified, plan=plan_used,
            tools=last_tools, events=ev, cost=acc["cost"], latency_ms=acc["lat"], llm_calls=acc["calls"],
            cache_hits=acc["hits"], escalations=acc["esc"], rejects=acc["rejects"], attempts=attempts,
            replayed_steps=acc["replayed"], ts=ts, source=source,
        )

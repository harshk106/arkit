from __future__ import annotations

from ..core import RunResult, Task
from ..runtime.queue import run_many
from .metrics import CaseScore, score_case


async def evaluate(make_agent, tasks: list[Task], concurrency: int = 8, salt: str = "") -> tuple[list[CaseScore], list[RunResult]]:
    """Run one agent over a task set. `make_agent` must return a FRESH agent (own cache and journal).

    Model noise is seeded by (task, role, tier, attempt, salt); with the same salt, two agents
    face identical randomness at the same tier (common random numbers), which tightens paired comparisons.
    """
    agent = make_agent()
    factories = [(lambda t=t: agent.run(t, f"{agent.cfg.name}:{t.id}", salt=salt)) for t in tasks]
    results = await run_many(factories, concurrency)
    return [score_case(r, t) for r, t in zip(results, tasks)], results

from __future__ import annotations

from dataclasses import dataclass, field, asdict

TIERS = ["small", "medium", "large"]


@dataclass
class Task:
    id: str
    type: str  # math | lookup | lookup_math
    question: str
    difficulty: int  # 1..3
    gold_plan: list
    gold_answer: str


@dataclass
class RunResult:
    run_id: str
    task_id: str
    task_type: str
    agent: str
    question: str = ""
    answer: str = ""
    # Ground truth. Only available in evals / simulations. Drift detection never reads it.
    success: bool = False
    verified: bool = False
    plan: list = field(default_factory=list)  # plan of the last executed attempt
    tools: list = field(default_factory=list)  # tool names of the last executed attempt
    events: list = field(default_factory=list)
    cost: float = 0.0  # spend in THIS process; replayed (journaled) steps cost 0
    latency_ms: float = 0.0
    llm_calls: int = 0  # provider calls made in this process
    cache_hits: int = 0
    escalations: int = 0
    rejects: int = 0
    attempts: int = 0
    replayed_steps: int = 0
    ts: float = 0.0
    source: str = "eval"

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "RunResult":
        return RunResult(**d)

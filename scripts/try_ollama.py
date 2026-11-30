"""Run the real v3-routed agent (plan -> tools -> verify -> retry) against a local Ollama model
on a small set of real tasks -- no simulation, no oracle hints. Needs `ollama serve` running
with the model already pulled (`ollama pull <model>`).

  python scripts/try_ollama.py [model] [n_per_type]

Prints per-task pass/fail and the same success/step_acc/escalation summary `arkit.demo evals`
prints for the simulator, except every number here comes from a real completion.
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arkit.evals.dataset import make_tasks  # noqa: E402
from arkit.evals.harness import evaluate  # noqa: E402
from arkit.evals.metrics import summarize  # noqa: E402
from arkit.providers.ollama import OllamaLLM  # noqa: E402
from arkit.scenarios import make_agent  # noqa: E402

MODEL = sys.argv[1] if len(sys.argv) > 1 else "qwen2.5:3b"
N_PER_TYPE = int(sys.argv[2]) if len(sys.argv) > 2 else 4


async def main():
    tasks = make_tasks({"math": N_PER_TYPE, "lookup": N_PER_TYPE, "lookup_math": N_PER_TYPE}, seed=1)
    llm = OllamaLLM(model=MODEL)
    print(f"model={MODEL}  tasks={len(tasks)}  (this calls the real model once per plan/verify attempt -- can take a while)\n")

    scores, results = await evaluate(lambda: make_agent("v3-routed", llm=llm), tasks, concurrency=2)

    for r, t in zip(results, tasks):
        mark = "PASS" if r.success else "FAIL"
        print(f"[{mark}] {t.type:<12} {t.question}\n       got={r.answer!r} gold={t.gold_answer!r} "
              f"attempts={r.attempts} verified={r.verified} escalations={r.escalations}")

    s = summarize(scores)["overall"]
    lo, hi = s["success_ci"]
    print(f"\nsuccess {s['success']:.1%} [{lo:.1%},{hi:.1%}]  step_acc {s['step_acc']:.2f}  "
          f"efficiency {s['efficiency']:.2f}  escalated {s['escalation_rate']:.0%}  "
          f"({llm.calls} real model calls)")


if __name__ == "__main__":
    asyncio.run(main())

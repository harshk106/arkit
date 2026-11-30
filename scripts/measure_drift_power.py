"""How often does the drift detector alarm? Measures false alarms (no drift) and detection power
(small-tier silent degradation of different sizes) over repeated simulated windows.

  python scripts/measure_drift_power.py [window_size]
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arkit.demo import make_agent, run_window  # noqa: E402
from arkit.evals.dataset import traffic  # noqa: E402
from arkit.flags import LocalFlags  # noqa: E402
from arkit.llm import MockLLM  # noqa: E402
from arkit.evals.metrics import wilson  # noqa: E402
from arkit.monitor.drift import detect  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 300
TRIALS = 30


def trial(extra_error: float, seed0: int):
    llm = MockLLM()
    agent = make_agent("v3-routed", llm=llm, flags=LocalFlags())
    asyncio.run(run_window(agent, traffic(300, seed0), 0, 1000, None, "warm"))
    base = asyncio.run(run_window(agent, traffic(400, seed0 + 1), 1000, 1000, None, "base"))
    llm.provider_drift = {"small": extra_error} if extra_error else {}
    cur = asyncio.run(run_window(agent, traffic(N, seed0 + 2), 2000, 1000, None, "cur"))
    return any(s.kind == "behavior" for s in detect(base, cur))


for extra in (0.0, 0.10, 0.20, 0.35):
    hits = sum(trial(extra, 1000 + 10 * i) for i in range(TRIALS))
    label = "false alarms (no drift)" if extra == 0 else f"detected, +{extra:.2f} small-tier error"
    lo, hi = wilson(hits, TRIALS)
    print(f"window={N:<4} {label:<34} {hits:>2}/{TRIALS}  ({hits / TRIALS:.0%}, 95% CI {lo:.0%}-{hi:.0%})")

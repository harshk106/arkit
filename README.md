# arkit: agent reliability, end to end

Most "AI agent" projects show a model doing a task. This shows what it takes to **trust** an
agent in production: catch a regression before it ships (statistics, not vibes), survive a crash
mid-run without double-billing or repeating side effects, detect a silently degraded model with
*no labels available*, and route an incident to mitigation and back — wired around one small
reference agent (plan → tools → verify → retry), dependency-free, 28 passing tests.

**[Live demo →](#) <!-- fill in after Render deploy --></br>**
Dashboard streaming the same 5 scenarios below over SSE. Free-tier host: the first load after
~15 minutes idle wakes a sleeping instance and can take 30–60s — that's the host, not the app.

![Overview](docs/screenshots/overview.png)
![Evals & regression gate](docs/screenshots/evals.png)

## What's actually implemented

| Layer | What is implemented | Where |
|---|---|---|
| **Runtime** | Cascade model routing with flag overrides; guarded semantic cache (similarity **and** exact number/entity match, only verified plans cached); durable async execution on a SQLite step journal (crash, resume, exactly-once, non-determinism detection); bounded concurrency | `arkit/runtime/`, `arkit/agent.py` |
| **Evals** | Synthetic tasks with gold *trajectories*; trajectory metrics (tool sequence, tool+argument accuracy, efficiency, cost); statistical regression gate (paired bootstrap CI, per-task-type checks, cost rule) | `arkit/evals/` |
| **Monitor** | Trace store; **label-free** drift detection (mix-adjusted rates and distributions, input vs behavior drift); incident loop (triage queue, flag mitigation, recovery check, canary-gated release, promotion of failures into the regression set) | `arkit/monitor/` |

## Run

```bash
python -m pytest -q                # 28 tests
python -m arkit.demo               # all scenarios; or: evals | durable | cache | async | prod
python scripts/measure_drift_power.py   # false-alarm rate and detection power of the drift detector
```

## Dashboard

A live dashboard over the same 5 scenarios, streamed over SSE instead of printed to a terminal.
Two ways to run it:

```bash
# one container, one origin — what the live demo runs
docker build -t arkit-dashboard .
docker run -p 8000:8000 arkit-dashboard       # http://localhost:8000

# or two dev processes, with hot reload on both sides
python -m pip install -e .[ui] && python -m arkit.api     # backend on :8000
cd frontend && npm install && npm run dev                 # frontend on :5173, proxies /api
```

The scenarios themselves live in `arkit/scenarios.py` as event-yielding async generators — the
terminal demo, the API, and the Docker image all drive off the same code, so they can't drift
apart. `render.yaml` deploys the Docker image as a single free-tier Render web service.

## Real provider: Ollama

`arkit/providers/ollama.py` implements the same `complete(LLMRequest) -> LLMResponse` contract as
`MockLLM`, routed to a local model over Ollama's HTTP API (stdlib `urllib`, no extra dependency).
It never reads `req.meta["sim"]` — that's the simulator's oracle, and a real model doesn't get it.

```bash
ollama pull qwen2.5:3b      # or any model you already have
python scripts/try_ollama.py qwen2.5:3b 3    # the real v3-routed agent against 9 real tasks
```

Set `ARKIT_LLM=ollama` (and optionally `ARKIT_OLLAMA_MODEL=<name>`, default `qwen2.5:3b`) before
running `python -m arkit.demo evals` or the dashboard to point the *whole* eval/demo at the real
model instead of the simulator. That run is 3 configs × 120 tasks — expect it to take a while
against a local model; `scripts/try_ollama.py` is the fast way to look first. (The live demo above
never does this — it's always `MockLLM`, since there's no Ollama server to reach from a public host.)

**What actually happened running this against `qwen2.5:3b` (9 tasks, 3 per type):** lookup-only
tasks (single tool call) passed reliably; pure-arithmetic and lookup-then-calculate tasks mostly
didn't — the model repeatedly over-complicates a trivial single-step plan into invented
multi-step references (`{0}`, `step1_result`) that don't resolve, and `validate_plan` correctly
rejects the result. One case is worse: the model's own **verify** step *accepted* a wrong answer
(600 vs. gold 400) — the verifier is exactly as fallible as the model doing the work, which is
precisely the failure mode the regression gate and drift detector exist to catch in aggregate,
not any single verify call. Net: 33% success over this (small) real sample — see "honest limits"
below for why 9 tasks isn't enough to trust that number either.

## Read this before trusting any number

**All model calls are simulated** by `MockLLM`, which corrupts oracle answers with tier-dependent probability.
The demo shows the *machinery* behaving correctly (the gate rejects a cost-cut agent, a crashed run resumes
without repeating model calls, the cache refuses "12 seats" for a "10 seats" entry, the detector flags a
degraded tier). It says nothing about how any real model performs. To use real models, implement
`LLM.complete(LLMRequest) -> LLMResponse` for your provider and ignore `req.meta["sim"]`.

## Findings from the simulation, and honest limits

- **Retries can hide regressions behind cost.** A degraded medium-tier model on one task type did not lower success
  (verify + retry on a stronger tier absorbed it) but raised spend, so the gate failed on *cost*, not quality
  (`test_retries_can_hide_a_quality_regression_behind_a_cost_regression`). Watch both.
- **Aggregate success can hide a localized failure.** The gate checks every task-type group, not just overall.
- **Drift detection is weakest on silent errors, and it is not free of false alarms.** It sees what the agent *does*
  (invalid outputs, escalations, verifier rejects), so well-formed wrong answers are only caught through the verifier.
  Measured with `scripts/measure_drift_power.py` (30 trials per row, 300-run windows, alpha=0.001, simulated):

  | Situation | Window flagged | 95% CI |
  |---|---|---|
  | No drift (false alarm) | 7% (2/30) | 2-21% |
  | Small tier +0.10 error | 13% (4/30) | 5-30% |
  | Small tier +0.20 error | 27% (8/30) | 14-44% |
  | Small tier +0.35 error | 53% (16/30) | 36-70% |

  So it reliably catches only large degradations, and a single window should open a *cheap, reversible* mitigation
  (raise a routing floor, queue samples), never a destructive one. The false-alarm rate is above the nominal level;
  likely contributors are multiple tests per window and cache warm-up changing which requests reach the model (not
  proven). Next improvements: require two consecutive flagged windows, sequential tests (CUSUM) across windows, a
  scheduled canary of each tier, and sampled human labels (the `needs_label.jsonl` queue exists for this).
  An earlier 12-trial run printed 0/12 false alarms; that sample was too small to mean anything.
- **Mix adjustment is by task type only.** A within-type shift (for example harder math questions) would still read
  as behavior drift. Add finer strata (difficulty proxies, question length) before trusting alarms in a real system.
- **Common random numbers** (same salt) make paired comparisons tight; it is a simulator feature, real models are noisier.
  Use more cases and repeats than the 120 used here.
- **Not production-grade:** the semantic cache is a linear scan over a hashed bag-of-words embedding; tools with
  real side effects need idempotency keys (run id + step index); SQLite is single-writer.

## Next steps

1. ~~Real provider adapter (Bedrock / Ollama)~~ — done for Ollama (`arkit/providers/ollama.py`); a
   Bedrock adapter and a larger real task set (120 tasks isn't enough to trust a real-model number)
   are still open. `MockLLM` stays the default for unit tests either way.
2. Export `RunResult.events` as OpenTelemetry spans (SigNoz, Langfuse, Phoenix).
3. `LocalFlags` -> Flagsmith / OpenFeature adapter; gate rollouts of new agent versions on the eval gate.
4. Sequential drift tests and tier canaries; sampled labeling workflow for the incident queue.

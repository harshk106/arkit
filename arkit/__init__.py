"""arkit: a small, testable reference for agent reliability engineering.

Three layers around one reference agent:
  1. runtime   - cascade model routing, guarded semantic cache, durable async execution
  2. evals     - trajectory-level scoring and a statistical regression gate
  3. monitor   - label-free drift detection and an incident loop

All model calls in this repo go through `MockLLM` by default, so results are SIMULATED.
They validate the mechanics of the harness, not the quality of any real model.
"""

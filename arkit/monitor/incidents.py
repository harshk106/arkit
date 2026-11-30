"""Incident loop: detect -> triage -> mitigate -> confirm recovery -> feed failures back into evals.

 * detect    : mix-adjusted drift signals on each window (no labels needed)
 * triage    : suspect traces (rejects, escalations, retries, unverified) go to needs_label.jsonl
 * mitigate  : tier-specific degradation raises `route.min_tier` via the flag provider (no deploy)
 * recover   : incident is 'stable' after N consecutive windows with no quality signals
 * learn     : `ingest_labeled` turns labeled suspects into regression cases for the eval gate
 * release   : a human/canary decides when to lift the mitigation (never automatic)
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..core import TIERS
from .drift import detect


@dataclass
class Incident:
    id: str
    opened_ts: float
    severity: str
    cause_hint: str
    signals: list
    sample_run_ids: list
    actions: list
    status: str = "open"  # open -> stable -> closed
    clear_windows: int = 0
    mitigations: dict = field(default_factory=dict)  # flag -> previous value, for release()


class IncidentLoop:
    def __init__(self, baseline, flags, workdir, clear_needed: int = 2):
        self.baseline, self.flags, self.clear_needed = baseline, flags, clear_needed
        self.dir = Path(workdir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.queue_path = self.dir / "needs_label.jsonl"
        self.log_path = self.dir / "incidents.jsonl"
        self.active: Incident | None = None
        self._n = 0

    # -- main entry ---------------------------------------------------------------------------
    def observe(self, window, now: float) -> dict:
        signals = detect(self.baseline, window)
        behavior = [s for s in signals if s.kind == "behavior"]
        quality = [s for s in behavior if s.is_quality]
        inputs = [s for s in signals if s.kind == "input"]
        sd = [s.to_dict() for s in signals]

        if self.active and self.active.status in ("open", "stable"):
            inc = self.active
            inc.clear_windows = 0 if quality else inc.clear_windows + 1
            if inc.status == "open" and inc.clear_windows >= self.clear_needed:
                inc.status = "stable"
                self._log({"event": "incident_stable", "incident": inc.id, "ts": now})
                return {"event": "incident_stable", "incident": inc.id, "signals": sd}
            return {"event": "incident_ongoing" if quality else "incident_recovering", "incident": inc.id, "signals": sd}

        if quality or len(behavior) >= 2:
            return self._open(window, quality or behavior, signals, now)
        if inputs:
            sample = self._suspects(window, any_run=True)[:25]
            self._queue(sample, None)
            self._log({"event": "input_shift", "ts": now, "signals": sd, "queued": len(sample)})
            return {"event": "input_shift", "signals": sd,
                    "action": f"queued {len(sample)} runs from shifted traffic for labeling; refresh eval set"}
        return {"event": "ok", "signals": sd}

    # -- steps --------------------------------------------------------------------------------
    def _open(self, window, driving, signals, now) -> dict:
        self._n += 1
        iid = f"INC-{self._n:03d}"
        actions, mitigations = [], {}
        tier_sigs = [s for s in driving if s.feature.startswith("tier_first_valid:")]
        for s in tier_sigs:
            tier = s.feature.split(":")[1]
            floor = TIERS[min(TIERS.index(tier) + 1, len(TIERS) - 1)]
            cur = self.flags.get("route.min_tier", "small")
            if TIERS.index(floor) > TIERS.index(cur):
                mitigations["route.min_tier"] = cur
                self.flags.set("route.min_tier", floor)
                actions.append(f"set route.min_tier={floor} (bypass degraded '{tier}' tier)")
        if tier_sigs:
            cause = f"'{tier_sigs[0].feature.split(':')[1]}' tier output validity dropped: suspected provider/model/prompt change"
        elif any(s.feature in ("reject_rate", "unverified_rate") for s in driving):
            cause = "silent quality drop: verifier rejects rising without a tier-validity change"
        else:
            cause = "behavioral change without a clear single cause"
        sample = self._suspects(window)[:25]
        self._queue(sample, iid)
        actions.append(f"queued {len(sample)} suspect traces for labeling")
        sev = "high" if (len(driving) >= 2 or any(abs(s.current - s.baseline) >= 0.10 for s in driving if s.baseline or s.current)) else "medium"
        inc = Incident(iid, now, sev, cause, [s.to_dict() for s in signals], [r.run_id for r in sample], actions, mitigations=mitigations)
        self.active = inc
        self._log({"event": "incident_opened", **asdict(inc)})
        return {"event": "incident_opened", "incident": iid, "severity": sev, "cause_hint": cause,
                "actions": actions, "signals": inc.signals}

    @staticmethod
    def _suspects(window, any_run: bool = False):
        if any_run:
            return list(window)
        return [r for r in window if r.rejects or r.escalations or r.attempts > 1 or not r.verified]

    def release(self) -> list[str]:
        """Lift mitigations after a human/canary confirms the degraded path is healthy again."""
        inc, undone = self.active, []
        if not inc:
            return undone
        for flag, prev in inc.mitigations.items():
            self.flags.set(flag, prev) if prev != "small" else self.flags.unset(flag)
            undone.append(flag)
        inc.status = "closed"
        self._log({"event": "incident_closed", "incident": inc.id, "released": undone})
        self.active = None
        return undone

    # -- learning loop ------------------------------------------------------------------------
    def _queue(self, runs, iid) -> None:
        with self.queue_path.open("a") as f:
            for r in runs:
                f.write(json.dumps({"incident": iid, "run_id": r.run_id, "task_id": r.task_id, "task_type": r.task_type,
                                    "question": r.question, "answer": r.answer, "events": r.events}) + "\n")

    def pending_labels(self) -> list[dict]:
        if not self.queue_path.exists():
            return []
        return [json.loads(x) for x in self.queue_path.read_text().splitlines() if x.strip()]

    def ingest_labeled(self, labeler, dataset_path) -> int:
        """`labeler(case) -> Task dict | None` (a human or a trusted checker supplies the gold answer)."""
        path = Path(dataset_path)
        known = {json.loads(x)["id"] for x in path.read_text().splitlines() if x.strip()} if path.exists() else set()
        added = 0
        with path.open("a") as f:
            for case in self.pending_labels():
                t = labeler(case)
                if t and t["id"] not in known:
                    f.write(json.dumps(t) + "\n")
                    known.add(t["id"])
                    added += 1
        self.queue_path.write_text("")
        return added

    def _log(self, row: dict) -> None:
        with self.log_path.open("a") as f:
            f.write(json.dumps(row) + "\n")

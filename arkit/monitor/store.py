from __future__ import annotations

import json
import sqlite3

from ..core import RunResult


class TraceStore:
    """Persists run trajectories. In a real deployment `success` is unknown (no labels in production);
    it is populated here only because the simulator knows the truth, and drift detection never reads it."""

    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS traces(run_id TEXT PRIMARY KEY, ts REAL, source TEXT, payload TEXT)")
        self.db.commit()

    def add(self, r: RunResult) -> None:
        self.db.execute("INSERT OR REPLACE INTO traces VALUES(?,?,?,?)", (r.run_id, r.ts, r.source, json.dumps(r.to_dict())))
        self.db.commit()

    def window(self, t0: float, t1: float, source: str = "prod") -> list[RunResult]:
        rows = self.db.execute(
            "SELECT payload FROM traces WHERE ts>=? AND ts<? AND source=? ORDER BY ts", (t0, t1, source)).fetchall()
        return [RunResult.from_dict(json.loads(r[0])) for r in rows]

    def count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM traces").fetchone()[0]

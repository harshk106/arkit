"""Durable async execution via a SQLite step journal.

Every side-effecting step (model call, tool call) is recorded under (run_id, step index).
After a crash, re-running the same run_id replays journaled steps for free and continues
from the first missing step. Step order must be deterministic; a mismatch raises
NonDeterminismError rather than silently diverging.

Tools with external side effects must be idempotent (use the run_id + step index as the
idempotency key). The journal gives at-least-once execution of the in-flight step.
"""
from __future__ import annotations

import json
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(run_id TEXT PRIMARY KEY, status TEXT, payload TEXT, result TEXT, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS steps(run_id TEXT, idx INTEGER, name TEXT, output TEXT, PRIMARY KEY(run_id, idx));
"""


class SimulatedCrash(Exception):
    pass


class NonDeterminismError(Exception):
    pass


class Journal:
    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)
        self.db.commit()

    def start(self, run_id: str, payload: dict) -> None:
        now = time.time()
        self.db.execute(
            "INSERT OR IGNORE INTO runs(run_id,status,payload,created,updated) VALUES(?,?,?,?,?)",
            (run_id, "running", json.dumps(payload), now, now),
        )
        self.db.commit()

    def result(self, run_id: str):
        row = self.db.execute("SELECT status,result FROM runs WHERE run_id=?", (run_id,)).fetchone()
        return json.loads(row[1]) if row and row[0] == "done" and row[1] else None

    def finish(self, run_id: str, status: str, result: dict | None = None) -> None:
        self.db.execute(
            "UPDATE runs SET status=?, result=?, updated=? WHERE run_id=?",
            (status, json.dumps(result) if result is not None else None, time.time(), run_id),
        )
        self.db.commit()

    def get_step(self, run_id: str, idx: int):
        return self.db.execute("SELECT name,output FROM steps WHERE run_id=? AND idx=?", (run_id, idx)).fetchone()

    def put_step(self, run_id: str, idx: int, name: str, output: dict) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO steps(run_id,idx,name,output) VALUES(?,?,?,?)",
            (run_id, idx, name, json.dumps(output)),
        )
        self.db.commit()

    def incomplete(self) -> list[tuple[str, dict]]:
        rows = self.db.execute("SELECT run_id,payload FROM runs WHERE status='running'").fetchall()
        return [(r[0], json.loads(r[1])) for r in rows]

    def close(self) -> None:
        self.db.close()


class Durable:
    def __init__(self, journal: Journal, run_id: str, crash_after: int | None = None):
        self.journal, self.run_id, self.crash_after = journal, run_id, crash_after
        self.idx = 0
        self.executed = 0
        self.replayed = 0

    async def step(self, name: str, fn):
        """Run `fn` (async, returns JSON-able) once per (run_id, idx). Returns (output, replayed)."""
        i, self.idx = self.idx, self.idx + 1
        row = self.journal.get_step(self.run_id, i)
        if row is not None:
            if row[0] != name:
                raise NonDeterminismError(f"{self.run_id} step {i}: journal has '{row[0]}', code ran '{name}'")
            self.replayed += 1
            return json.loads(row[1]), True
        out = await fn()
        self.journal.put_step(self.run_id, i, name, out)
        self.executed += 1
        if self.crash_after is not None and self.executed >= self.crash_after:
            raise SimulatedCrash(f"crash after {self.executed} executed steps")
        return out, False

"""Durable run state (plan 8.1): runs, tasks, attempts and an append-only event log in SQLite (WAL).
Schema is plain SQL so it can move to Postgres later. Everything the UI shows can be rebuilt from `events`."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from ..core.contracts import RunPlan, TERMINAL_RUN, TERMINAL_TASK
from ..core.store import new_id

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, project_id TEXT, mode TEXT, template TEXT, status TEXT, autonomy TEXT, intent TEXT, plan TEXT,
  base_revision INT, result_revision INT, verdict TEXT, blackboard TEXT, error TEXT, job_id TEXT, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS tasks(run_id TEXT, task_id TEXT, idx INT, agent TEXT, label TEXT, status TEXT, attempts INT, cached INT, resource_class TEXT, mutates INT,
  scope TEXT, objective TEXT, depends_on TEXT, gates TEXT, approval TEXT, max_attempts INT, timeout_s INT, result TEXT, proposal TEXT, progress REAL, message TEXT,
  started REAL, ended REAL, PRIMARY KEY(run_id, task_id));
CREATE TABLE IF NOT EXISTS attempts(run_id TEXT, task_id TEXT, n INT, status TEXT, started REAL, ended REAL, error TEXT, gates TEXT, PRIMARY KEY(run_id, task_id, n));
CREATE TABLE IF NOT EXISTS events(run_id TEXT, seq INT, ts REAL, project_id TEXT, type TEXT, task_id TEXT, agent TEXT, data TEXT, PRIMARY KEY(run_id, seq));
CREATE INDEX IF NOT EXISTS ix_runs_project ON runs(project_id, created);
"""
JSON_COLS = {"intent", "plan", "blackboard", "scope", "objective", "depends_on", "gates", "result", "proposal", "data"}


class RunStore:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()
        self._c = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
        self._c.row_factory = sqlite3.Row
        self._c.execute("PRAGMA journal_mode=WAL")
        self._c.execute("PRAGMA synchronous=NORMAL")
        self._c.executescript(SCHEMA)
        self._c.commit()
        self._cond = threading.Condition()

    # ------------------------------------------------------------ helpers
    def _row(self, r: sqlite3.Row | None) -> dict | None:
        if r is None:
            return None
        d = dict(r)
        for k in JSON_COLS & d.keys():
            d[k] = json.loads(d[k]) if d[k] else ({} if k in ("intent", "blackboard", "scope", "objective", "result", "proposal", "data") else [])
        return d

    def _q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._c.execute(sql, args).fetchall()

    def _x(self, sql: str, args: tuple = ()) -> None:
        with self._lock:
            self._c.execute(sql, args)
            self._c.commit()

    @staticmethod
    def _enc(kw: dict) -> dict:
        return {k: (json.dumps(v) if k in JSON_COLS and not isinstance(v, str) else v) for k, v in kw.items()}

    # ------------------------------------------------------------ runs
    def create_run(self, project_id: str, plan: RunPlan, intent: dict, job_id: str | None = None) -> str:
        now = time.time()
        with self._lock:
            self._c.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (plan.run_id, project_id, plan.mode, plan.template, "planning", plan.autonomy, json.dumps(intent), plan.model_dump_json(),
                                                                                         plan.base_revision, None, None, "{}", "", job_id, now, now))
            for i, t in enumerate(plan.tasks):
                self._c.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (plan.run_id, t.task_id, i, t.agent, t.label, "queued", 0, 0, t.resource_class, int(t.mutates_plan),
                    t.scope.model_dump_json(), json.dumps(t.objective), json.dumps(t.depends_on), json.dumps(t.gate), t.approval, t.max_attempts, t.timeout_s, "{}", "{}", 0.0, "", None, None))
            self._c.commit()
        return plan.run_id

    def get_run(self, rid: str) -> dict | None:
        rows = self._q("SELECT * FROM runs WHERE id=?", (rid,))
        return self._row(rows[0]) if rows else None

    def set_run(self, rid: str, **kw: Any) -> None:
        kw["updated"] = time.time()
        kw = self._enc(kw)
        self._x(f"UPDATE runs SET {', '.join(k + '=?' for k in kw)} WHERE id=?", (*kw.values(), rid))

    def runs_for_project(self, pid: str, limit: int = 20) -> list[dict]:
        return [self._row(r) for r in self._q("SELECT * FROM runs WHERE project_id=? ORDER BY created DESC LIMIT ?", (pid, limit))]  # type: ignore[misc]

    def active_run(self, pid: str) -> dict | None:
        rows = self._q("SELECT * FROM runs WHERE project_id=? AND status NOT IN ('completed','failed','cancelled') ORDER BY created DESC LIMIT 1", (pid,))
        return self._row(rows[0]) if rows else None

    def unfinished_runs(self) -> list[dict]:
        return [self._row(r) for r in self._q("SELECT * FROM runs WHERE status IN ('planning','running','qa','paused','awaiting_user')")]  # type: ignore[misc]

    def delete_project_runs(self, pid: str) -> int:
        with self._lock:
            ids = [r["id"] for r in self._c.execute("SELECT id FROM runs WHERE project_id=?", (pid,)).fetchall()]
            for t in ("events", "attempts", "tasks"):
                self._c.execute(f"DELETE FROM {t} WHERE run_id IN ({','.join('?' * len(ids))})", ids) if ids else None
            self._c.execute("DELETE FROM runs WHERE project_id=?", (pid,))
            self._c.commit()
        return len(ids)

    # ------------------------------------------------------------ tasks
    def tasks(self, rid: str) -> list[dict]:
        return [self._row(r) for r in self._q("SELECT * FROM tasks WHERE run_id=? ORDER BY idx", (rid,))]  # type: ignore[misc]

    def get_task(self, rid: str, tid: str) -> dict | None:
        rows = self._q("SELECT * FROM tasks WHERE run_id=? AND task_id=?", (rid, tid))
        return self._row(rows[0]) if rows else None

    def set_task(self, rid: str, tid: str, **kw: Any) -> None:
        kw = self._enc(kw)
        self._x(f"UPDATE tasks SET {', '.join(k + '=?' for k in kw)} WHERE run_id=? AND task_id=?", (*kw.values(), rid, tid))

    def add_attempt(self, rid: str, tid: str, n: int, status: str, started: float, ended: float, error: str, gates: list) -> None:
        self._x("INSERT OR REPLACE INTO attempts VALUES(?,?,?,?,?,?,?,?)", (rid, tid, n, status, started, ended, error, json.dumps(gates)))

    def supersede_attempts(self, rid: str, tid: str) -> None:
        self._x("UPDATE attempts SET status='superseded' WHERE run_id=? AND task_id=? AND status='failed'", (rid, tid))

    def attempts(self, rid: str, tid: str) -> list[dict]:
        return [dict(r) for r in self._q("SELECT * FROM attempts WHERE run_id=? AND task_id=? ORDER BY n", (rid, tid))]

    # ------------------------------------------------------------ events (append-only)
    def emit(self, rid: str, project_id: str, type_: str, data: dict | None = None, task_id: str | None = None, agent: str | None = None) -> int:
        with self._lock:
            seq = (self._c.execute("SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE run_id=?", (rid,)).fetchone()[0])
            self._c.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?)", (rid, seq, time.time(), project_id, type_, task_id, agent, json.dumps(data or {}, ensure_ascii=False)))
            self._c.commit()
        with self._cond:
            self._cond.notify_all()
        return seq

    def events(self, rid: str, after: int = 0, limit: int = 500) -> list[dict]:
        return [self._row(r) for r in self._q("SELECT * FROM events WHERE run_id=? AND seq>? ORDER BY seq LIMIT ?", (rid, after, limit))]  # type: ignore[misc]

    def wait_events(self, rid: str, after: int, timeout: float = 15.0) -> None:
        with self._cond:
            if not self._q("SELECT 1 FROM events WHERE run_id=? AND seq>? LIMIT 1", (rid, after)):
                self._cond.wait(timeout)

    def snapshot(self, rid: str) -> dict | None:
        run = self.get_run(rid)
        if not run:
            return None
        ev = self._q("SELECT COALESCE(MAX(seq),0) FROM events WHERE run_id=?", (rid,))[0][0]
        return {"run": run, "tasks": self.tasks(rid), "last_seq": ev}

"""Run engine = scheduler + task runtime + recovery (plan sections 8.2-8.6).

Rules enforced here, not left to agents:
  * single writer: at most one plan-mutating task runs at a time, and a mutating task never overlaps anything else in its run;
  * resource classes: io / cpu_heavy / gpu / llm / light have separate concurrency caps (shared across runs and projects);
  * nothing is committed until the task's gates pass: ops are applied to a COPY, gates judge the copy, then ONE history entry is written;
  * every failed attempt feeds its gate failures back to the next attempt; after the retries a manifest-declared fallback gets one go;
  * a crash loses nothing that was committed: unfinished runs are re-queued on startup and finished tasks are not re-run.
"""
from __future__ import annotations

import threading
import time
import traceback
from typing import Any, Callable

from ..agents.base import AgentContext, AgentOutput, Cancelled, TaskTimeout
from ..agents.gates import GATES, GateContext
from ..agents.registry import AgentRegistry
from ..core.contracts import AppliedOp, GateResult, RunPlan, TERMINAL_RUN, TERMINAL_TASK, TaskResult
from ..core.ops import OpContext, OpError
from ..core.schemas import EditPlan, EditPlanV3
from ..core.store import JobDB, Project, Workspace
from ..core.txn import execute_batch, plan_diff
from ..tools.registry import ToolBelt
from .store import RunStore

CAPS = {"io": 2, "cpu_heavy": 1, "gpu": 1, "llm": 1, "light": 8}


def _current_plan(project: Project):
    """Best-available plan view: legacy 1.7 when available, otherwise the v3 plan (v3-only projects)."""
    try:
        return project.plan()
    except ValueError:
        return project.plan_v3()


class EngineBusy(RuntimeError):
    """A project can have only one active run (single-writer rule at project level)."""


class Engine:
    def __init__(self, ws: Workspace, store: RunStore, registry: AgentRegistry, settings: Any, jobs: JobDB | None = None, *,
                 parallel_read_only: bool = False, provider_factory: Callable[[], Any] | None = None, caps: dict | None = None):
        self.ws, self.store, self.registry, self.settings, self.jobs = ws, store, registry, settings, jobs
        self.parallel_read_only = parallel_read_only
        self.provider_factory = provider_factory
        self.sems = {k: threading.BoundedSemaphore(v) for k, v in {**CAPS, **(caps or {})}.items()}
        self._cond = threading.Condition()
        self._drivers: dict[str, threading.Thread] = {}
        self._flags: dict[str, dict] = {}   # rid -> {"cancel": Event, "paused": bool, "task_cancel": {tid: Event}}
        self._running: dict[str, set] = {}
        self._stop = False
        self._finish_listeners: list[Callable[[str], None]] = []
        self._finish_lock = threading.Lock()
        self._finish_pending: dict[str, int] = {}  # project_id -> runs still notifying listeners

    def add_finish_listener(self, fn: Callable[[str], None]) -> None:
        """Called synchronously after the run is marked completed, before the scheduler reports idle."""
        self._finish_listeners.append(fn)

    def finish_pending(self, project_id: str) -> bool:
        with self._finish_lock:
            return self._finish_pending.get(project_id, 0) > 0

    def _notify_finished(self, rid: str) -> None:
        for fn in list(self._finish_listeners):
            try:
                fn(rid)
            except Exception:  # noqa: BLE001 - a listener must never take the engine down
                traceback.print_exc()

    # ================================================================== public API
    def start(self, project_id: str, plan: RunPlan, intent: dict | None = None) -> str:
        if self.store.active_run(project_id):
            raise EngineBusy("this project already has a run in progress. Pause, cancel or let it finish first.")
        job_id = self.jobs.create(project_id, "run", {"template": plan.template, "autonomy": plan.autonomy}) if self.jobs else None
        rid = self.store.create_run(project_id, plan, intent or {}, job_id)
        self._emit(rid, "run.planned", {"template": plan.template, "autonomy": plan.autonomy, "notes": plan.notes_for_ui, "tasks": [
            {"task_id": t.task_id, "agent": t.agent, "label": t.label, "scope": t.scope.label(), "mutates": t.mutates_plan, "resource": t.resource_class, "depends_on": t.depends_on, "gates": t.gate} for t in plan.tasks]})
        self.store.set_run(rid, status="running")
        self._spawn(rid)
        return rid

    def recover(self) -> list[str]:
        """Called once at startup: re-queue interrupted work and restart the drivers of unfinished runs."""
        out = []
        for run in self.store.unfinished_runs():
            rid = run["id"]
            requeued = []
            for t in self.store.tasks(rid):
                if t["status"] in ("running", "gate_check", "retrying", "ready"):
                    self.store.set_task(rid, t["task_id"], status="queued", message="")
                    requeued.append(t["task_id"])
            if run["status"] == "paused":
                self._flag(rid)["paused"] = True
            self._emit(rid, "run.recovered", {"requeued": requeued})
            if run["status"] in ("planning", "qa", "running"):
                self.store.set_run(rid, status="running")
            self._spawn(rid)
            out.append(rid)
        return out

    def wait(self, rid: str, timeout: float = 120, until: tuple = ("completed", "failed", "cancelled", "awaiting_user", "paused")) -> dict:
        t0 = time.time()
        while time.time() - t0 < timeout:
            r = self.store.get_run(rid)
            if r and r["status"] in until:
                return r
            time.sleep(0.05)
        raise TimeoutError(f"run {rid} still {self.store.get_run(rid)['status']} after {timeout}s")

    def shutdown(self) -> None:
        self._stop = True
        with self._cond:
            self._cond.notify_all()

    # ---- controls
    def pause(self, rid: str) -> None:
        self._flag(rid)["paused"] = True
        self._emit(rid, "run.status", {"status": "paused"})
        self.store.set_run(rid, status="paused")

    def resume(self, rid: str) -> None:
        self._flag(rid)["paused"] = False
        self.store.set_run(rid, status="running")
        self._emit(rid, "run.status", {"status": "running"})
        self._wake()

    def cancel(self, rid: str, reason: str = "cancelled by user") -> None:
        f = self._flag(rid)
        f["cancel"].set()
        for e in f["task_cancel"].values():
            e.set()
        self._wake()

    def skip(self, rid: str, tid: str) -> None:
        t = self.store.get_task(rid, tid)
        if not t or t["status"] in TERMINAL_TASK - {"failed"}:
            raise ValueError("this task cannot be skipped")
        ev = self._flag(rid)["task_cancel"].get(tid)
        if t["status"] == "running" and ev:
            ev.set()
        self.store.set_task(rid, tid, status="skipped", ended=time.time())
        self._emit(rid, "task.skipped", {"reason": "skipped by user"}, tid, t["agent"])
        self._after_user_action(rid)

    def retry(self, rid: str, tid: str) -> None:
        t = self.store.get_task(rid, tid)
        if not t or t["status"] != "failed":
            raise ValueError("only a failed task can be retried")
        self.store.supersede_attempts(rid, tid)
        self.store.set_task(rid, tid, status="queued", message="")
        self._emit(rid, "task.ready", {}, tid, t["agent"])
        self._after_user_action(rid)

    def approve(self, rid: str, tid: str) -> None:
        t = self.store.get_task(rid, tid)
        if not t or t["status"] != "awaiting_approval":
            raise ValueError("nothing to approve")
        run = self.store.get_run(rid)
        project = self.ws.open(run["project_id"])
        pl = t["proposal"]
        try:
            self._finalize(rid, t, project, pl, committed=pl.get("committed", False))
        except OpError as e:
            self._fail_task(rid, t, f"the plan changed while waiting and the proposal no longer applies: {e}", [])
        self._after_user_action(rid)

    def reject(self, rid: str, tid: str) -> None:
        t = self.store.get_task(rid, tid)
        if not t or t["status"] != "awaiting_approval":
            raise ValueError("nothing to reject")
        pl = t["proposal"]
        if pl.get("committed"):  # review_after: undo what was applied
            self._revert_to(self.ws.open(self.store.get_run(rid)["project_id"]), pl["base_revision"], f"rejected {t['agent']}", rid, tid, t["agent"])
        self.store.set_task(rid, tid, status="cancelled", proposal={}, ended=time.time())
        self._emit(rid, "task.cancelled", {"reason": "proposal rejected by user"}, tid, t["agent"])
        self.cancel(rid, "proposal rejected")

    def revert_task(self, rid: str, tid: str) -> int:
        t = self.store.get_task(rid, tid)
        res = (t or {}).get("result") or {}
        if not t or t["status"] != "done" or not res.get("ops_applied") or res.get("reverted"):
            raise ValueError("this task made no edits that can be reverted")
        run = self.store.get_run(rid)
        project = self.ws.open(run["project_id"])
        later = [e for e in project.history()["entries"] if e["rev"] > (res.get("revision_after") or 0)]
        undone = {e.get("task_id") for e in later if e.get("reverted")}  # tasks whose edits were already reverted
        if any(not (e.get("reverted") or e.get("task_id") in undone) for e in later):  # earlier work can be reverted once the later work was reverted
            raise ValueError("later edits exist: revert those first (only the latest change can be reverted)")
        rev = self._revert_to(project, res["revision_before"], f"reverted {t['agent']}", rid, tid, t["agent"])
        res["reverted"] = True
        self.store.set_task(rid, tid, result=res)
        return rev

    # ================================================================== internals
    def _flag(self, rid: str) -> dict:
        return self._flags.setdefault(rid, {"cancel": threading.Event(), "paused": False, "task_cancel": {}})

    def _wake(self) -> None:
        with self._cond:
            self._cond.notify_all()

    def _spawn(self, rid: str) -> None:
        t = threading.Thread(target=self._drive, args=(rid,), daemon=True, name=f"run-{rid}")
        self._drivers[rid] = t
        t.start()

    def _after_user_action(self, rid: str) -> None:
        r = self.store.get_run(rid)
        if r and r["status"] == "awaiting_user":
            self.store.set_run(rid, status="running")
            self._emit(rid, "run.status", {"status": "running"})
        self._wake()

    def _emit(self, rid: str, type_: str, data: dict | None = None, task_id: str | None = None, agent: str | None = None) -> None:
        run = self.store.get_run(rid)
        self.store.emit(rid, run["project_id"] if run else "", type_, data, task_id, agent)
        self._sync_job(rid, type_)

    def _sync_job(self, rid: str, type_: str) -> None:
        """Keep the legacy job row moving so the old progress UI still works during the migration."""
        run = self.store.get_run(rid)
        if not (self.jobs and run and run.get("job_id")):
            return
        if type_ not in ("task.progress", "task.done", "task.started", "run.completed", "run.failed", "run.cancelled", "task.failed"):
            return
        tasks = self.store.tasks(rid)
        done = sum(1 for t in tasks if t["status"] in ("done", "skipped"))
        cur = next((t for t in tasks if t["status"] == "running"), None)
        prog = (done + (cur["progress"] if cur else 0)) / max(1, len(tasks))
        kw: dict = {"progress": round(prog, 3), "stage": cur["agent"] if cur else "", "message": (cur["message"] if cur else "")[:200]}
        if type_ == "run.completed":
            kw.update(status="done", progress=1.0, message="done")
        elif type_ in ("run.failed", "run.cancelled"):
            kw.update(status="failed", message=type_.split(".")[1])
        elif run["status"] == "running":
            kw["status"] = "running"
        self.jobs.update(run["job_id"], **kw)

    # ------------------------------------------------------------------ driver (the scheduler)
    def _drive(self, rid: str) -> None:
        flag = self._flag(rid)
        self._running.setdefault(rid, set())
        while not self._stop:
            try:
                if self._tick(rid, flag):
                    return
            except Exception:  # a scheduler bug must surface, not hang the run
                self.store.set_run(rid, status="failed", error=traceback.format_exc()[-800:])
                self._emit(rid, "run.failed", {"error": "internal scheduler error"})
                return
            with self._cond:
                self._cond.wait(0.25)

    def _tick(self, rid: str, flag: dict) -> bool:
        run = self.store.get_run(rid)
        if run is None or run["status"] in TERMINAL_RUN:
            return True
        tasks = self.store.tasks(rid)
        by = {t["task_id"]: t for t in tasks}
        running = self._running[rid]
        if flag["cancel"].is_set():
            if running:
                return False  # wait for in-flight tasks to notice the cancel
            for t in tasks:
                if t["status"] not in TERMINAL_TASK:
                    self.store.set_task(rid, t["task_id"], status="cancelled", ended=time.time())
                    self._emit(rid, "task.cancelled", {"reason": "run cancelled"}, t["task_id"], t["agent"])
            self.store.set_run(rid, status="cancelled")
            self._emit(rid, "run.cancelled", {"revision": self._rev(run)})
            return True
        awaiting = [t for t in tasks if t["status"] == "awaiting_approval"]
        failed = [t for t in tasks if t["status"] == "failed"]
        if awaiting:
            if run["status"] != "awaiting_user":
                self.store.set_run(rid, status="awaiting_user")
                self._emit(rid, "run.status", {"status": "awaiting_user", "needs": "approval", "task_id": awaiting[0]["task_id"]})
            return False
        if all(t["status"] in TERMINAL_TASK for t in tasks):
            if failed:
                if run["status"] != "awaiting_user":
                    self.store.set_run(rid, status="awaiting_user")
                    self._emit(rid, "run.status", {"status": "awaiting_user", "needs": "decision", "task_id": failed[0]["task_id"], "error": failed[0]["message"]})
                return False
            verdict = (run["blackboard"].get("qa") or {}).get("verdict")
            pid = run["project_id"]
            with self._finish_lock:
                self._finish_pending[pid] = self._finish_pending.get(pid, 0) + 1
            try:
                self.store.set_run(rid, status="completed", verdict=verdict, result_revision=self._rev(run))
                self._emit(rid, "run.completed", {"revision": self._rev(run), "verdict": verdict})
                self._notify_finished(rid)
            finally:
                with self._finish_lock:
                    left = self._finish_pending.get(pid, 1) - 1
                    if left > 0:
                        self._finish_pending[pid] = left
                    else:
                        self._finish_pending.pop(pid, None)
            return True
        if flag["paused"]:
            return False
        if failed:  # a failed task blocks everything behind it until the user decides
            if not running and run["status"] != "awaiting_user":
                self.store.set_run(rid, status="awaiting_user")
                self._emit(rid, "run.status", {"status": "awaiting_user", "needs": "decision", "task_id": failed[0]["task_id"], "error": failed[0]["message"]})
            return False
        ready = [t for t in tasks if t["status"] == "queued" and all(by[d]["status"] in ("done", "skipped") for d in t["depends_on"])]
        for t in ready:
            if t["task_id"] in running:
                continue
            if t["mutates"] and running:
                continue  # a mutating task never overlaps anything else in its run
            if running and any(by[x]["mutates"] for x in running):
                continue
            if running and not self.parallel_read_only:
                continue
            if not t["mutates"] or not running:
                running.add(t["task_id"])
                ev = flag["task_cancel"].setdefault(t["task_id"], threading.Event())
                ev.clear()
                self.store.set_task(rid, t["task_id"], status="ready")
                self._emit(rid, "task.ready", {}, t["task_id"], t["agent"])
                threading.Thread(target=self._exec_wrapper, args=(rid, t["task_id"]), daemon=True, name=f"task-{t['task_id']}").start()
                if bool(t["mutates"]) or not self.parallel_read_only:
                    break
        return False

    def _rev(self, run: dict) -> int:
        try:
            return self.ws.open(run["project_id"]).current_revision()
        except Exception:
            return 0

    def _exec_wrapper(self, rid: str, tid: str) -> None:
        try:
            self._exec_task(rid, tid)
        except Exception:  # last-resort: never leave a task 'running' forever
            t = self.store.get_task(rid, tid)
            if t and t["status"] not in TERMINAL_TASK:
                self._fail_task(rid, t, "internal error: " + traceback.format_exc()[-300:], [])
        finally:
            self._running[rid].discard(tid)
            self._wake()

    # ------------------------------------------------------------------ task runtime
    def _exec_task(self, rid: str, tid: str) -> None:
        run, task = self.store.get_run(rid), self.store.get_task(rid, tid)
        project = self.ws.open(run["project_id"])
        agent = self.registry.get(task["agent"])
        m = agent.manifest
        flag = self._flag(rid)
        cancel = flag["task_cancel"].setdefault(tid, threading.Event())
        sem = self.sems[task["resource_class"]]
        while not sem.acquire(timeout=0.25):
            if cancel.is_set() or flag["cancel"].is_set():
                return self._cancel_task(rid, task)
        try:
            self._attempts_loop(rid, run, task, project, agent, cancel)
        finally:
            sem.release()

    def _cancel_task(self, rid: str, task: dict) -> None:
        cur = self.store.get_task(rid, task["task_id"])
        if cur and cur["status"] not in TERMINAL_TASK:
            self.store.set_task(rid, task["task_id"], status="cancelled", ended=time.time())
            self._emit(rid, "task.cancelled", {"reason": "cancelled"}, task["task_id"], task["agent"])

    def _attempts_loop(self, rid, run, task, project: Project, agent, cancel: threading.Event) -> None:
        m, tid = agent.manifest, task["task_id"]
        feedback: list[dict] = []
        use_fb = False
        fails = sum(1 for a in self.store.attempts(rid, tid) if a["status"] == "failed")
        limit = task["max_attempts"]
        n = task["attempts"]
        while True:
            if cancel.is_set() or self._flag(rid)["cancel"].is_set():
                return self._cancel_task(rid, task)
            n += 1
            started = time.time()
            self.store.set_task(rid, tid, status="running", attempts=n, started=started, progress=0.0, message="")
            self._emit(rid, "task.started", {"attempt": n, "fallback": use_fb}, tid, m.id)
            timed_out = threading.Event()
            timer = threading.Timer(task["timeout_s"], lambda: (timed_out.set(), cancel.set()))
            timer.daemon = True
            timer.start()
            err, out, cand, gates = "", None, None, []
            base = _current_plan(project) or EditPlan(project_id=project.id)
            try:
                ctx = self._context(rid, run, task, project, agent, base, feedback, use_fb, n, cancel, started + task["timeout_s"])
                out = agent.run(ctx)
                ctx.check_cancel()
                if m.mutates_plan and out.ops:
                    octx = OpContext(assets={a.asset_id: a for a in project.assets()}, transcripts=project.transcripts(), actor="ai", agent_id=m.id, task_id=tid, run_id=rid)
                    cand = execute_batch(base, out.ops, octx, allowed_ops=set(m.ops))
                self._set_status(rid, tid, "gate_check")
                gates = self._run_gates(rid, task, m, project, base, cand.plan if cand else base, out)
                bad = [g for g in gates if g.status == "failed" and g.severity == "MUST"]
                if bad:
                    err = "gate failed: " + "; ".join(f"{g.gate} ({g.measured or g.detail})" for g in bad)
                    feedback = [{"gate": g.gate, "measured": g.measured, "threshold": g.threshold, "detail": g.detail} for g in bad]
            except Cancelled:
                timer.cancel()
                if timed_out.is_set():
                    err = f"timed out after {task['timeout_s']}s"
                else:
                    return self._cancel_task(rid, task)
            except TaskTimeout as e:
                err = str(e)
            except Exception as e:  # noqa: BLE001 - agent/tool/op failure is data for the retry, not a crash
                if timed_out.is_set():
                    err = f"timed out after {task['timeout_s']}s"
                elif cancel.is_set() and type(e).__name__ == "RenderCancelled":
                    timer.cancel()
                    return self._cancel_task(rid, task)
                else:
                    err = f"{type(e).__name__}: {e}"
                    feedback = [{"gate": "agent_error", "measured": None, "threshold": None, "detail": str(e)[:300]}]
            finally:
                timer.cancel()
            if timed_out.is_set() and not err:
                err = f"timed out after {task['timeout_s']}s"
            if not err:
                self.store.add_attempt(rid, tid, n, "passed", started, time.time(), "", [g.model_dump() for g in gates])
                return self._succeed(rid, task, project, m, out, cand, base, gates, n, use_fb)
            self.store.add_attempt(rid, tid, n, "failed", started, time.time(), err, [g.model_dump() for g in gates])
            fails += 1
            if fails < limit:
                self._emit(rid, "task.retrying", {"reason": err, "strategy": "retry", "attempt": n + 1}, tid, m.id)
                self._set_status(rid, tid, "retrying", err)
                cancel.clear() if timed_out.is_set() else None
                continue
            if m.fallback and not use_fb:
                use_fb = True
                self._emit(rid, "task.retrying", {"reason": err, "strategy": "fallback", "attempt": n + 1, "fallback": m.fallback}, tid, m.id)
                self._set_status(rid, tid, "retrying", err)
                cancel.clear() if timed_out.is_set() else None
                continue
            return self._fail_task(rid, task, err, gates)

    def _set_status(self, rid: str, tid: str, status: str, msg: str = "") -> None:
        self.store.set_task(rid, tid, status=status, message=msg[:300])

    def _context(self, rid, run, task, project, agent, base, feedback, use_fb, n, cancel, deadline) -> AgentContext:
        tid = task["task_id"]
        holder: dict = {}

        def emit(type_: str, data: dict) -> None:
            if type_ == "task.progress":
                self.store.set_task(rid, tid, progress=data.get("fraction", 0.0), message=data.get("message", "")[:200])
            self._emit(rid, type_, data, tid, task["agent"])

        provider = self.provider_factory() if self.provider_factory else None
        if provider is None and agent.manifest.resource_class == "llm":
            from ..brain.providers.base import get_provider
            provider = get_provider(self.settings, role="agent")
        ctx = AgentContext(project=project, run_id=rid, task=task, plan=base, blackboard=run["blackboard"], toolbelt=None, rules=agent.rules, skill=agent.skill, settings=self.settings,
                           provider=provider, attempt=n, feedback=feedback, use_fallback=use_fb, cancel=cancel, deadline=deadline, emit=emit)
        ctx.toolbelt = ToolBelt(agent.manifest.id, agent.manifest.tools, project, lambda: ctx)
        return ctx

    def _run_gates(self, rid, task, m, project, base: EditPlan, after: EditPlan, out: AgentOutput, emit: bool = True) -> list[GateResult]:
        gc = GateContext(project=project, task=task, plan_before=base, plan_after=after, output=out, rules=getattr(self.registry.get(m.id), "rules", {}),
                         blackboard=self.store.get_run(rid)["blackboard"], assets={a.asset_id: a for a in project.assets()}, transcripts=project.transcripts())
        results = []
        for spec in m.gates:
            try:
                g = GATES[spec.name](gc).model_copy(update={"severity": spec.severity})
            except Exception as e:  # noqa: BLE001 - a crashing gate is a failed gate, never a pass
                g = GateResult(gate=spec.name, status="failed", severity=spec.severity, detail=f"gate crashed: {type(e).__name__}: {e}"[:300])
            results.append(g)
            if emit:
                self._emit(rid, "gate.result", g.model_dump(), task["task_id"], m.id)
        return results

    # ------------------------------------------------------------------ success path
    def _succeed(self, rid, task, project, m, out: AgentOutput, cand, base: EditPlan, gates: list[GateResult], attempts: int, used_fb: bool) -> None:
        tid = task["task_id"]
        payload = {"batch": out.ops, "notes": out.decision_notes, "handoffs": out.handoffs, "artifacts": out.artifacts, "warnings": list(out.warnings), "discoveries": out.discoveries,
                   "blackboard": out.blackboard, "cached": out.cached, "fallback": used_fb, "attempts": attempts, "gates": [g.model_dump() for g in gates], "base_revision": project.current_revision(),
                   "label": task["label"] or m.role, "committed": False}
        soft = [f"{g.gate}: {g.measured or g.detail}" for g in gates if g.status == "failed" and g.severity == "SHOULD"]
        payload["warnings"] = payload["warnings"] + soft
        mode = task["approval"] if (m.mutates_plan and out.ops) else "none"
        if mode == "before":
            diff = cand.diff if cand else []
            self.store.set_task(rid, tid, status="awaiting_approval", proposal=payload, message="waiting for your approval")
            self._emit(rid, "op.proposed", {"diff": diff, "ops": [o["tool"] for o in out.ops]}, tid, m.id)
            self._emit(rid, "awaiting_approval", {"kind": "before"}, tid, m.id)
            return
        self._finalize(rid, self.store.get_task(rid, tid), project, payload, committed=False, hold_after=(mode == "after"))

    def _finalize(self, rid: str, task: dict, project: Project, pl: dict, *, committed: bool, hold_after: bool = False) -> None:
        tid, agent_id = task["task_id"], task["agent"]
        m = self.registry.get(agent_id).manifest
        applied, rev_before, rev_after = [], None, None
        if m.mutates_plan and pl["batch"] and not committed:
            with project._lock:  # the single commit point: rebase on the CURRENT plan if the user edited meanwhile
                cur = _current_plan(project) or EditPlan(project_id=project.id)
                rev_before = project.current_revision()
                octx = OpContext(assets={a.asset_id: a for a in project.assets()}, transcripts=project.transcripts(), actor="ai", agent_id=agent_id, task_id=tid, run_id=rid)
                res = execute_batch(cur, pl["batch"], octx, allowed_ops=set(m.ops))
                gates = self._run_gates(rid, task, m, project, cur, res.plan, AgentOutput(**{k: pl[k2] for k, k2 in (("ops", "batch"), ("decision_notes", "notes"))}), emit=False)
                bad = [g for g in gates if g.status == "failed" and g.severity == "MUST"]
                if bad:
                    raise OpError("gates fail on the current plan: " + "; ".join(g.gate for g in bad))
                committed_plan = project.commit_plan(res.plan, f"{pl['label']}", "ai", {"agent": agent_id, "task": tid, "run": rid},
                                                     meta={"agent": agent_id, "task_id": tid, "run_id": rid})
                rev_after = committed_plan.revision
                applied = res.applied
        elif committed:
            rev_before, rev_after = pl.get("revision_before"), pl.get("revision_after")
            applied = [AppliedOp.model_validate(a) for a in pl.get("applied", [])]
        if hold_after and applied:
            pl.update(committed=True, revision_before=rev_before, revision_after=rev_after, base_revision=rev_before, applied=[a.model_dump() for a in applied])
            self.store.set_task(rid, tid, status="awaiting_approval", proposal=pl, message="applied - waiting for your review")
            for a in applied:
                self._emit(rid, "op.applied", {**a.model_dump(), "revision": rev_after}, tid, agent_id)
            self._emit(rid, "awaiting_approval", {"kind": "after"}, tid, agent_id)
            return
        for note in pl["notes"]:
            self._emit(rid, "task.decision", {"note": note}, tid, agent_id)
        for a in applied:
            self._emit(rid, "op.applied", {**a.model_dump(), "revision": rev_after}, tid, agent_id)
        for to, note in pl["handoffs"].items():
            self._emit(rid, "handoff.posted", {"to": to, "note": note}, tid, agent_id)
        for ref in pl["artifacts"]:
            self._emit(rid, "artifact.created", {"ref": ref}, tid, agent_id)
        # blackboard (shared facts) + handoff inbox
        with project._lock:
            bb = self.store.get_run(rid)["blackboard"]
            bb.update(pl["blackboard"])
            inbox = bb.setdefault("handoffs", {})
            for to, note in pl["handoffs"].items():
                inbox.setdefault(to, []).append({"from": agent_id, "note": note})
            self.store.set_run(rid, blackboard=bb)
        result = TaskResult(task_id=tid, status="done", attempts=pl["attempts"], cached=pl["cached"], used_fallback=pl["fallback"], revision_before=rev_before, revision_after=rev_after,
                            ops_applied=applied, gates=[GateResult.model_validate(g) for g in pl["gates"]], decision_notes=pl["notes"], handoffs=pl["handoffs"], artifacts=pl["artifacts"],
                            warnings=pl["warnings"], discoveries=pl["discoveries"])
        self.store.set_task(rid, tid, status="done", cached=int(pl["cached"]), result=result.model_dump(), progress=1.0, ended=time.time(), proposal={}, message="")
        if agent_id == "renderer" and pl["blackboard"].get("render"):
            self._emit(rid, "preview.updated", pl["blackboard"]["render"], tid, agent_id)
        if agent_id == "qa" and pl["blackboard"].get("qa"):
            self._emit(rid, "qa.verdict", {"verdict": pl["blackboard"]["qa"]["verdict"], "repairs": pl["blackboard"]["qa"].get("suggested_repairs", [])}, tid, agent_id)
        self._emit(rid, "task.done", {"attempts": pl["attempts"], "cached": pl["cached"], "fallback": pl["fallback"], "warnings": pl["warnings"], "revision": rev_after}, tid, agent_id)
        self._milestone(rid, tid, project)

    def _milestone(self, rid: str, tid: str, project: Project) -> None:
        """Named checkpoints from the workflow template (story_locked, mix_ready, delivered): one click restores the edit to that point."""
        for m in (self.store.get_run(rid)["plan"].get("milestones") or []):
            if m.get("after") == tid and project.history()["cursor"] >= 0:
                try:
                    project.checkpoint(f"milestone: {m['name'].replace('_', ' ')}")
                except ValueError:
                    pass

    def _fail_task(self, rid: str, task: dict, error: str, gates: list[GateResult]) -> None:
        tid = task["task_id"]
        res = TaskResult(task_id=tid, status="failed", attempts=self.store.get_task(rid, tid)["attempts"], gates=gates, error=error)
        self.store.set_task(rid, tid, status="failed", result=res.model_dump(), message=error[:300], ended=time.time())
        self._emit(rid, "task.failed", {"error": error, "attempts": res.attempts}, tid, task["agent"])

    def _revert_to(self, project: Project, rev: int | None, label: str, rid: str, tid: str, agent: str) -> int:
        with project._lock:
            snap = project.revision_plan(rev) if rev else None
            plan = snap or EditPlan(project_id=project.id)
            committed = project.commit_plan(plan, label, "user", {"revert_of": tid}, meta={"agent": None, "task_id": tid, "run_id": rid, "reverted": True})
        self._emit(rid, "task.reverted", {"revision": committed.revision}, tid, agent)
        return committed.revision

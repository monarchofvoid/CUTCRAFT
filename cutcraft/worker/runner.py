"""Local job worker: one background thread + the SQLite job table. Heavy stages are serialised on purpose
(an i5 with 16 GB RAM should not run ASR and an x264 render at once). Restart-safe: see JobDB / pipeline caches."""
from __future__ import annotations

import queue
import threading
import traceback
from typing import Callable

from ..analysis.pipeline import run_analysis
from ..brain.planner import generate_plan, revise_plan
from ..brain.providers.base import get_provider
from ..core.store import JobDB, Workspace
from ..qc.checks import run_qc
from ..render.ffmpeg_renderer import render


class JobRunner:
    def __init__(self, ws: Workspace, db: JobDB):
        self.ws, self.db = ws, db
        self.q: "queue.Queue[str]" = queue.Queue()
        # Instruct needs the agent Director, which is built after the runner in
        # create_app; app.py assigns instruct_fn once the Director exists (#11).
        self.instruct_fn: Callable | None = None
        self.handlers: dict[str, Callable] = {"analyze": self._analyze, "generate": self._generate, "revise": self._revise, "render": self._render, "instruct": self._instruct}
        self.t = threading.Thread(target=self._loop, daemon=True, name="cutcraft-worker")
        self.t.start()

    def submit(self, project_id: str, kind: str, params: dict | None = None) -> str:
        if kind not in self.handlers:
            raise ValueError(f"unknown job kind {kind}")
        jid = self.db.create(project_id, kind, params or {})
        self.q.put(jid)
        return jid

    def _loop(self) -> None:
        while True:
            jid = self.q.get()
            job = self.db.get(jid)
            if not job or job["status"] != "queued":
                continue
            if job["status"] == "cancelled":
                continue
            self.db.update(jid, status="running", stage="starting", message="")
            try:
                project = self.ws.open(job["project_id"])
                prog = lambda stage, frac, msg: self.db.update(jid, stage=stage, progress=round(float(frac), 3), message=msg)  # noqa: E731
                result = self.handlers[job["kind"]](project, {**job["params"], "_jid": jid}, prog)
                if (self.db.get(jid) or {}).get("status") != "cancelled":
                    self.db.update(jid, status="done", progress=1.0, result=result or {}, message="done")
            except Exception as e:  # noqa: BLE001 - surfaced to the UI, never swallowed
                if (self.db.get(jid) or {}).get("status") != "cancelled":
                    self.db.update(jid, status="failed", message=f"{type(e).__name__}: {e}"[:400], result={"trace": traceback.format_exc()[-1500:]})

    # ---- handlers
    def _instruct(self, project, params, prog):
        if self.instruct_fn is None:
            raise ValueError("agent platform unavailable (pyyaml missing?) — cannot run instructions")
        prog("interpreting", 0.3, "interpreting your instruction")
        result = self.instruct_fn(project.id, params, prog)
        prog("interpreting", 0.9, "instruction interpreted")
        return result

    @staticmethod
    def _analyze(project, params, prog):
        return run_analysis(project, prog, force=bool(params.get("force")))

    @staticmethod
    def _generate(project, params, prog):
        plan = generate_plan(project, params.get("brief", ""), get_provider(role="director"), target_duration_s=params.get("target_duration_s"), aspect=params.get("aspect"), progress=prog)
        return {"revision": plan.revision, "clips": len(plan.clips), "warnings": plan.warnings}

    @staticmethod
    def _revise(project, params, prog):
        prog("revise", 0.2, "asking the editor brain")
        return revise_plan(project, params.get("feedback", ""), get_provider(role="director"))

    @staticmethod
    def _render(project, params, prog):
        plan = project.plan_v3()
        if plan is None:
            raise ValueError("nothing to render yet")
        platform = params.get("platform") or None
        kind = "final" if platform or params.get("kind") == "final" else "preview"
        start = int(params.get("start_ms") or 0)
        end = int(params["end_ms"]) if params.get("end_ms") is not None else None
        man = render(project, plan, kind, lambda f: prog("render", f * 0.9, f"encoding {kind}"), start_ms=start, end_ms=end, platform=platform)
        if not man["full"]:
            return {"render": man, "qc": None}  # a range has no plan-length contract to check
        prog("qc", 0.93, "running quality checks")
        qc = run_qc(project, plan, man)
        return {"render": man, "qc": qc.model_dump()}

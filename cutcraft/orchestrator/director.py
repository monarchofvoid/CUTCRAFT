"""Director: the thin layer between the user's words and the engine (plan 5 + 11).
instruct()  : text (+tags) -> intent -> ledger -> run (create or revise) -> engine.
on_finished(): the bounded repair loop - QA failed -> a repair run for exactly what failed, at most MAX_CYCLES times, never in circles."""
from __future__ import annotations

import threading
import time
from typing import Any

from ..brain.reviewer import no_gain
from ..core.contracts import RunPlan
from ..core.schemas import ScopeRef
from ..core.store import Project, Workspace
from ..intent import ledger as L
from ..intent.clarify import apply_answers
from ..intent.interpreter import IntentContext, interpret_create
from ..intent.models import Directive, IntentSpec
from ..intent.revision import interpret_revision
from ..qa.repair import MAX_CYCLES
from ..qa.suite import ledger_from_plan
from ..runs.engine import Engine
from .constraints import PlanValidationError
from .master import build_revise_run, build_run


class Director:
    def __init__(self, ws: Workspace, engine: Engine, registry, settings, provider_factory=None, auto_repair: bool = True):
        self.ws, self.engine, self.registry, self.settings = ws, engine, registry, settings
        self.provider_factory = provider_factory
        self.auto_repair = auto_repair
        self._threads: list[threading.Thread] = []
        self._thread_lock = threading.Lock()  # wait_idle may run on another thread while a repair thread is being spawned
        engine.add_finish_listener(self.on_finished)

    # ------------------------------------------------------------------------------------------------ context
    def _ctx(self, project: Project) -> IntentContext:
        assets = project.assets()
        trs = project.transcripts()
        real = (not trs) or all(not t.is_placeholder for t in trs.values())
        plan = project.plan()
        return IntentContext(has_music_asset=any(a.role == "music" for a in assets), has_real_transcript=real, clip_count=len(plan.clips) if plan else 0)

    def _provider(self):
        try:
            return self.provider_factory() if self.provider_factory else None
        except Exception:  # noqa: BLE001
            return None

    # ------------------------------------------------------------------------------------------------ instruct
    def instruct(self, project_id: str, text: str, *, tags: list[dict] | None = None, autonomy: str = "auto", intent_id: str | None = None,
                 answers: dict[str, str] | None = None, render_kind: str = "preview", auto_repair: bool | None = None) -> dict:
        project = self.ws.open(project_id)
        plan = project.plan()
        revising = bool(plan and plan.clips)
        if intent_id:  # answering the clarifying questions of an earlier call
            spec = L.load_intent(project, intent_id)
            if spec is None:
                raise PlanValidationError(["that question is no longer pending: send the instruction again"])
            spec = self._answer(project, spec, answers or {}, plan)
        else:
            if not (text or "").strip():
                raise PlanValidationError(["tell me what you want"])
            spec = (interpret_revision(text, plan, self._ctx(project), tags, project.transcripts(), self._provider()) if revising
                    else interpret_create(text, self._ctx(project), self._provider()))
        L.save_intent(project, spec)
        if spec.blocking_questions:
            return {"status": "needs_answers", "intent": spec.model_dump(), "questions": [q.model_dump() for q in spec.blocking_questions]}
        if spec.mode == "revise" and not spec.directives:
            return {"status": "unsupported" if spec.unsupported else "nothing_to_do", "intent": spec.model_dump(), "unsupported": [u.model_dump() for u in spec.unsupported]}

        # ledger: a create replaces it; a revision merges its delta over it (same id = replaced, so requirements never contradict)
        if spec.mode == "create":
            L.save_ledger(project, spec.requirements)
        else:
            base = L.load_ledger(project) or ledger_from_plan(plan)
            L.save_ledger(project, L.merge_ledger(base, spec.requirements))

        meta: dict[str, Any] = {"intent_id": spec.intent_id, "raw_text": spec.raw_text, "mode": spec.mode, "cycle": 0, "auto_repair": self.auto_repair if auto_repair is None else auto_repair,
                                "unsupported": [u.model_dump() for u in spec.unsupported], "assumptions": spec.assumptions}
        if spec.mode == "create":
            run = build_run(project, self.registry, self.settings, brief=spec.raw_text, target_duration_s=spec.target_duration_s, aspect=spec.aspect, autonomy=autonomy, render_kind=render_kind, intent=spec, provider=self._provider())
            meta.update({"baseline_revision": None, "scope_clip_ids": [], "whole": True, "change_types": []})
        else:
            run, extra = build_revise_run(project, self.registry, self.settings, spec.directives, intent_id=spec.intent_id, autonomy=autonomy, render_kind=render_kind, provider=self._provider())
            meta.update(extra)
            meta["directives"] = [d.model_dump() for d in spec.directives]
        rid = self.engine.start(project_id, run, meta)
        return {"status": "started", "run_id": rid, "intent": spec.model_dump(), "plan": run.notes_for_ui.split(" | ") if run.notes_for_ui else [t.label for t in run.tasks],
                "unsupported": [u.model_dump() for u in spec.unsupported], "assumptions": spec.assumptions}

    def _answer(self, project: Project, spec: IntentSpec, answers: dict, plan) -> IntentSpec:
        if spec.mode == "create":
            from ..intent.ledger import build_requirements

            new = apply_answers(spec, answers)
            return new.model_copy(update={"requirements": build_requirements(new, self._ctx(project))})
        picked = answers.get("q_scope", "")
        if picked and plan and ":" in picked:
            cid = picked.split(":", 1)[1].strip()
            if any(c.id == cid for c in plan.clips):
                sc = ScopeRef(kind="clip", clip_ids=[cid])
                return spec.model_copy(update={"scope": sc, "open_questions": [q for q in spec.open_questions if q.id != "q_scope"],
                                               "directives": [d.model_copy(update={"scope": sc}) if not d.change_type.startswith(("captions", "audio", "content.retarget", "transition")) else d for d in spec.directives]})
        return spec.model_copy(update={"open_questions": [q for q in spec.open_questions if q.id not in answers]})

    # ------------------------------------------------------------------------------------------------ repair loop
    def on_finished(self, rid: str) -> None:
        t = threading.Thread(target=self._repair, args=(rid,), name=f"repair-{rid}", daemon=True)
        with self._thread_lock:  # append and start together so wait_idle never joins an unstarted thread
            self._threads.append(t)
            t.start()

    def _repair(self, rid: str) -> None:
        run = self.engine.store.get_run(rid)
        if not run or run["status"] != "completed":
            return
        meta = run.get("intent") or {}
        qa = (run.get("blackboard") or {}).get("qa")
        if not qa or not meta.get("auto_repair", True) or qa.get("verdict") != "failed":
            return
        project = self.ws.open(run["project_id"])
        repairs = qa.get("repairs") or []
        cycle = int(meta.get("cycle", 0))
        score = ((run.get("blackboard") or {}).get("review") or {}).get("score")
        if any(r["agent"] == "master" and r["change_type"] == "revert" for r in repairs) and meta.get("baseline_revision"):
            self._revert(rid, project, meta, repairs)
            return
        if cycle >= 1 and no_gain(meta.get("review_score"), score):
            self.engine._emit(rid, "run.repair_stopped", {"reason": f"the last repair did not raise the review score ({meta.get('review_score')} -> {score}): stopping instead of rendering again",
                                                          "failed": sorted(qa.get("failed", []))})
            return
        asked = set(meta.get("change_types") or [])
        user_asked_content = any(c.startswith("content.") for c in asked) or meta.get("mode") == "create"
        # A repair must never override what the user explicitly asked for: re-planning the story is only allowed if the request itself was about content
        allowed = [r for r in repairs if r["agent"] != "master" and (r["agent"] != "story_editor" or user_asked_content)]
        dropped = [r for r in repairs if r["agent"] not in ("master",) and r not in allowed]
        directives = [Directive(change_type=r["change_type"], params=r["params"], scope=ScopeRef(kind="whole"), text=r["reason"]) for r in allowed]
        if dropped and not directives:
            self.engine._emit(rid, "run.repair_stopped", {"reason": "fixing that would mean re-planning the story and undoing your request: left for you to decide", "failed": sorted(qa.get("failed", []))})
            return
        failed = sorted(qa.get("failed", []))
        if cycle >= MAX_CYCLES:
            self.engine._emit(rid, "run.repair_stopped", {"reason": f"still failing after {MAX_CYCLES} repair attempts", "failed": failed})
            return
        if not directives:
            self.engine._emit(rid, "run.repair_stopped", {"reason": "the remaining failures need a human (no automatic fix exists)", "failed": failed})
            return
        if failed and failed == sorted(meta.get("prev_failed", [])) and meta.get("prev_signature") == self._signature(directives):
            self.engine._emit(rid, "run.repair_stopped", {"reason": "the same repair was already tried and changed nothing", "failed": failed})
            return
        try:
            plan, extra = build_revise_run(project, self.registry, self.settings, directives, intent_id=meta.get("intent_id", ""), autonomy="auto", mode="repair", cycle=cycle + 1,
                                           inherit={k: meta.get(k) for k in ("baseline_revision", "scope_clip_ids", "whole", "change_types")} if meta.get("baseline_revision") else
                                           {"baseline_revision": None, "scope_clip_ids": [], "whole": True, "change_types": []})
            m2 = {**meta, **extra, "cycle": cycle + 1, "parent_run_id": rid, "prev_failed": failed, "prev_signature": self._signature(directives), "directives": [d.model_dump() for d in directives], "review_score": score}
            deadline = time.time() + 30
            while True:
                try:
                    new = self.engine.start(run["project_id"], plan, m2)
                    break
                except Exception:  # EngineBusy: the previous run is still settling
                    if time.time() > deadline:
                        raise
                    time.sleep(0.2)
            self.engine._emit(rid, "run.repair_started", {"run_id": new, "cycle": cycle + 1, "review_score": score, "repairs": [{"agent": r["agent"], "reason": r["reason"]} for r in repairs if r["agent"] != "master"]})
        except Exception as e:  # noqa: BLE001
            self.engine._emit(rid, "run.repair_stopped", {"reason": f"could not plan a repair: {str(e)[:120]}", "failed": failed})

    @staticmethod
    def _signature(directives: list[Directive]) -> str:
        return "|".join(sorted(f"{d.change_type}:{sorted((k, str(v)) for k, v in d.params.items() if k not in ('measured_lufs', 'true_peak'))}" for d in directives))

    def _revert(self, rid: str, project: Project, meta: dict, repairs: list[dict]) -> None:
        base = project.revision_plan(int(meta["baseline_revision"]))
        if base is None:
            self.engine._emit(rid, "run.repair_stopped", {"reason": "the earlier version is no longer available to restore"})
            return
        why = next((r["reason"] for r in repairs if r["agent"] == "master"), "something outside the request changed")
        project.commit_plan(base, "Reverted: the change touched more than you asked", "ai", meta={"run": rid, "reverted_from": project.current_revision(), "reason": why[:200]})
        self.engine._emit(rid, "run.reverted", {"to_revision": meta["baseline_revision"], "reason": why[:200]})

    # ------------------------------------------------------------------------------------------------ tests / shutdown
    def wait_idle(self, project_id: str, timeout: float = 600) -> dict | None:
        """Block until the project has no active run and no repair thread is pending. Returns the last run row."""
        end = time.time() + timeout
        while time.time() < end:
            with self._thread_lock:
                threads = list(self._threads)
            for t in threads:
                t.join(timeout=0.2)
            with self._thread_lock:
                self._threads = [t for t in self._threads if t.is_alive()]
                pending = len(self._threads) > 0
            act = self.engine.store.active_run(project_id)
            if not act and not pending and not self.engine.finish_pending(project_id):
                time.sleep(0.15)
                with self._thread_lock:
                    pending = len(self._threads) > 0
                if not pending and not self.engine.finish_pending(project_id) and not self.engine.store.active_run(project_id):
                    runs = self.engine.store.runs_for_project(project_id, 1)
                    return runs[0] if runs else None
            time.sleep(0.1)
        raise TimeoutError("project still busy")

"""Hard ordering rules the Master cannot break (plan 5.4). The validator rejects a RunPlan that violates them - a model (later) or a
template author (now) can never schedule the mixer before the cut it mixes, or render before the last edit."""
from __future__ import annotations

from ..core.contracts import RunPlan

# agents whose edits change dialogue timing / picture / sound; later agents must come after them
TIMING_EDITORS = {"story_editor", "assembler", "fine_cutter", "framer", "sound_designer", "motion_editor", "colorist"}
ANALYSIS = {"intake", "audio_analyst", "visual_analyst", "transcriber"}


class PlanValidationError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def _ancestors(plan: RunPlan) -> dict[str, set[str]]:
    by = {t.task_id: t for t in plan.tasks}
    memo: dict[str, set[str]] = {}

    def go(tid: str, stack: tuple = ()) -> set[str]:
        if tid in memo:
            return memo[tid]
        if tid in stack:
            raise PlanValidationError([f"dependency cycle through {tid}"])
        out: set[str] = set()
        for d in by[tid].depends_on:
            out |= {d} | go(d, stack + (tid,))
        memo[tid] = out
        return out

    return {t.task_id: go(t.task_id) for t in plan.tasks}


def validate_run_plan(plan: RunPlan, known_agents: set[str], available: dict[str, str] | None = None) -> None:
    problems: list[str] = []
    ids = [t.task_id for t in plan.tasks]
    if len(set(ids)) != len(ids):
        problems.append("duplicate task ids")
    if not plan.tasks:
        problems.append("the run has no tasks")
    for t in plan.tasks:
        if t.agent not in known_agents:
            problems.append(f"{t.task_id}: unknown agent '{t.agent}'")
        for d in t.depends_on:
            if d not in ids:
                problems.append(f"{t.task_id}: depends on unknown task '{d}'")
        if available and available.get(t.agent) == "unavailable":
            problems.append(f"{t.task_id}: agent '{t.agent}' is unavailable on this machine")
    if problems:
        raise PlanValidationError(problems)
    anc = _ancestors(plan)
    by = {t.task_id: t for t in plan.tasks}
    mut = [t for t in plan.tasks if t.mutates_plan]
    # R3 single writer: any two plan-mutating tasks must be ordered, so they can never run concurrently
    for i, a in enumerate(mut):
        for b in mut[i + 1:]:
            if a.task_id not in anc[b.task_id] and b.task_id not in anc[a.task_id]:
                problems.append(f"{a.task_id} and {b.task_id} both edit the plan but are not ordered (single-writer rule)")
    renderers = [t for t in plan.tasks if t.agent == "renderer"]
    qas = [t for t in plan.tasks if t.agent == "qa"]
    for r in renderers:  # R5 a render happens after every edit
        for m in mut:
            if m.task_id not in anc[r.task_id]:
                problems.append(f"{r.task_id} (render) must come after {m.task_id} ({m.agent}), which edits the plan")
    for q in qas:  # R6 QA inspects a render, and is last
        if not any(by[a].agent == "renderer" for a in anc[q.task_id]):
            problems.append(f"{q.task_id} (qa) must come after a render")
        if any(q.task_id in anc[o.task_id] for o in plan.tasks if o.task_id != q.task_id):
            problems.append(f"{q.task_id} (qa) must be the last step")
    editors = {t.task_id for t in plan.tasks if t.agent in TIMING_EDITORS}
    analysts = {t.task_id for t in plan.tasks if t.agent in ANALYSIS}
    for t in plan.tasks:
        if t.agent in TIMING_EDITORS and any(a for a in analysts if a not in anc[t.task_id] and t.agent == "story_editor"):
            problems.append(f"{t.task_id} ({t.agent}) must wait for all analysis tasks")
        if t.agent == "mixer":  # R7 the mix follows every edit that changes timing
            for e in editors:
                if e not in anc[t.task_id]:
                    problems.append(f"{t.task_id} (mixer) must come after {e}")
        if t.agent == "captioner":  # R8 captions follow every edit that changes timing
            for e in editors:
                if e not in anc[t.task_id]:
                    problems.append(f"{t.task_id} (captioner) must come after {e}")
    if problems:
        raise PlanValidationError(problems)

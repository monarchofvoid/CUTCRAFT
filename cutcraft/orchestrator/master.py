"""Master v1 (plan 5): instantiate the template (create), or build a minimal chain from the change-type table (revise / repair), deriving every
task field from the agent manifests (single source of truth) and validating against the hard rules. An optional model may
name extra specialists (see _model_schedule); it can never remove what the directives require, rename an agent, or reorder the chain."""
from __future__ import annotations

from pathlib import Path

import yaml

from ..agents.registry import AgentRegistry
from ..core.contracts import RunPlan, Task
from ..core.schemas import ScopeRef
from ..core.store import Project, new_id
from ..intent.models import Directive, IntentSpec
from ..intent.scope import clips_in_scope
from .constraints import PlanValidationError, validate_run_plan
from .impact import CANONICAL, CHANGES, TIMING_AGENTS, agent_for, agents_for, explain

TEMPLATES = Path(__file__).resolve().parent / "templates"
APPROVAL_AGENTS = {"story_editor"}


def list_templates() -> list[dict]:
    out = []
    for f in sorted(TEMPLATES.glob("*.yaml")):
        d = yaml.safe_load(f.read_text(encoding="utf-8"))
        out.append({"name": d["name"], "description": d.get("description", ""), "tasks": len(d["tasks"])})
    return out


def load_template(name: str) -> dict:
    f = TEMPLATES / f"{name}.yaml"
    if not f.exists() or not name.replace("_", "").isalnum():
        raise PlanValidationError([f"unknown template '{name}'"])
    return yaml.safe_load(f.read_text(encoding="utf-8"))


def _model_schedule(provider, text: str, summary: dict, registry: AgentRegistry) -> tuple[set[str], str] | None:
    """The brain may manage the agents: it names the specialists a request needs. Unknown names are dropped, the canonical
    order is restored by the caller, and the proposal is only ever UNIONED over what the rules already require."""
    fn = getattr(provider, "plan_run", None) if provider is not None else None
    if not callable(fn):
        return None
    candidates = [{"id": a, "role": registry.get(a).manifest.role} for a in sorted(registry.agents)]
    try:
        prop = fn(text or "", summary, candidates, list(CANONICAL))
    except Exception:  # noqa: BLE001 - no model / bad JSON: the deterministic schedule stands
        return None
    keep = {a for a in (getattr(prop, "agents", []) or []) if a in registry.agents}
    return (keep, getattr(prop, "note", "") or "") if keep else None


CORE_CREATE = {"intake", "audio_analyst", "visual_analyst", "transcriber", "story_editor", "fine_cutter", "framer", "captioner", "mixer", "renderer", "qa"}
ADDABLE_CREATE = {"graphics_designer": {"id": "t06f", "label": "Graphics: titles and lower thirds", "depends_on": ["t06e"]},
                  "sound_designer": {"id": "t06g", "label": "Sound: effects and beat sync", "depends_on": ["t06e"]}}


def _treatment(project: Project, brief_text: str, target_duration_s: int | None, aspect: str | None):
    """The treatment this run executes (plan 3.1): the saved one when it was written for this same request, else one built
    from the analysis that already exists. A fresh project has none yet - the story step writes it after analysis."""
    from ..analysis.pipeline import refresh_candidates
    from ..brain.brief import parse_brief
    from ..brain.treatment import build_treatment

    b = parse_brief(brief_text or "")
    if target_duration_s:
        b = b.model_copy(update={"target_duration_s": max(5, min(180, target_duration_s))})
    if aspect in ("9:16", "1:1", "16:9"):
        b = b.model_copy(update={"aspect": aspect})
    saved = project.load_treatment()
    if saved is not None and saved.request == (brief_text or "") and saved.target_s == b.target_duration_s and saved.aspect == b.aspect:
        return saved
    if not project.load_candidates():
        return None
    t = build_treatment(project, brief_text or "", brief=b, candidates=refresh_candidates(project, b))
    project.save_treatment(t)
    return t


def build_run(project: Project, registry: AgentRegistry, settings, *, template: str = "shorts_talking_head", autonomy: str = "auto", brief: str = "",
              target_duration_s: int | None = None, aspect: str | None = None, render_kind: str = "preview", intent: IntentSpec | None = None, provider=None) -> RunPlan:
    tpl = load_template(template)
    caps = {c["id"]: c for c in registry.capability_map(settings)}
    multicam = len(project.footage()) > 1
    chosen = _model_schedule(provider, brief, {"mode": "create", "target_duration_s": target_duration_s, "aspect": aspect,
                                               "directives": [d.change_type for d in (intent.directives if intent else [])]}, registry)
    treatment = _treatment(project, brief, target_duration_s, aspect)
    entries = list(tpl["tasks"])
    all_by_id = {t["id"]: t for t in entries}  # dropped steps still expand to THEIR dependencies below
    if chosen:
        keep, note = chosen
        entries = [t for t in entries if t["agent"] in CORE_CREATE or t["agent"] in keep]
    wanted = (chosen[0] if chosen else set()) | (set(treatment.agents) if treatment else set())
    for extra in sorted(wanted & ADDABLE_CREATE.keys()):
        if extra not in {t["agent"] for t in entries}:
            entries.append({"agent": extra, **ADDABLE_CREATE[extra]})
    if chosen or wanted & ADDABLE_CREATE.keys():
        entries.sort(key=lambda t: CANONICAL.index(t["agent"]) if t["agent"] in CANONICAL else 99)
    skipped = {t["id"] for t in entries if t.get("when") == "multicam" and not multicam}
    kept_ids = {t["id"] for t in entries if t["id"] not in skipped}
    # Dropping an optional step must not break the ordering chain: expand a dropped dependency to ITS dependencies,
    # and bridge the mutating steps a model schedule may have inserted between two template steps.
    by_id = {t["id"]: t for t in entries}
    for t in entries:
        deps, stack = [], list(t.get("depends_on", []))
        while stack:
            d = stack.pop(0)
            if d in kept_ids:
                if d not in deps:
                    deps.append(d)
            elif d in all_by_id:
                stack = list(all_by_id[d].get("depends_on", [])) + stack
        t["depends_on"] = deps
    at = {t["agent"]: t["id"] for t in entries if t["id"] in kept_ids}
    for before, after in (("graphics_designer", "captioner"), ("sound_designer", "captioner")):
        if before in at and after in at and at[before] not in by_id[at[after]]["depends_on"]:
            by_id[at[after]]["depends_on"].append(at[before])
    tasks: list[Task] = []
    notes: list[str] = [f"(model) scheduling: {chosen[1]}"] if chosen and chosen[1] else []
    if treatment is not None:
        notes.append(f"treatment: {len(treatment.structure)} beat(s), {len(treatment.risks)} risk(s)"
                     + (f", specialists {', '.join(treatment.agents)}" if treatment.agents else ""))
    for t in entries:
        if t["id"] in skipped:
            continue
        m = registry.get(t["agent"]).manifest
        obj = dict(t.get("objective", {}))
        if m.id == "story_editor":
            obj.update({"brief": brief, "target_duration_s": target_duration_s, "aspect": aspect})
        if m.id == "transcriber":
            obj["brief"] = brief  # custom ASR vocabulary from the brief keywords + brand kit
        if m.id == "renderer":
            obj["kind"] = render_kind
        if m.id == "fine_cutter":
            obj["directives"] = _default_cut_directives(intent)
        elif intent and intent.directives:
            mine = [{"change_type": d.change_type, "params": d.params, "scope": d.scope.model_dump()} for d in intent.directives if agent_for(d.change_type) == m.id]
            if mine:
                obj["directives"] = mine
        if m.id == "qa":
            obj.update({"cycle": 0, "whole": True, "change_types": [], "baseline_revision": None, "scope_clip_ids": []})
        approval = "none"
        if m.id in APPROVAL_AGENTS and autonomy in ("review_before", "review_after"):
            approval = "before" if autonomy == "review_before" else "after"
        deps = [d for d in t.get("depends_on", []) if d in kept_ids]
        tasks.append(Task(task_id=t["id"], agent=m.id, label=t.get("label", m.role), objective=obj, scope=ScopeRef(kind="whole"), depends_on=deps, resource_class=m.resource_class,
                          mutates_plan=m.mutates_plan, gate=[g.name for g in m.gates], max_attempts=int(t.get("max_attempts", 2)), timeout_s=int(t.get("timeout_s", m.timeouts.get("task_s", 600))), approval=approval))
        if caps[m.id]["status"] != "available":
            notes.append(f"{m.role}: {caps[m.id]['detail']}")
    if render_kind == "final":
        for t in tasks:
            if t.agent == "renderer":
                t.label = "Render final"
    p = project.plan()
    plan = RunPlan(run_id=new_id("run"), intent_id=intent.intent_id if intent else "", mode="create", template=tpl["name"], base_revision=project.current_revision() if p else 0, autonomy=autonomy,  # type: ignore[arg-type]
                   tasks=tasks, milestones=tpl.get("milestones", []), notes_for_ui=" | ".join(notes))
    validate_run_plan(plan, set(registry.agents), {k: v["status"] for k, v in caps.items()})
    return plan


def _default_cut_directives(intent: IntentSpec | None) -> list[dict]:
    d = [{"change_type": "timing.tighten", "params": {"style": "snappy" if intent and intent.style == "punchy" else "normal"}}, {"change_type": "timing.remove_filler", "params": {}}]
    if intent and intent.max_duration_s:
        d.append({"change_type": "timing.fit_duration", "params": {"target_s": float(intent.max_duration_s) * 0.97}})
    for ph in (intent.must_nots if intent else []):
        d.append({"change_type": "content.exclude", "params": {"phrase": ph}})
    return d


def build_revise_run(project: Project, registry: AgentRegistry, settings, directives: list[Directive], *, intent_id: str = "", autonomy: str = "auto",
                     render_kind: str = "preview", mode: str = "revise", cycle: int = 0, inherit: dict | None = None, provider=None) -> tuple[RunPlan, dict]:
    """Smallest correct run for a set of directives: only the agents the change-type table names, plus what a timing change invalidates,
    then render and QA. Returns the RunPlan and the metadata the Director and QA need (baseline version, scope, change types)."""
    plan = project.plan()
    if plan is None or not plan.clips:
        raise PlanValidationError(["there is nothing to revise yet: create a first edit"])
    dirs = [d for d in directives if agent_for(d.change_type) or d.change_type == "revert"]
    if not dirs:
        raise PlanValidationError(["none of the requested changes can be made by an available agent"])
    # a retarget also needs the cutter to land on the length (content.retarget is the planning half, fit_duration the precise half)
    extra: list[Directive] = []
    for d in dirs:
        if d.change_type == "content.retarget" and d.params.get("target_s"):
            extra.append(Directive(change_type="timing.fit_duration", params={"target_s": float(d.params["target_s"])}, scope=d.scope))
    dirs = dirs + extra
    types = [d.change_type for d in dirs]
    all_ids = [c.id for c in plan.clips]
    scope_ids: list[str] = []
    for d in dirs:
        scope_ids += clips_in_scope(plan, d.scope) if d.scope.kind != "whole" else all_ids
    scope_ids = list(dict.fromkeys(scope_ids))
    whole = set(all_ids) <= set(scope_ids) or not scope_ids
    caps = {c["id"]: c for c in registry.capability_map(settings)}
    tasks: list[Task] = []
    prev: str | None = None
    notes = explain(types)
    agents = agents_for(types)
    chosen = _model_schedule(provider, " ".join(d.text for d in dirs if d.text), {"mode": mode, "change_types": types}, registry)
    if chosen:
        agents = [a for a in CANONICAL if a in set(agents) | chosen[0]]
        notes.append(f"(model) scheduling: {chosen[1]}" if chosen[1] else "(model) scheduling")
    if len(project.footage()) > 1 and set(types) & TIMING_AGENTS:
        agents = [a for a in CANONICAL if a in set(agents) | {"assembler"}]  # a new cut needs the angles re-chosen
    for i, agent in enumerate(agents, start=1):
        m = registry.get(agent).manifest
        mine = [{"change_type": d.change_type, "params": d.params, "scope": d.scope.model_dump()} for d in dirs if agent_for(d.change_type) == agent]
        obj: dict = {}
        if agent in ("story_editor", "fine_cutter", "dialogue_engineer", "framer", "motion_editor", "colorist", "graphics_designer", "captioner", "sound_designer", "mixer"):
            obj = {"directives": mine, "scope_clip_ids": scope_ids if not whole else []}
        if agent == "renderer":
            obj = {"kind": render_kind}
        if agent == "qa":
            obj = {"baseline_revision": project.current_revision(), "scope_clip_ids": scope_ids if not whole else [], "whole": whole, "change_types": types, "cycle": cycle}
            if inherit is not None:   # a repair is judged against the version BEFORE the user's request, with the request's scope plus what the repair may touch
                obj.update({"baseline_revision": inherit.get("baseline_revision"), "scope_clip_ids": inherit.get("scope_clip_ids", []), "whole": bool(inherit.get("whole", True)),
                            "change_types": sorted(set(inherit.get("change_types", [])) | set(types))})
        if agent in ("captioner", "mixer", "fine_cutter") and not mine:
            obj["directives"] = [{"change_type": "revalidate", "params": {}, "scope": {"kind": "whole"}}] if agent != "fine_cutter" else []
        approval = "before" if (agent == "story_editor" and autonomy == "review_before") else "after" if (agent == "story_editor" and autonomy == "review_after") else "none"
        label = {"story_editor": "Story: re-plan", "fine_cutter": "Fine cut", "captioner": "Captions", "mixer": "Mix", "framer": "Framing", "motion_editor": "Motion: speed and ramps", "colorist": "Colour: grade and match", "graphics_designer": "Graphics: titles and lower thirds", "dialogue_engineer": "Dialogue: cleanup and levels", "sound_designer": "Sound: effects and beat sync",
                 "renderer": "Render preview" if render_kind == "preview" else "Render final", "qa": "QA: requirements and regression"}.get(agent, m.role)
        tasks.append(Task(task_id=f"t{i:02d}", agent=m.id, label=label, objective=obj, scope=ScopeRef(kind="whole") if whole else ScopeRef(kind="clip", clip_ids=scope_ids), depends_on=[prev] if prev else [],
                          resource_class=m.resource_class, mutates_plan=m.mutates_plan, gate=[g.name for g in m.gates], max_attempts=2,
                          timeout_s=int(m.timeouts.get("task_s", 600)), approval=approval))
        prev = f"t{i:02d}"
    run = RunPlan(run_id=new_id("run"), intent_id=intent_id, mode=mode, template="revise" if mode == "revise" else "repair", base_revision=project.current_revision(),  # type: ignore[arg-type]
                  autonomy=autonomy, tasks=tasks, milestones=[{"after": tasks[-1].task_id, "name": "delivered"}], notes_for_ui=" | ".join(notes))
    validate_run_plan(run, set(registry.agents), {k: v["status"] for k, v in caps.items()})
    meta = {"baseline_revision": project.current_revision(), "scope_clip_ids": scope_ids if not whole else [], "whole": whole, "change_types": types, "cycle": cycle}
    if inherit is not None:
        meta.update({"baseline_revision": inherit.get("baseline_revision"), "scope_clip_ids": inherit.get("scope_clip_ids", []), "whole": bool(inherit.get("whole", True)),
                     "change_types": sorted(set(inherit.get("change_types", [])) | set(types))})
    return run, meta

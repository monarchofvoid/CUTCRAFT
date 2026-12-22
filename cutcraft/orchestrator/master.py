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
from ..brain.treatment import build_treatment_variants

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


def _beat_to_agents(role: str) -> list[str]:
    """Map a treatment beat role to the agents that carry it out, in canonical order."""
    role_map = {
        "hook": ["story_editor", "fine_cutter", "framer"],
        "setup": ["story_editor", "fine_cutter", "framer", "motion_editor"],
        "body": ["story_editor", "fine_cutter", "framer", "motion_editor", "colorist"],
        "payoff": ["story_editor", "fine_cutter", "framer", "motion_editor", "colorist", "graphics_designer", "sound_designer"],
        "close": ["story_editor", "fine_cutter", "mixer"],
    }
    return role_map.get(role, ["story_editor", "fine_cutter"])


def _risk_constraints(risks: list[str]) -> list[str]:
    """Turn treatment risk strings into agent constraints."""
    constraints = []
    for r in risks:
        low = r.lower()
        if "no strong opening" in low or "weak hook" in low:
            constraints.append("do not open on a weak moment; pick the strongest hook")
        if "thin material" in low:
            constraints.append("do not invent footage; use only the measured candidate moments")
        if "placeholder" in low:
            constraints.append("no real transcript; do not make word-level claims")
        if "aspect" in low or "format" in low:
            constraints.append("keep the planned aspect ratio; do not reframe")
    return constraints


def _playbook_slice(agent_id: str) -> list[str]:
    """Relevant playbook rules for an agent, from their skill pack rules.yaml."""
    from ..agents.registry import get_registry
    try:
        agent = get_registry().get(agent_id)
        rules = agent.rules or {}
        # Convert rules to short imperative lines
        out = []
        for k, v in rules.items():
            out.append(f"{k}: {v}")
        return out
    except Exception:
        return []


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
    # R2.5: build treatment variants and select the best-scoring one
    from ..brain.brief import parse_brief
    b = parse_brief(brief or "")
    variants = build_treatment_variants(project, brief or "", brief=b)
    treatment = variants[0] if variants else None
    variant_notes = f"treatment variants: {len(variants)} generated, selected variant {variants[0].basis.get('variant', 1)} (style {variants[0].style}, score {variants[0]._score:.1f})" if variants else ""

    # Build the task chain: template tasks are the default preset; treatment drives goals/constraints/playbook.
    entries: list[dict] = list(tpl["tasks"])
    # Model scheduler may name extra specialists; add any not already present.
    if chosen:
        keep, note = chosen
        for agent_id in keep:
            if agent_id not in {t["agent"] for t in entries}:
                m = registry.get(agent_id)
                if m:
                    entry = {"agent": agent_id, "label": f"{m.manifest.role}: model-added",
                             "goal": "", "constraints": [], "playbook_slice": [],
                             "depends_on": [], "resource_class": m.manifest.resource_class,
                             "mutates_plan": m.manifest.mutates_plan, "gates": [g.name for g in m.manifest.gates]}
                    # Use the template-defined id and deps when available (e.g. sound_designer -> t06g).
                    if agent_id in ADDABLE_CREATE:
                        entry.update(ADDABLE_CREATE[agent_id])
                    entries.append(entry)
    wanted = set(treatment.agents) if treatment else set()
    for extra in sorted(wanted & ADDABLE_CREATE.keys()):
        if extra not in {t["agent"] for t in entries}:
            entries.append({"agent": extra, **ADDABLE_CREATE[extra]})
    entries.sort(key=lambda t: CANONICAL.index(t["agent"]) if t["agent"] in CANONICAL else 99)

    # Treatment-driven: annotate each entry with goal + constraints + playbook slice from the treatment.
    if treatment and treatment.structure:
        risk_constraints = _risk_constraints(treatment.risks)
        # Build a role -> goal map from treatment beats
        role_goal = {beat.role: beat.goal for beat in treatment.structure}
        role_agents = {beat.role: _beat_to_agents(beat.role) for beat in treatment.structure}
        for e in entries:
            agent_id = e["agent"]
            # Find which beat role this agent serves
            beat_role = None
            for role, agents in role_agents.items():
                if agent_id in agents:
                    beat_role = role
                    break
            if beat_role:
                e["goal"] = treatment.direction.get(agent_id, role_goal.get(beat_role, ""))
                e["constraints"] = list(risk_constraints)
                if agent_id in ("fine_cutter", "mixer", "colorist"):
                    e["constraints"].append(f"pacing: {treatment.pacing.get(beat_role, '')}")
                e["playbook_slice"] = _playbook_slice(agent_id)

    # Template entries have ids; treatment-derived entries don't - assign synthetic ids.
    for i, e in enumerate(entries):
        if "id" not in e:
            e["id"] = f"t{i:02d}"
    # Chain ONLY newly-added mutating tasks (empty depends_on) into the sequence.
    # Template tasks already carry correct depends_on from the template; chaining
    # them by CANONICAL order would conflict with the template's dependency graph
    # and create cycles (e.g. dialogue_engineer before framer in CANONICAL but
    # framer depends on dialogue_engineer in the template).
    prev_mut_id = None
    for t in entries:
        m = registry.get(t["agent"])
        if m and m.manifest.mutates_plan:
            if prev_mut_id and not t.get("depends_on") and prev_mut_id not in t.get("depends_on", []):
                t.setdefault("depends_on", []).append(prev_mut_id)
            prev_mut_id = t["id"]

    skipped = {t["id"] for t in entries if t.get("when") == "multicam" and not multicam}
    kept_ids = {t["id"] for t in entries if t["id"] not in skipped}
    # Dropping an optional step must not break the ordering chain.
    by_id = {t["id"]: t for t in entries}
    for t in entries:
        deps, stack = [], list(t.get("depends_on", []))
        while stack:
            d = stack.pop(0)
            if d in kept_ids:
                if d not in deps:
                    deps.append(d)
            elif d in by_id:
                stack = list(by_id[d].get("depends_on", [])) + stack
        t["depends_on"] = deps
    at = {t["agent"]: t["id"] for t in entries if t["id"] in kept_ids}
    for before, after in (("graphics_designer", "captioner"), ("sound_designer", "captioner")):
        if before in at and after in at and at[before] not in by_id[at[after]]["depends_on"]:
            by_id[at[after]]["depends_on"].append(at[before])
    tasks: list[Task] = []
    notes: list[str] = [f"(model) scheduling: {chosen[1]}"] if chosen and chosen[1] else []
    if treatment is not None:
        notes.append(f"treatment: {len(treatment.structure)} beat(s), {len(treatment.risks)} risk(s)"
                     + (f", specialists {', '.join(treatment.agents)}" if treatment.agents else "")
                     + variant_notes)
    for t in entries:
        if t["id"] in skipped:
            continue
        m = registry.get(t["agent"]).manifest
        # Treatment-driven: goal + constraints + playbook slice instead of raw parameter lists.
        obj: dict = {}
        if t.get("goal"):
            obj["goal"] = t["goal"]
        if t.get("constraints"):
            obj["constraints"] = t["constraints"]
        if t.get("playbook_slice"):
            obj["playbook"] = t["playbook_slice"]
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
                          mutates_plan=m.mutates_plan, gate=[g.name for g in m.gates], max_attempts=int(t.get("max_attempts", 2)), timeout_s=int(t.get("timeout_s", m.timeouts.get("task_s", 600))), approval=approval,
                          treatment_version=treatment.basis.get("created", "") if treatment else ""))
        if caps[m.id]["status"] != "available":
            notes.append(f"{m.role}: {caps[m.id]['detail']}")
    if render_kind == "final":
        for t in tasks:
            if t.agent == "renderer":
                t.label = "Render final"
    p = project.plan()
    playbook_versions = {m.manifest.id: str(m.manifest.skill_version) for m in registry.agents.values()}
    plan = RunPlan(run_id=new_id("run"), intent_id=intent.intent_id if intent else "", mode="create", template=tpl["name"], base_revision=project.current_revision() if p else 0, autonomy=autonomy,  # type: ignore[arg-type]
                   tasks=tasks, milestones=tpl.get("milestones", []), notes_for_ui=" | ".join(notes),
                   treatment_version=treatment.basis.get("created", "") if treatment else "",
                   playbook_versions=playbook_versions)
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
    # Treatment-driven: fetch treatment variants for goal/constraints/playbook guidance.
    variants = build_treatment_variants(project, "", brief=None)
    treatment = variants[0] if variants else None
    risk_constraints = _risk_constraints(treatment.risks) if treatment else []
    playbook_versions = {m.manifest.id: str(m.manifest.skill_version) for m in registry.agents.values()}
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
        # Treatment-driven: add goal + constraints + playbook slice to objective.
        if treatment:
            obj["goal"] = treatment.direction.get(agent, "")
            if risk_constraints:
                obj["constraints"] = risk_constraints
            obj["playbook"] = _playbook_slice(m.id)
        tasks.append(Task(task_id=f"t{i:02d}", agent=m.id, label=label, objective=obj, scope=ScopeRef(kind="whole") if whole else ScopeRef(kind="clip", clip_ids=scope_ids), depends_on=[prev] if prev else [],
                          resource_class=m.resource_class, mutates_plan=m.mutates_plan, gate=[g.name for g in m.gates], max_attempts=2,
                          timeout_s=int(m.timeouts.get("task_s", 600)), approval=approval,
                          treatment_version=treatment.basis.get("created", "") if treatment else ""))
        prev = f"t{i:02d}"
    run = RunPlan(run_id=new_id("run"), intent_id=intent_id, mode=mode, template="revise" if mode == "revise" else "repair", base_revision=project.current_revision(),  # type: ignore[arg-type]
                  autonomy=autonomy, tasks=tasks, milestones=[{"after": tasks[-1].task_id, "name": "delivered"}], notes_for_ui=" | ".join(notes),
                  treatment_version=treatment.basis.get("created", "") if treatment else "",
                  playbook_versions=playbook_versions)
    validate_run_plan(run, set(registry.agents), {k: v["status"] for k, v in caps.items()})
    meta = {"baseline_revision": project.current_revision(), "scope_clip_ids": scope_ids if not whole else [], "whole": whole, "change_types": types, "cycle": cycle}
    if inherit is not None:
        meta.update({"baseline_revision": inherit.get("baseline_revision"), "scope_clip_ids": inherit.get("scope_clip_ids", []), "whole": bool(inherit.get("whole", True)),
                     "change_types": sorted(set(inherit.get("change_types", [])) | set(types))})
    return run, meta

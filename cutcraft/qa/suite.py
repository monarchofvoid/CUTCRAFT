"""QA suite (plan 10): technical QC + requirement verification + regression guard -> one QAReport with a computed verdict and repair suggestions.
Pure function of (project, plan, render, ledger, baseline): no model, no hidden state."""
from __future__ import annotations

from ..core.store import Project, atomic_write_json
from ..intent.ledger import active, build_requirements
from ..intent.models import IntentSpec, Requirement
from ..qc.checks import run_qc
from .regression import Baseline, run_regression
from .perceptual import run_perceptual
from .report import QAReport, ReqResult, compute_verdict
from .repair import suggest_repairs
from .requirements import CheckContext, evaluate


def ledger_from_plan(plan) -> list[Requirement]:
    """Projects edited before the Intent Engine existed still get a sensible ledger, derived from the plan's own brief."""
    b = plan.brief
    spec = IntentSpec(intent_id="legacy", raw_text=b.text, target_duration_s=b.target_duration_s, aspect=b.aspect, captions=None if b.captions else False, music=None if b.music else False,  # type: ignore[arg-type]
                      assumptions=["aiming for about"])  # marks the duration as inferred (SHOULD)
    return build_requirements(spec, None)


def probe_render(project: Project, manifest: dict) -> dict:
    from ..media.ffmpeg import ffprobe_json

    info = ffprobe_json(project.resolve(manifest["path"]))
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), {})
    return {"width": v.get("width"), "height": v.get("height"), "duration_ms": float(info["format"]["duration"]) * 1000}


def run_qa(project: Project, plan, manifest: dict, ledger: list[Requirement] | None, baseline: Baseline | None = None, cycle: int = 0) -> QAReport:
    qc = run_qc(project, plan, manifest).model_dump()
    reqs = active(ledger) if ledger else ledger_from_plan(plan)
    probe = probe_render(project, manifest)
    reg = run_regression(project, baseline, plan, manifest) if baseline is not None else None
    ctx = CheckContext(project=project, plan=plan, manifest=manifest, qc=qc, probe=probe, transcripts=project.transcripts(), baseline=baseline, regression=reg)
    results: list[ReqResult] = []
    for rq in reqs:
        r = evaluate(ctx, rq)
        results.append(ReqResult(requirement_id=rq.id, text=rq.text, severity=rq.severity, status=r.status, method=rq.verify.method, measured=r.measured, expected=r.expected,  # type: ignore[arg-type]
                                 detail=r.detail, owner_agents=rq.owner_agents, check=rq.verify.check, params=rq.verify.params, evidence=r.evidence))
    verdict, summary = compute_verdict(qc["status"], results, reg)
    perceptual = run_perceptual(project, plan)
    warn = [c for c in perceptual if c.status == "warning"]
    if warn:
        summary += "; picture check needs a look: " + "; ".join(c.name.replace("_", " ") for c in warn)
    rep = QAReport(render_id=manifest["render_id"], plan_revision=plan.revision, verdict=verdict, summary=summary, technical=qc, audio=ctx._audio or {}, requirements=results, perceptual=perceptual, regression=reg, cycle=cycle)
    rep.repairs = suggest_repairs(rep, plan) if verdict in ("failed", "passed_with_warnings") else []
    atomic_write_json(project.resolve(f"reports/qa_{manifest['render_id']}.json"), rep.model_dump())
    return rep


def build_baseline(project: Project, revision: int | None, scope_clip_ids: list[str], whole: bool, change_types: list[str]) -> Baseline | None:
    if not revision:
        return None
    plan = project.revision_plan(revision)
    if plan is None:
        return None
    from ..core.migrations import migrate_plan_v3
    from ..core.schemas import EditPlanV3
    from ..render.ffmpeg_renderer import plan_hash

    render, want = None, plan_hash(plan)
    hashes = {want, plan_hash(EditPlanV3.model_validate(migrate_plan_v3(plan.model_dump())[0]))}  # flag-on renders hash v3
    for m in sorted(project.renders(), key=lambda m: m.get("created", 0) or 0):
        if m.get("plan_revision") == revision and m.get("plan_hash", want) in hashes and m.get("full", True):
            render = m   # the newest FULL render of exactly that version (revision numbers can be reused after an undo, so the content hash must match too; a range render cannot stand in for the whole timeline)
    return Baseline(plan=plan, revision=revision, render=render, scope_clip_ids=set(scope_clip_ids), whole=whole, change_types=set(change_types))

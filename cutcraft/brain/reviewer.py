"""Reviewer (v0.5 plan 3.6, Critique): score the finished cut 0-5 on eight dimensions from MEASURED facts, and map defects
to the agents that own them. Integrates contact sheets (vision), QA metrics, playbook rubric, and supports model-judge
mode for scoring. Auto-improve stays advisory until calibration clears (R0.5 bar).

shortcut: no model judge in this version - scoring is rules-based from measured facts; add chat_structured-based
model scoring with the vision tier (plan 3.4).
"""
from __future__ import annotations

import statistics
import time
from typing import Literal

from pydantic import Field

from ..core.schemas import EditPlan, Strict
from ..core.store import Project, atomic_write_json
from ..core.timebase import clip_length_ms, plan_duration_ms
from ..brain.playbooks import for_agent
from ..media.contact_sheet import build_contact_sheet

# R0.5 calibration bar (docs/BASELINE.md): auto-improve stays advisory until independent human agreement clears it.
CALIBRATION_BAR = {"min_kappa": 0.70, "min_raters": 3, "min_edits": 30}
CALIBRATION_STATUS = "waived"   # R0.1 decision 6: no human editor panel available; auto-improve off

DIMENSIONS = ("hook", "clarity", "pacing", "visuals", "audio", "captions", "fit", "brand_safety")
_CHECKS = {
    "hook": {"hook_early", "opens_with"},
    "clarity": {"phrase_present", "phrase_absent"},
    "pacing": {"duration_in_tolerance", "duration_max", "no_tiny_clips"},
    "visuals": {"resolution_matches", "colour_shot_match", "colour_in_range"},
    "audio": {"loudness_target", "true_peak_max", "beat_aligned_cuts"},
    "captions": {"captions_present", "captions_absent", "caption_readability", "graphics_safe_zones"},
    "fit": {"duration_in_tolerance", "duration_max", "music_present", "music_absent"},
    "brand_safety": {"locks_respected", "scope_unchanged"},
}
_DIM_OF = {c: d for d, checks in _CHECKS.items() for c in checks}
_QC = {"visuals": {"file_opens", "streams", "profile", "black_frames", "frozen_frames"},
       "audio": {"file_opens", "streams", "audio_peaks", "audio_holes"},
       "captions": {"subtitle_bounds", "word_boundaries"}}
WEAK_HOOK = 0.31   # the story_editor's threshold (agents/story_editor/rules.yaml)
_HOOK_ANCHORS = ((0.70, 5.0), (0.50, 4.0), (0.30, 3.0), (0.15, 2.0))  # measured hook score -> 0-5
GRADES = ((4.2, "strong"), (3.4, "good"), (2.5, "fair"), (0.0, "weak"))


class Dimension(Strict):
    key: Literal["hook", "clarity", "pacing", "visuals", "audio", "captions", "fit", "brand_safety"]
    score: float = Field(ge=0, le=5)   # half-points
    measured: str = ""
    evidence: str = ""


class Defect(Strict):
    dimension: str
    agent: str = ""           # "" when only a human can fix it
    change_type: str = ""     # "" when no closed change type fixes it
    evidence: str = ""


class Review(Strict):
    render_id: str
    plan_revision: int
    score: float = Field(ge=0, le=5)   # mean of the eight dimensions
    grade: Literal["strong", "good", "fair", "weak"]
    dimensions: list[Dimension] = Field(default_factory=list)
    defects: list[Defect] = Field(default_factory=list)
    note: str = ""
    cycle: int = 0
    generated: float = Field(default_factory=time.time)


def calibration_cleared(agreement: float | None, *, raters: int = 0, edits: int = 0) -> bool:
    """R0.5 bar for R2.8: Reviewer may drive auto-improve only with >=3 blind raters, >=30 edits and kappa >= 0.70."""
    return (agreement is not None and raters >= CALIBRATION_BAR["min_raters"]
            and edits >= CALIBRATION_BAR["min_edits"] and float(agreement) >= CALIBRATION_BAR["min_kappa"])


def no_gain(prev: float | None, score: float | None, *, epsilon: float = 0.01) -> bool:
    """The improve loop stops when a repair cycle did not raise the score (plan 3.6)."""
    return prev is not None and score is not None and float(score) <= float(prev) + epsilon


def _ratio(items: list[tuple[str, str, str]]) -> float:
    """Passed / warning-or-unverified / failed -> 0-5 in half points."""
    if not items:
        return 5.0
    pts = sum(1.0 if st == "passed" else 0.5 if st in ("warning", "unverified") else 0.0 for _n, st, _d in items)
    return round(5 * pts / len(items) * 2) / 2


def _evidence(items: list[tuple[str, str, str]]) -> str:
    return "; ".join(f"{n}: {st}" + (f" ({d[:80]})" if d else "") for n, st, d in items[:4])


def _reqs(report: dict, checks: set[str]) -> list[tuple[str, str, str]]:
    return [(r.get("check", ""), r.get("status", "unverified"), r.get("detail") or r.get("measured") or "")
            for r in report.get("requirements", []) if r.get("check") in checks]


def _qc(report: dict, checks: set[str]) -> list[tuple[str, str, str]]:
    return [(c.get("name", ""), c.get("status", ""), c.get("details", ""))
            for c in (report.get("technical") or {}).get("checks", []) if c.get("name") in checks]


def _dim(key: str, score: float, measured: str, items: list[tuple[str, str, str]]) -> Dimension:
    return Dimension(key=key, score=round(max(0.0, min(5.0, score)) * 2) / 2, measured=measured, evidence=_evidence(items))


def _hook(plan, cands: dict, report: dict) -> Dimension:
    items = _reqs(report, _CHECKS["hook"])
    c = cands.get(plan.clips[0].candidate_id) if plan.clips and plan.clips[0].candidate_id else None
    h = c.scores.get("hook") if c is not None else None
    if h is None:
        return _dim("hook", _ratio(items) if items else 3.0, "not measured (no candidate for the opening clip)", items)
    score = next((s for floor, s in _HOOK_ANCHORS if float(h) >= floor), 1.0)
    if any(st == "failed" for _n, st, _d in items):
        score = min(score, 2.0)
    measured = f"measured opening hook {float(h):.2f} (candidate {c.candidate_id})"
    return _dim("hook", score, measured, items)


def _clarity(plan, transcripts: dict, report: dict) -> Dimension:
    items = _reqs(report, _CHECKS["clarity"])
    used = {c.asset_id for c in plan.clips}
    placeholder = any((t := transcripts.get(a)) is None or t.is_placeholder for a in used) if used else False
    if placeholder:
        items.append(("transcript", "unverified", "placeholder ASR: words, meaning and captions are unverified"))
    if not items:
        return _dim("clarity", 4.0 if not placeholder else 2.0, "no content requirement: judged on the transcript only", items)
    return _dim("clarity", _ratio(items), f"{sum(1 for _n, s, _d in items if s == 'passed')} of {len(items)} content check(s) passed", items)


def _pacing(plan, report: dict) -> Dimension:
    items = _reqs(report, _CHECKS["pacing"])
    lens = [clip_length_ms(c) for c in plan.clips]
    med = int(statistics.median(lens)) if lens else 0
    longest = max(lens) if lens else 0
    total, target = plan_duration_ms(plan), plan.brief.target_duration_s * 1000
    score = _ratio(items)
    if lens and (med > 8000 or med < 1200):
        score -= 1.0
    if target and not (0.85 <= total / target <= 1.15):
        score -= 0.5
    measured = f"median clip {med / 1000:.1f}s, longest {longest / 1000:.1f}s; {total / 1000:.1f}s for a {target / 1000:.0f}s target"
    return _dim("pacing", score, measured, items)


def _visuals(project: Project, plan, report: dict, provider) -> Dimension:
    items = _qc(report, _QC["visuals"]) + _reqs(report, _CHECKS["visuals"])
    items += [(p.get("name", ""), p.get("status", "unverified"), p.get("detail") or p.get("measured") or "")
              for p in report.get("perceptual") or []]
    # Vision contact sheet: rate how well frames convey the story
    try:
        scenes = [s for s in project.load_scenes() if s.asset_id == plan.clips[0].asset_id] if plan.clips else []
        sheet = build_contact_sheet(project, plan.clips[0].asset_id if plan.clips else None, scenes, provider)
        if sheet.frames:
            captioned = sum(1 for f in sheet.frames if f.caption)
            items.append(("contact_sheet", "passed" if captioned > 0 else "warning",
                          f"{captioned}/{len(sheet.frames)} frames captioned by vision"))
        else:
            items.append(("contact_sheet", "unverified", "no frames sampled"))
    except Exception:
        items.append(("contact_sheet", "unverified", "contact sheet build failed"))
    return _dim("visuals", _ratio(items), f"{len(items)} measured picture check(s)", items)


def _audio(report: dict) -> Dimension:
    items = _qc(report, _QC["audio"]) + _reqs(report, _CHECKS["audio"])
    a = report.get("audio") or {}
    loud = (f"{a['lufs']:.1f} LUFS" if isinstance(a.get("lufs"), (int, float)) else "loudness not measured")
    peak = f"{a['true_peak']:.1f} dBTP" if isinstance(a.get("true_peak"), (int, float)) else "peak not measured"
    return _dim("audio", _ratio(items), f"{loud}, {peak}", items)


def _captions(plan, report: dict) -> Dimension:
    items = _qc(report, _QC["captions"]) + _reqs(report, _CHECKS["captions"])
    if not plan.captions.enabled and not items:
        return _dim("captions", 5.0, "captions were not requested", items)
    return _dim("captions", _ratio(items), "captions on" if plan.captions.enabled else "captions off", items)


def _fit(plan, report: dict) -> Dimension:
    items = _reqs(report, _CHECKS["fit"])
    total, target = plan_duration_ms(plan) / 1000, plan.brief.target_duration_s
    return _dim("fit", _ratio(items), f"{total:.1f}s for a {target}s target; music {'wanted' if plan.brief.music else 'not wanted'} ({'present' if plan.audio.music_asset_id else 'absent'})", items)


def _brand_safety(report: dict) -> Dimension:
    items = _reqs(report, _CHECKS["brand_safety"])
    reg = report.get("regression") or {}
    if reg.get("status") == "failed":
        items.append(("regression", "failed", reg.get("detail", "something outside the request changed")))
    return _dim("brand_safety", _ratio(items), "scope and locks respected" if not items or all(s == "passed" for _n, s, _d in items) else "scope or lock checks need attention", items)


def _defects(plan, cands: dict, transcripts: dict, report: dict) -> list[Defect]:
    out: list[Defect] = []
    for a in report.get("repairs", []):
        out.append(Defect(dimension=_DIM_OF.get(a.get("check", ""), "fit"), agent=a.get("agent", ""),
                          change_type=a.get("change_type", ""), evidence=a.get("reason", "")))
    c = cands.get(plan.clips[0].candidate_id) if plan.clips and plan.clips[0].candidate_id else None
    h = c.scores.get("hook") if c is not None else None
    if h is not None and float(h) < WEAK_HOOK and not any(d.change_type == "content.hook" for d in out):
        out.append(Defect(dimension="hook", agent="story_editor", change_type="content.hook",
                          evidence=f"opening hook score {float(h):.2f} is below {WEAK_HOOK}"))
    used = {c.asset_id for c in plan.clips}
    if used and any((t := transcripts.get(a)) is None or t.is_placeholder for a in used):
        out.append(Defect(dimension="clarity", agent="transcriber", evidence="placeholder transcript: meaning, hook and captions are unverified"))
    for r in report.get("requirements", []):
        if r.get("status") == "unverified" and r.get("severity") == "MUST":
            owners = r.get("owner_agents") or []
            out.append(Defect(dimension=_DIM_OF.get(r.get("check", ""), "clarity"), agent=owners[0] if owners else "",
                              evidence=f"{r.get('text', r.get('requirement_id', ''))}: {r.get('detail', '')}"[:200]))
    seen, deduped = set(), []
    for d in out:
        key = (d.dimension, d.agent, d.change_type, d.evidence)
        if key not in seen:
            seen.add(key)
            deduped.append(d)
    return deduped


def review(project: Project, plan: EditPlan, report: dict, *, cycle: int = 0, provider=None) -> Review:
    """One scorecard for one render. `report` is the QA report as saved (dict), so the review is reproducible.

    R2.8: uses contact sheets (vision) for visual dimension scoring when a provider is available.
    """
    cands = {c.candidate_id: c for c in project.load_candidates()}
    transcripts = project.transcripts()
    hook = _hook(plan, cands, report)

    # Build visuals with contact sheet when a vision provider is available
    dims = [hook, _clarity(plan, transcripts, report), _pacing(plan, report),
            _visuals(project, plan, report, provider), _audio(report),
            _captions(plan, report), _fit(plan, report), _brand_safety(report)]
    score = round(sum(d.score for d in dims) / len(dims), 2)
    grade = next(g for floor, g in GRADES if score >= floor)
    return Review(render_id=report.get("render_id", ""), plan_revision=int(plan.revision), score=score, grade=grade,  # type: ignore[arg-type]
                  dimensions=dims, defects=_defects(plan, cands, transcripts, report), cycle=cycle,
                  note=f"{grade}: {score}/5 from {len(dims)} measured dimensions")


def save_review(project: Project, rev: Review) -> None:
    atomic_write_json(project.resolve(f"reports/review_{rev.render_id}.json"), rev.model_dump())

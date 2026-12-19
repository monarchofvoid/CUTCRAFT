"""Requirements Ledger (plan 4.4): every requirement carries HOW it is verified and WHO owns the fix. Stable ids mean a revision
('make it 20 seconds') replaces the old requirement instead of stacking a contradictory one. Persisted per project, survives restarts."""
from __future__ import annotations

import re
import time
from typing import Any

from ..core.store import Project, atomic_write_json, new_id
from .models import IntentSpec, Requirement, VerifySpec

LEDGER = "intent/ledger.json"


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9\u0900-\u097f]+", "_", s.lower()).strip("_")[:24] or "x"


def _req(id: str, text: str, check: str, params: dict | None = None, *, severity: str = "MUST", source: str = "platform_default", owners: list[str] | None = None, method: str = "deterministic") -> Requirement:
    return Requirement(id=id, text=text, severity=severity, source=source, verify=VerifySpec(method=method, check=check, params=params or {}), owner_agents=owners or [])  # type: ignore[arg-type]


def build_requirements(spec: IntentSpec, ctx: Any = None) -> list[Requirement]:
    """Universal platform defaults + everything the user said. Deterministic ids -> same intent, same ledger."""
    r: list[Requirement] = []
    aspect = spec.aspect or "9:16"
    r.append(_req("technical", "The video plays back cleanly (no corrupt streams, black or frozen frames, audio dropouts).", "technical_qc_passed", owners=["renderer"]))
    r.append(_req("resolution", f"The video is {aspect}.", "resolution_matches", {"aspect": aspect}, owners=["renderer"]))
    tgt = spec.target_duration_s
    if tgt:
        explicit = not any("aiming for about" in a.lower() for a in spec.assumptions)
        r.append(_req("duration", f"About {tgt}s long (within 15%).", "duration_in_tolerance", {"target_s": tgt, "tolerance_pct": 15},
                      severity="MUST" if explicit else "SHOULD", source="user" if explicit else "assumption", owners=["fine_cutter", "story_editor"]))
    if spec.max_duration_s:
        hard = spec.max_duration_source == "user"
        r.append(_req("duration_max", f"Never longer than {spec.max_duration_s}s.", "duration_max", {"max_s": spec.max_duration_s}, severity="MUST" if hard else "SHOULD",
                      source="user" if hard else "platform_default", owners=["fine_cutter", "story_editor"]))
    r.append(_req("loudness", "Loudness is at the platform target (-14 LUFS, within 0.5 LU).", "loudness_target", {"lufs": -14.0, "tolerance_lu": 0.5}, owners=["mixer"]))
    r.append(_req("true_peak", "No clipping: true peak stays at or below -1 dBTP.", "true_peak_max", {"max_dbtp": -1.0}, owners=["mixer"]))
    r.append(_req("tiny_clips", "No fragment of a clip shorter than 0.3 s.", "no_tiny_clips", {"min_ms": 300}, severity="SHOULD", owners=["fine_cutter"]))
    r.append(_req("colour_range", "Exposure stays in range after the grade.", "colour_in_range", {"min_luma": 0.12, "max_luma": 0.88}, severity="SHOULD", owners=["colorist"]))
    r.append(_req("colour_match", "Adjacent shots are colour-matched.", "colour_shot_match", {"max_delta_e": 18.0}, severity="SHOULD", owners=["colorist"]))
    r.append(_req("hook", "Speech starts quickly: a viewer hears words in the first 3 seconds.", "hook_early", {"within_s": 3}, severity="SHOULD", owners=["story_editor"]))
    if spec.captions is not False:
        r.append(_req("captions_readable", "Captions are readable: large enough, short lines, inside the safe area.", "caption_readability", {"min_px": 40, "max_words": 6}, owners=["captioner"]))
    if spec.captions is True:
        r.append(_req("captions_on", "Captions are burned in.", "captions_present", source="user", owners=["captioner"]))
    elif spec.captions is False:
        r.append(_req("captions_off", "No captions are burned in.", "captions_absent", source="user", owners=["captioner"]))
    if spec.music is False:
        r.append(_req("music_off", "No music.", "music_absent", source="user", owners=["mixer"]))
    elif spec.music is True and getattr(ctx, "has_music_asset", True):
        r.append(_req("music_on", "A music bed plays under the speech.", "music_present", source="user", owners=["mixer"]))
    for p in spec.must_haves:
        r.append(_req(f"must_{_slug(p)}", f"The video includes: {p}.", "phrase_present", {"phrase": p}, source="user", owners=["story_editor"], method="transcript"))
    for p in spec.opens_with:
        r.append(_req(f"opens_{_slug(p)}", f"The video opens with: {p}.", "opens_with", {"phrase": p, "within_words": 12}, source="user", owners=["story_editor"], method="transcript"))
    for p in spec.must_nots:
        r.append(_req(f"not_{_slug(p)}", f"The video does not mention: {p}.", "phrase_absent", {"phrase": p}, source="user", owners=["story_editor", "fine_cutter"], method="transcript"))
    if spec.tone:
        r.append(Requirement(id=f"tone_{_slug(spec.tone)}", text=f"The tone feels {spec.tone}.", severity="SHOULD", source="user", verify=VerifySpec(method="human_only"), owner_agents=[]))
    return r


# ----------------------------------------------------------------------------- persistence + merge
def load_ledger(project: Project) -> list[Requirement]:
    import json

    f = project.resolve(LEDGER)
    if not f.exists():
        return []
    try:
        return [Requirement.model_validate(x) for x in json.loads(f.read_text(encoding="utf-8")).get("requirements", [])]
    except Exception:  # a corrupt ledger must not block editing: start clean, the next intent rebuilds it
        return []


def save_ledger(project: Project, reqs: list[Requirement]) -> None:
    atomic_write_json(project.resolve(LEDGER), {"updated": time.time(), "requirements": [x.model_dump() for x in reqs]})


def merge_ledger(existing: list[Requirement], delta: list[Requirement], remove_ids: list[str] | None = None) -> list[Requirement]:
    """New requirement with an existing id REPLACES it; ids in remove_ids are marked removed (kept for the audit trail, never evaluated)."""
    by = {x.id: x for x in existing}
    for d in delta:
        by[d.id] = d
    for i in remove_ids or []:
        if i in by:
            by[i] = by[i].model_copy(update={"status": "removed"})
    return list(by.values())


def active(reqs: list[Requirement]) -> list[Requirement]:
    return [x for x in reqs if x.status == "active"]


def save_intent(project: Project, spec: IntentSpec) -> None:
    atomic_write_json(project.resolve(f"intent/{spec.intent_id}.json"), spec.model_dump())
    atomic_write_json(project.resolve("intent/latest.json"), {"intent_id": spec.intent_id, "mode": spec.mode, "saved": time.time()})


def load_intent(project: Project, intent_id: str) -> IntentSpec | None:
    import json

    if not re.fullmatch(r"[A-Za-z0-9_\-]+", intent_id or ""):
        return None
    f = project.resolve(f"intent/{intent_id}.json")
    return IntentSpec.model_validate(json.loads(f.read_text(encoding="utf-8"))) if f.exists() else None


def latest_intent(project: Project) -> IntentSpec | None:
    import json

    f = project.resolve("intent/latest.json")
    if not f.exists():
        return None
    try:
        return load_intent(project, json.loads(f.read_text(encoding="utf-8"))["intent_id"])
    except Exception:
        return None


def build_revision_requirements(spec: IntentSpec, raw: str) -> list[Requirement]:
    """A revision changes the ledger only where the user said something checkable; it ALWAYS adds the guardrails that make re-edits safe."""
    from .interpreter import extract_phrases

    r: list[Requirement] = [
        _req("locks", "Everything you locked is exactly as it was.", "locks_respected", source="platform_default", owners=["master"], method="plan_structural"),
        _req("scope_unchanged", "Nothing outside the part you asked to change was altered.", "scope_unchanged", source="platform_default", owners=["master"], method="plan_structural"),
    ]
    for d in spec.directives:
        p = d.params
        if d.change_type == "content.retarget" and p.get("target_s"):
            r.append(_req("duration", f"About {p['target_s']}s long (within 15%).", "duration_in_tolerance", {"target_s": p["target_s"], "tolerance_pct": 15}, source="user", owners=["fine_cutter", "story_editor"]))
            if p.get("max_s"):
                r.append(_req("duration_max", f"Never longer than {p['max_s']}s.", "duration_max", {"max_s": p["max_s"]}, source="user", owners=["fine_cutter", "story_editor"]))
        if d.change_type == "content.remove":   # the user changed the content on purpose: the old length target no longer binds (kept for the audit trail, not evaluated)
            r.append(_req("duration", "About the requested length.", "duration_in_tolerance", {"target_s": 1, "tolerance_pct": 15}, severity="SHOULD", source="assumption", owners=["fine_cutter"])
                     .model_copy(update={"status": "removed", "note": "superseded: you removed a part, so the length follows your edit"}))
        if d.change_type == "audio.music" and p.get("action") == "remove":
            r.append(_req("music_off", "No music.", "music_absent", source="user", owners=["mixer"]))
        if d.change_type == "captions.toggle":
            on = bool(p.get("enabled"))
            r.append(_req("captions_on" if on else "captions_off", "Captions are burned in." if on else "No captions are burned in.", "captions_present" if on else "captions_absent", source="user", owners=["captioner"]))
        if d.change_type == "content.hook" and p.get("opens_with"):
            r.append(_req(f"opens_{_slug(p['opens_with'])}", f"The video opens with: {p['opens_with']}.", "opens_with", {"phrase": p["opens_with"], "within_words": 12}, source="user", owners=["story_editor"], method="transcript"))
        if d.change_type == "timing.beat_sync":
            r.append(_req("beat_sync", "Cuts land on the music's beat (within 40 ms).", "beat_aligned_cuts", {"tolerance_ms": 40, "clip_ids": d.scope.clip_ids}, source="user", owners=["fine_cutter"]))
        if d.change_type in ("color.correct", "color.match", "color.look"):
            r.append(_req("colour_range", "Exposure stays in range after the grade.", "colour_in_range", {"min_luma": 0.12, "max_luma": 0.88}, severity="SHOULD", source="user", owners=["colorist"]))
            r.append(_req("colour_match", "Adjacent shots are colour-matched.", "colour_shot_match", {"max_delta_e": 18.0}, severity="SHOULD", source="user", owners=["colorist"]))
        if d.change_type == "graphics.text":
            r.append(_req("graphics_zones", "Titles and lower thirds stay clear of faces and captions.", "graphics_safe_zones", source="user", owners=["graphics_designer"]))
    must, nots, _ = extract_phrases(raw)
    for ph in must:
        r.append(_req(f"must_{_slug(ph)}", f"The video includes: {ph}.", "phrase_present", {"phrase": ph}, source="user", owners=["story_editor"], method="transcript"))
    for ph in nots:
        r.append(_req(f"not_{_slug(ph)}", f"The video does not mention: {ph}.", "phrase_absent", {"phrase": ph}, source="user", owners=["story_editor", "fine_cutter"], method="transcript"))
    return r

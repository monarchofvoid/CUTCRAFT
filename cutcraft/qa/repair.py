"""Failed requirement -> who can fix it and with what directive (plan 10.7). The Master turns these into a bounded repair run."""
from __future__ import annotations

from .report import QAReport, RepairAction, ReqResult

MAX_CYCLES = 2


def _plan_for(r: ReqResult, plan) -> list[RepairAction]:
    c, ev, p = r.check, r.evidence, r.params
    mk = lambda agent, ct, params=None, why="": [RepairAction(requirement_id=r.requirement_id, check=c, agent=agent, change_type=ct, params=params or {}, reason=why or r.detail or r.text)]  # noqa: E731
    if c in ("duration_in_tolerance", "duration_max"):
        d, tgt = ev.get("duration_s", 0), ev.get("target_s") or ev.get("max_s") or 0
        if tgt and d > tgt:
            return mk("fine_cutter", "timing.fit_duration", {"target_s": float(tgt) if c == "duration_in_tolerance" else float(tgt) * 0.97}, f"{d:.1f}s is longer than {tgt}s")
        if tgt and d < tgt:
            return mk("story_editor", "content.retarget", {"target_s": int(tgt)}, f"{d:.1f}s is shorter than {tgt}s")
    if c in ("loudness_target", "true_peak_max"):
        return mk("mixer", "audio.loudness_correct", {"measured_lufs": ev.get("lufs"), "target_lufs": ev.get("target", -14.0), "true_peak": ev.get("true_peak")}, r.detail or f"measured {r.measured}")
    if c == "caption_readability":
        return mk("captioner", "captions.readability_fix", {"min_px": p.get("min_px", 40), "max_words": p.get("max_words", 6)}, r.detail)
    if c in ("captions_present",):
        return mk("captioner", "captions.toggle", {"enabled": True})
    if c == "captions_absent":
        return mk("captioner", "captions.toggle", {"enabled": False})
    if c == "music_absent":
        return mk("mixer", "audio.music", {"action": "remove"})
    if c == "music_present":
        return mk("mixer", "audio.music", {"action": "add"})
    if c == "phrase_present":
        return mk("story_editor", "content.include", {"phrase": p.get("phrase", "")}, f"'{p.get('phrase', '')}' is missing")
    if c == "opens_with":
        return mk("story_editor", "content.hook", {"opens_with": p.get("phrase", "")}, f"does not open with '{p.get('phrase', '')}'")
    if c == "phrase_absent":
        return mk("fine_cutter", "content.exclude", {"phrase": p.get("phrase", "")}, f"'{p.get('phrase', '')}' is still mentioned")
    if c == "hook_early":
        return mk("story_editor", "content.hook", {}, r.detail)
    if c == "no_tiny_clips":
        return mk("fine_cutter", "timing.merge_tiny", {"min_ms": p.get("min_ms", 300), "clip_ids": ev.get("clip_ids", [])}, r.detail)
    if c in ("scope_unchanged", "locks_respected"):
        return mk("master", "revert", {}, r.detail or "something outside the requested change was altered")
    return []   # technical faults, subjective items, unknown checks: reported, never auto-"repaired"


def suggest_repairs(report: QAReport, plan=None) -> list[RepairAction]:
    out: list[RepairAction] = []
    seen: set = set()
    for r in report.requirements:
        if r.status != "failed":
            continue
        for a in _plan_for(r, plan):
            key = (a.agent, a.change_type, str(sorted(a.params.items(), key=lambda kv: kv[0]))[:200])
            if key not in seen:
                seen.add(key)
                out.append(a)
    # MUST failures first: a repair run should spend its budget on what blocks delivery
    must = {r.requirement_id for r in report.requirements if r.severity == "MUST"}
    out.sort(key=lambda a: 0 if a.requirement_id in must else 1)
    return out

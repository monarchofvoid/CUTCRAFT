from __future__ import annotations

import re

from ...core.timebase import plan_duration_ms, words_for_clip
from ..gates import GateContext, bad, gate, ok, skip

END = re.compile(r"[.!?\u2026\u0964][\"')\]]*$")


@gate("hook_present")
def hook_present(c: GateContext):
    p = c.plan_after
    if not p or not p.clips:
        return bad("hook_present", "no clips", ">= 1")
    first = p.clips[0]
    if first.role != "hook":
        return bad("hook_present", f"opening role '{first.role}'", "hook")
    t = c.transcripts.get(first.asset_id)
    if not t or t.is_placeholder:
        return ok("hook_present", "opening clip marked hook", detail="timing not measurable without a real transcript")
    ws = words_for_clip(first, t)
    off = (ws[0].start_ms - first.src_in_ms) if ws else None
    lim = c.rules["hook_start_max_ms"]
    return ok("hook_present", f"first word at +{off} ms", f"<= {lim} ms") if off is not None and off <= lim else bad("hook_present", f"first word at +{off} ms", f"<= {lim} ms", "dead air at the top of the opening clip")


@gate("duration_within_budget")
def duration_within_budget(c: GateContext):
    p = c.plan_after
    target, dur = p.brief.target_duration_s * 1000, plan_duration_ms(p)
    tol = max(c.rules["duration_tolerance_floor_ms"], target * c.rules["duration_tolerance_share"])
    return ok("duration_within_budget", f"{dur / 1000:.1f}s", f"{target / 1000:.0f}s +/- {tol / 1000:.1f}s") if abs(dur - target) <= tol else bad("duration_within_budget", f"{dur / 1000:.1f}s", f"{target / 1000:.0f}s +/- {tol / 1000:.1f}s")


@gate("no_mid_sentence_start_or_end")
def no_mid_sentence(c: GateContext):
    pause, viol, checked = c.rules["sentence_pause_ms"], 0, 0
    for cl in c.plan_after.clips:
        t = c.transcripts.get(cl.asset_id)
        if not t or t.is_placeholder or not t.words:
            continue
        ws = t.words
        inside = [i for i, w in enumerate(ws) if cl.src_in_ms <= (w.start_ms + w.end_ms) // 2 < cl.src_out_ms]
        if not inside:
            continue
        checked += 1
        i0, i1 = inside[0], inside[-1]
        starts = i0 == 0 or END.search(ws[i0 - 1].text) or ws[i0].start_ms - ws[i0 - 1].end_ms >= pause
        ends = i1 == len(ws) - 1 or END.search(ws[i1].text) or ws[i1 + 1].start_ms - ws[i1].end_ms >= pause
        viol += (0 if starts else 1) + (0 if ends else 1)
    if not checked:
        return skip("no_mid_sentence_start_or_end", "placeholder transcript")
    return ok("no_mid_sentence_start_or_end", f"{viol} violations in {checked} clip(s)", "0") if viol == 0 else bad("no_mid_sentence_start_or_end", f"{viol} violations", "0", "a clip starts or ends in the middle of a sentence")


@gate("all_selected_ids_valid")
def all_selected_ids_valid(c: GateContext):
    cands = {x.candidate_id: x for x in c.project.load_candidates()}
    for cl in c.plan_after.clips:
        x = cands.get(cl.candidate_id or "")
        if x is None:
            return bad("all_selected_ids_valid", f"unknown candidate {cl.candidate_id}", "a measured candidate id")
        if (x.source_start_ms, x.source_end_ms, x.asset_id) != (cl.src_in_ms, cl.src_out_ms, cl.asset_id):
            return bad("all_selected_ids_valid", f"clip differs from {x.candidate_id}", "exact candidate range", "a timestamp did not come from the analysis")
    return ok("all_selected_ids_valid", f"{len(c.plan_after.clips)} clip(s) match their candidates")

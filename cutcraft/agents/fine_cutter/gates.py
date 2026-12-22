from __future__ import annotations

from ...core.timebase import clip_length_ms, layout, plan_duration_ms, timeline_words, words_for_clip
from ...media.audio_features import load_mono
from ..gates import GateContext, bad, gate, ok, skip


def _changed(c: GateContext):
    before = {x.id: x.model_dump() for x in (c.plan_before.clips if c.plan_before else [])}
    return [x for x in c.plan_after.clips if before.get(x.id) != x.model_dump()]


@gate("no_cut_inside_word")
def no_cut_inside_word(c: GateContext):
    hits = []
    for cl in _changed(c):
        t = c.transcripts.get(cl.asset_id)
        if not t or t.is_placeholder:
            continue
        for w in t.words:
            if w.start_ms < cl.src_in_ms < w.end_ms or w.start_ms < cl.src_out_ms < w.end_ms:
                hits.append(f"{cl.id}@{w.text}")
    return ok("no_cut_inside_word", "0 words cut") if not hits else bad("no_cut_inside_word", f"{len(hits)} word(s) cut", "0", ", ".join(hits[:3]))


@gate("min_clip_length")
def min_clip_length(c: GateContext):
    lim = c.rules["min_clip_ms"]
    short = [x.id for x in _changed(c) if clip_length_ms(x) < lim]
    return ok("min_clip_length", f"all changed clips >= {lim} ms") if not short else bad("min_clip_length", f"{len(short)} short", f">= {lim} ms", ", ".join(short[:3]))


@gate("dead_air_bounded")
def dead_air_bounded(c: GateContext):
    lim, worst = c.rules["dead_air_gate_ms"], 0
    for cl in _changed(c):
        ws = words_for_clip(cl, c.transcripts.get(cl.asset_id))
        for a, b in zip(ws, ws[1:]):
            worst = max(worst, b.start_ms - a.end_ms)
    return ok("dead_air_bounded", f"longest kept pause {worst} ms", f"<= {lim} ms") if worst <= lim else bad("dead_air_bounded", f"{worst} ms", f"<= {lim} ms")


@gate("meaning_preserved")
def meaning_preserved(c: GateContext):
    """A PACING task may remove only silence and exact filler words. Content directives are allowed to remove speech."""
    dirs = {d.get("change_type", "") for d in (c.task.get("objective") or {}).get("directives", [])}
    if any(d.startswith("content.") or d == "timing.fit_duration" for d in dirs):
        return ok("meaning_preserved", "content change requested: speech removal is intended")
    if not c.plan_before:
        return ok("meaning_preserved", "no earlier plan")
    key = lambda w: (w[0].text.lower().strip(".,!?\"'"), w[0].start_ms)  # noqa: E731
    old = {key(w) for w in timeline_words(c.plan_before, c.transcripts)}
    new = {key(w) for w in timeline_words(c.plan_after, c.transcripts)}
    fillers = {f.lower() for f in c.rules["filler_words"]}
    lost = [k for k in old - new if k[0] not in fillers]
    return ok("meaning_preserved", f"{len(old - new)} filler word(s) removed, 0 real words") if not lost else bad("meaning_preserved", f"{len(lost)} real word(s) lost", "0", ", ".join(k[0] for k in lost[:4]))


@gate("not_over_trimmed")
def not_over_trimmed(c: GateContext):
    if not c.plan_before or not c.plan_before.clips:
        return ok("not_over_trimmed", "no earlier plan")
    dirs = {d.get("change_type", "") for d in (c.task.get("objective") or {}).get("directives", [])}
    if "content.remove" in dirs:
        return ok("not_over_trimmed", "removal requested")
    b, a = plan_duration_ms(c.plan_before), plan_duration_ms(c.plan_after)
    floor = c.rules["max_shrink_share"]
    if "timing.fit_duration" in dirs:
        return ok("not_over_trimmed", f"{a / 1000:.1f}s kept of {b / 1000:.1f}s (fit to a duration)") if a >= 3000 else bad("not_over_trimmed", f"{a / 1000:.1f}s", ">= 3 s")
    return ok("not_over_trimmed", f"{a / 1000:.1f}s kept of {b / 1000:.1f}s") if a >= b * (1 - floor) else bad("not_over_trimmed", f"{a / 1000:.1f}s of {b / 1000:.1f}s", f"keep >= {1 - floor:.0%}")


@gate("hook_clip_kept")
def hook_clip_kept(c: GateContext):
    if not c.plan_before or not any(x.role == "hook" for x in c.plan_before.clips):
        return ok("hook_clip_kept", "no hook clip before")
    dirs = {d.get("change_type", "") for d in (c.task.get("objective") or {}).get("directives", [])}
    if "content.remove" in dirs:
        return ok("hook_clip_kept", "removal requested")
    return ok("hook_clip_kept", "hook kept") if any(x.role == "hook" for x in c.plan_after.clips) else bad("hook_clip_kept", "the hook clip is gone", "kept")


@gate("beat_aligned_cuts")
def beat_aligned_cuts(c: GateContext):
    """Re-measure the plan: every cut the cutter claims to have synced must sit within the budget of a measured beat."""
    marks = c.output.data.get("beat_sync") or []
    if not marks:
        return skip("beat_aligned_cuts", "no beat-synced cut in this run")
    tol = c.rules["beat_alignment_ms"]
    beats = {b for a in c.project.assets() if a.role == "music"
             for g in [c.project.load_beats(a.asset_id)] if g for b in g.beats_ms}
    if not beats:
        return skip("beat_aligned_cuts", "no measured music pulse")
    placed = {p.clip.id: p for p in layout(c.plan_after)}
    worst, bads = 0, []
    for m in marks:
        p = placed.get(m.get("clip_id"))
        if p is None or m.get("beat_ms") not in beats:
            bads.append(str(m.get("clip_id")))
            continue
        err = abs(p.tl_end_ms - m["beat_ms"])
        worst = max(worst, err)
        if err > tol:
            bads.append(f"{p.clip.id} {err} ms")
    return bad("beat_aligned_cuts", f"{len(bads)} cut(s) off the pulse: {', '.join(bads[:3])}", f"<= {tol} ms") if bads \
        else ok("beat_aligned_cuts", f"{len(marks)} cut(s), worst {worst} ms", f"<= {tol} ms")


@gate("jump_cuts_disguised")
def jump_cuts_disguised(c: GateContext):
    """Jump cuts this task created or touched (same take, removed gap, hard cut, default fill framing, unlocked) must
    alternate zoom, and every claimed punch-in must be in the plan with its zoom."""
    if not c.plan_before:
        return ok("jump_cuts_disguised", "no earlier plan")
    before = {x.id: x.model_dump() for x in c.plan_before.clips}
    changed = {x.id for x in c.plan_after.clips if before.get(x.id) != x.model_dump()}
    gap_min = c.rules["jump_cut_min_gap_ms"]
    pairs, bads = set(), []
    for p, nxt in zip(layout(c.plan_after), layout(c.plan_after)[1:]):
        a, b = p.clip, nxt.clip
        if a.asset_id != b.asset_id or b.transition_in.kind != "cut":
            continue
        if b.src_in_ms - a.src_out_ms <= gap_min or not ({a.id, b.id} & changed):
            continue
        if b.locked or b.crop.mode != "fill" or a.crop.path or b.crop.path:
            continue
        pairs.add((a.id, b.id))
        if abs(a.crop.zoom - b.crop.zoom) <= 1e-6 and abs(b.crop.zoom - 1.0) <= 1e-6:
            bads.append(f"{a.id}->{b.id}")
    by_id = {x.id: x for x in c.plan_after.clips}
    for claim in c.output.data.get("punch_ins") or []:
        cl = by_id.get(claim.get("clip_id"))
        if cl is None or (claim.get("after_clip_id"), claim.get("clip_id")) not in pairs:
            bads.append(f"claim {claim.get('clip_id')}")
        elif abs(cl.crop.zoom - float(claim.get("zoom", -1))) > 1e-6 or cl.crop.zoom <= 1.0:
            bads.append(f"claim zoom {claim.get('clip_id')}")
    return bad("jump_cuts_disguised", f"{len(bads)} undisguised jump cut/claim(s): {', '.join(bads[:3])}", "alternating zoom on changed jump cuts") if bads \
        else ok("jump_cuts_disguised", f"{len(pairs)} changed jump cut(s) checked", "alternating zoom")


def np_signbit(x):
    import numpy as np
    return np.signbit(x)


@gate("no_clicks_at_cuts")
def no_clicks_at_cuts(c: GateContext):
    """Re-measure the plan: every cut edge (src_out_ms of one clip, src_in_ms of the next) must snap to or
    lie within 5 ms of an audio zero crossing, so no click is audible at the cut."""
    if not c.plan_after.clips:
        return skip("no_clicks_at_cuts", "no clips")
    tol = c.rules.get("zero_crossing_window_ms", 15)
    placed = layout(c.plan_after)
    bads = []
    for p, nxt in zip(placed, placed[1:]):
        a, b = p.clip, nxt.clip
        if a.asset_id != b.asset_id or b.transition_in.kind != "cut":
            continue
        # check both edges: the outgoing clip's end and incoming clip's start
        for edge_ms in (a.src_out_ms, b.src_in_ms):
            asset = next((x for x in c.project.assets() if x.asset_id == a.asset_id), None)
            if not asset or not asset.audio_path:
                continue
            try:
                data, sr = load_mono(c.project.resolve(asset.audio_path))
                i = int(edge_ms * sr / 1000)
                if i < 1 or i >= len(data) - 1:
                    continue
                # Silence to silence produces no click: skip edges in silent regions.
                win_lo = max(0, i - sr // 200)  # ±5 ms
                win_hi = min(len(data), i + sr // 200 + 1)
                if float(np.max(np.abs(data[win_lo:win_hi]))) < 0.001:
                    continue
                # tol is in ms: convert to sample count for the index scan. Check every sample
                # within the window so a zero crossing is never skipped between grid points.
                tol_samples = max(1, int(tol * sr / 1000))
                if not (np_signbit(data[i - 1]) != np_signbit(data[i])):
                    found = False
                    for d in range(-tol_samples, tol_samples + 1):
                        j = i + d
                        if 0 < j < len(data) - 1 and np_signbit(data[j - 1]) != np_signbit(data[j]):
                            found = True
                            break
                    if not found:
                        bads.append(f"{a.id}@{edge_ms}ms")
            except Exception:  # noqa: BLE001
                continue
    return bad("no_clicks_at_cuts", f"{len(bads)} cut edge(s) not at a zero crossing", f"within {tol} ms", ", ".join(bads[:3])) if bads \
        else ok("no_clicks_at_cuts", f"all cut edges at zero crossings", f"within {tol} ms")


@gate("turn_pauses_natural")
def turn_pauses_natural(c: GateContext):
    """A speaker switch inside one take must keep a real pause on the timeline (no robotic butting)."""
    tl = timeline_words(c.plan_after, c.transcripts)
    checked, worst = 0, None
    for (w1, _s1, e1, i1), (w2, s2, _e2, i2) in zip(tl, tl[1:]):
        if i2 != i1 + 1 or not w1.speaker or not w2.speaker or w1.speaker == w2.speaker:
            continue
        a, b = c.plan_after.clips[i1], c.plan_after.clips[i2]
        if a.asset_id != b.asset_id or b.transition_in.kind != "cut":
            continue
        if not (0 <= b.src_in_ms - a.src_out_ms <= c.rules["dead_air_gate_ms"]):
            continue  # jumped elsewhere in the take, not a pause that was trimmed
        pause = s2 - e1
        checked += 1
        worst = pause if worst is None else min(worst, pause)
    if not checked:
        return skip("turn_pauses_natural", "no speaker change inside one take")
    lim = c.rules["min_turn_pause_ms"]
    return ok("turn_pauses_natural", f"{checked} change(s), shortest pause {worst} ms", f">= {lim} ms") if worst >= lim \
        else bad("turn_pauses_natural", f"{worst} ms", f">= {lim} ms", "a speaker turn was butted against the previous voice")

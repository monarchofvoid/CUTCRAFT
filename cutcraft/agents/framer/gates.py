from __future__ import annotations

from math import hypot

from ...core.timebase import crop_window, focus_at
from ..gates import GateContext, bad, gate, ok, skip
from .impl import active_speaker, active_track, diarisation, dominant


@gate("subject_in_frame")
def subject_in_frame(c: GateContext):
    plan = c.plan_after
    total = inside = 0
    for clip in plan.clips:
        _provider, tracks = c.project.load_faces(clip.asset_id)
        d = diarisation(c.project, clip.asset_id)
        track = active_track(tracks, d, active_speaker(d, clip), clip.src_in_ms, clip.src_out_ms, c.rules) or dominant(tracks, clip.src_in_ms, clip.src_out_ms)
        if track is None:
            continue
        a = c.project.asset(clip.asset_id)
        aspect = plan.profile.width / plan.profile.height
        cw, ch = crop_window(a.width, a.height, aspect, clip.crop.zoom)
        for b in track.boxes:
            if not (clip.src_in_ms <= b.t_ms <= clip.src_out_ms):
                continue
            total += 1
            if clip.crop.mode == "blur_fit":
                inside += 1
                continue
            fx, fy = focus_at(clip.crop, b.t_ms)
            cx = max(0, min(a.width - cw, fx * a.width - cw / 2))
            cy = max(0, min(a.height - ch, fy * a.height - ch / 2))
            if cx <= b.x * a.width <= cx + cw and cy <= b.y * a.height <= cy + ch:
                inside += 1
    if total == 0:
        return skip("subject_in_frame", "no subject tracks: framing stayed centred")
    share = inside / total
    return ok("subject_in_frame", f"{share:.1%} of {total} samples") if share >= c.rules["min_subject_share"] else bad(
        "subject_in_frame", f"{share:.1%}", f">= {c.rules['min_subject_share']:.0%}")


@gate("framing_smooth")
def framing_smooth(c: GateContext):
    worst, worst_jerk = 0.0, 0.0
    for clip in c.plan_after.clips:
        keys = clip.crop.path
        if len(keys) < 2:
            continue
        prev = None
        for a, b in zip(keys, keys[1:]):
            dt = max(0.001, (b.t_ms - a.t_ms) / 1000)
            v = ((b.focus_x - a.focus_x) / dt, (b.focus_y - a.focus_y) / dt)
            worst = max(worst, hypot(*v))
            if prev is not None:
                worst_jerk = max(worst_jerk, hypot(v[0] - prev[0], v[1] - prev[1]) / dt)
            prev = v
    if worst == 0.0:
        return skip("framing_smooth", "no animated path")
    ok_pan = worst <= c.rules["max_pan_per_s"]
    ok_jerk = worst_jerk <= c.rules["max_jerk_per_s2"]
    detail = f"peak pan {worst:.2f}/s, jerk {worst_jerk:.1f}/s2"
    return ok("framing_smooth", detail) if ok_pan and ok_jerk else bad(
        "framing_smooth", detail, f"<= {c.rules['max_pan_per_s']}/s, <= {c.rules['max_jerk_per_s2']}/s2")


@gate("active_speaker_framed")
def active_speaker_framed(c: GateContext):
    """When one face track belongs to the clip's speaker, the crop must follow that track (not the biggest other face)."""
    clips, share_total = 0, 0.0
    for clip in c.plan_after.clips:
        d = diarisation(c.project, clip.asset_id)
        if d is None or not d.turns:
            continue
        _p, tracks = c.project.load_faces(clip.asset_id)
        track = active_track(tracks, d, active_speaker(d, clip), clip.src_in_ms, clip.src_out_ms, c.rules)
        if track is None:
            continue  # one voice, or both faces visible all the time: nothing to prove
        a = c.project.asset(clip.asset_id)
        aspect = c.plan_after.profile.width / c.plan_after.profile.height
        cw, ch = crop_window(a.width, a.height, aspect, clip.crop.zoom)
        total = inside = 0
        for b in track.boxes:
            if not (clip.src_in_ms <= b.t_ms <= clip.src_out_ms):
                continue
            total += 1
            fx, fy = focus_at(clip.crop, b.t_ms)
            cx = max(0, min(a.width - cw, fx * a.width - cw / 2))
            cy = max(0, min(a.height - ch, fy * a.height - ch / 2))
            inside += cx <= b.x * a.width <= cx + cw and cy <= b.y * a.height <= cy + ch
        if total:
            clips += 1
            share_total += inside / total
    if not clips:
        return skip("active_speaker_framed", "no clip where one face track could be tied to the speaker")
    share = share_total / clips
    return ok("active_speaker_framed", f"{share:.1%} of {clips} active-speaker clip(s)") if share >= c.rules["min_subject_share"] else bad(
        "active_speaker_framed", f"{share:.1%}", f">= {c.rules['min_subject_share']:.0%}")

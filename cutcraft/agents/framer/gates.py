from __future__ import annotations

from math import hypot

from ...core.timebase import crop_window, focus_at
from ..gates import GateContext, bad, gate, ok, skip
from .impl import _emphasis_events, active_speaker, active_track, diarisation, subject_track


def _axis_inside(lo_box: float, hi_box: float, lo_safe: float, hi_safe: float, tol: float = 1.0) -> bool:
    """Box inside the safe span; a subject larger than the safe span can only be kept centred in it."""
    if hi_box - lo_box > hi_safe - lo_safe:
        mid = (lo_box + hi_box) / 2
        return lo_safe - tol <= mid <= hi_safe + tol
    return lo_safe - tol <= lo_box and hi_box <= hi_safe + tol


def _inside_safe_area(clip, box, a, aspect: float, rules: dict, centroid_only: bool = False) -> bool:
    if clip.crop.mode == "blur_fit":
        return True
    cw, ch = crop_window(a.width, a.height, aspect, clip.crop.zoom)
    fx, fy = focus_at(clip.crop, box.t_ms)
    cx = max(0, min(a.width - cw, fx * a.width - cw / 2))
    cy = max(0, min(a.height - ch, fy * a.height - ch / 2))
    margin = float(rules.get("safe_margin", 0.04))
    sx, sy = cw * margin, ch * margin
    if centroid_only:  # motion-centroid fallback has no face geometry, only a point
        px, py = box.x * a.width, box.y * a.height
        return cx + sx - 1.0 <= px <= cx + cw - sx + 1.0 and cy + sy - 1.0 <= py <= cy + ch - sy + 1.0
    return (_axis_inside((box.x - box.w / 2) * a.width, (box.x + box.w / 2) * a.width, cx + sx, cx + cw - sx)
            and _axis_inside((box.y - box.h / 2) * a.height, (box.y + box.h / 2) * a.height, cy + sy, cy + ch - sy))


def _cuts(project, asset_id: str) -> list[int]:
    loader = getattr(project, "load_scenes", None)
    if loader is None:
        return []
    try:
        return sorted({int(s.start_ms) for s in loader() if s.asset_id == asset_id})
    except Exception:  # noqa: BLE001 - a stub project may not have scenes
        return []


@gate("subject_in_frame")
def subject_in_frame(c: GateContext):
    plan = c.plan_after
    total = inside = 0
    for clip in plan.clips:
        track, info = subject_track(c.project, clip, c.rules, plan.profile.width / plan.profile.height)
        if track is None:
            continue
        a = c.project.asset(clip.asset_id)
        aspect = plan.profile.width / plan.profile.height
        for b in track.boxes:
            if not (clip.src_in_ms <= b.t_ms <= clip.src_out_ms):
                continue
            total += 1
            if _inside_safe_area(clip, b, a, aspect, c.rules, centroid_only=info["provider"] == "motion"):
                inside += 1
    if total == 0:
        return skip("subject_in_frame", "no subject tracks: framing stayed centred")
    share = inside / total
    return ok("subject_in_frame", f"{share:.1%} of {total} samples in the safe area") if share >= c.rules["min_subject_share"] else bad(
        "subject_in_frame", f"{share:.1%} in safe area", f">= {c.rules['min_subject_share']:.0%}")


@gate("framing_smooth")
def framing_smooth(c: GateContext):
    worst, worst_jerk = 0.0, 0.0
    for clip in c.plan_after.clips:
        keys = clip.crop.path
        if len(keys) < 2:
            continue
        cuts = _cuts(c.project, clip.asset_id)
        prev = None
        for a, b in zip(keys, keys[1:]):
            if any(a.t_ms < cut <= b.t_ms for cut in cuts):
                prev = None  # the path resets across a scene cut: not a camera move
                continue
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
        provider, tracks = c.project.load_faces(clip.asset_id)
        track = active_track(tracks, d, active_speaker(d, clip), clip.src_in_ms, clip.src_out_ms, c.rules)
        if track is None:
            continue  # one voice, or both faces visible all the time: nothing to prove
        a = c.project.asset(clip.asset_id)
        aspect = c.plan_after.profile.width / c.plan_after.profile.height
        total = inside = 0
        for b in track.boxes:
            if not (clip.src_in_ms <= b.t_ms <= clip.src_out_ms):
                continue
            total += 1
            inside += int(_inside_safe_area(clip, b, a, aspect, c.rules, centroid_only=provider == "motion"))
        if total:
            clips += 1
            share_total += inside / total
    if not clips:
        return skip("active_speaker_framed", "no clip where one face track could be tied to the speaker")
    share = share_total / clips
    return ok("active_speaker_framed", f"{share:.1%} of {clips} active-speaker clip(s)") if share >= c.rules["min_subject_share"] else bad(
        "active_speaker_framed", f"{share:.1%}", f">= {c.rules['min_subject_share']:.0%}")


@gate("emphasis_punch_ins")
def emphasis_punch_ins(c: GateContext):
    """Every claimed emphasis punch-in is a real, zoomed clip over a measured emphasis span in the final plan."""
    claims = (getattr(c.output, "data", None) or {}).get("punch_ins") or []
    if not claims:
        return skip("emphasis_punch_ins", "no emphasis punch-in claimed")
    min_overlap = float(c.rules.get("emphasis_min_overlap", 0.5))
    by_id = {x.id: x for x in c.plan_after.clips}
    for claim in claims:
        cid = claim.get("clip_id")
        clip = by_id.get(cid)
        if clip is None:
            return bad("emphasis_punch_ins", f"claimed clip {cid} is missing", "clip present in plan")
        zoom = float(claim.get("zoom") or 0.0)
        if zoom <= 1.0 or abs(clip.crop.zoom - zoom) > 1e-6:
            return bad("emphasis_punch_ins", f"{cid} zoom {clip.crop.zoom} vs claimed {zoom}", "zoomed > 1.0 and matches claim")
        if (clip.src_in_ms, clip.src_out_ms) != (claim.get("src_in_ms"), claim.get("src_out_ms")):
            return bad("emphasis_punch_ins", f"{cid} {clip.src_in_ms}-{clip.src_out_ms} ms", "clip range matches claim")
        matched = False
        for es, ee in _emphasis_events(c.project, clip.asset_id):
            if ee <= es:
                continue
            ov = min(clip.src_out_ms, ee) - max(clip.src_in_ms, es)
            if ov >= min_overlap * (ee - es):
                matched = True
                break
        if not matched:
            return bad("emphasis_punch_ins", f"{cid} {clip.src_in_ms}-{clip.src_out_ms} ms",
                       f"overlaps >= {min_overlap:.0%} of a measured emphasis event")
    return ok("emphasis_punch_ins", f"{len(claims)} punch-in(s) on measured emphasis")

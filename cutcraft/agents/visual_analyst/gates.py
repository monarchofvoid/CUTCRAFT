from __future__ import annotations

from math import isfinite

from ..gates import GateContext, bad, gate, ok, skip


@gate("scene_index_ok")
def scene_index_ok(c: GateContext):
    slack, kf_total, kf_have = c.rules["contiguity_slack_ms"], 0, 0
    for aid in c.output.data["assets"]:
        a = c.project.asset(aid)
        sc = sorted((s for s in c.project.load_scenes() if s.asset_id == aid), key=lambda s: s.start_ms)
        if not sc:
            return bad("scene_index_ok", "0 shots", ">= 1", a.original_filename)
        if sc[0].start_ms > slack or abs(sc[-1].end_ms - a.duration_ms) > slack:
            return bad("scene_index_ok", f"covers {sc[0].start_ms}-{sc[-1].end_ms} ms", f"0-{a.duration_ms} ms", a.original_filename)
        if any(abs(b.start_ms - a_.end_ms) > slack for a_, b in zip(sc, sc[1:])):
            return bad("scene_index_ok", "gap between shots", "contiguous", a.original_filename)
        kf_total += len(sc)
        kf_have += sum(1 for s in sc if s.keyframe and (c.project.root / s.keyframe).exists())
    share = kf_have / max(1, kf_total)
    return ok("scene_index_ok", f"contiguous, {share:.0%} keyframes") if share >= c.rules["min_keyframe_share"] else bad("scene_index_ok", f"{share:.0%} keyframes", f">= {c.rules['min_keyframe_share']:.0%}")


@gate("face_index_ok")
def face_index_ok(c: GateContext):
    providers = c.output.data.get("providers") or {}
    if not providers or all(p == "none" for p in providers.values()):
        return skip("face_index_ok", "no face detector available")
    for aid in c.output.data.get("assets") or []:
        a = c.project.asset(aid)
        _provider, tracks = c.project.load_faces(aid)
        for t in tracks:
            ts = [b.t_ms for b in t.boxes]
            if any(b <= a_ for a_, b in zip(ts, ts[1:])):
                return bad("face_index_ok", "track times not increasing", "strictly increasing", t.track_id)
            if ts[-1] > a.duration_ms:
                return bad("face_index_ok", f"box at {ts[-1]} ms", f"<= {a.duration_ms} ms", t.track_id)
    return ok("face_index_ok", f"{len(providers)} asset(s) indexed")


@gate("shot_labels_assigned")
def shot_labels_assigned(c: GateContext):
    """A shot type is only labelable when a real face detector ran; the motion fallback is reported, not guessed."""
    face = c.output.data.get("providers") or {}
    total = labelled = 0
    for aid in c.output.data.get("assets") or []:
        if face.get(aid) != "yunet":
            continue
        _p, shots = c.project.load_shots(aid)
        total += len(shots)
        labelled += sum(1 for s in shots if s.shot_type != "unknown")
    if not total:
        return skip("shot_labels_assigned", "no face model: shot types cannot be told")
    share = labelled / total
    lim = c.rules["min_shot_label_share"]
    return ok("shot_labels_assigned", f"{labelled}/{total} shot(s) labelled ({share:.0%})", f">= {lim:.0%}") if share >= lim else bad(
        "shot_labels_assigned", f"{share:.0%}", f">= {lim:.0%}", "some shots have no type")


@gate("quality_scores_present")
def quality_scores_present(c: GateContext):
    checked = 0
    for aid in c.output.data.get("assets") or []:
        provider, shots = c.project.load_shots(aid)
        if provider == "none":
            continue
        for s in shots:
            checked += 1
            vals = (s.sharpness, s.exposure, s.motion, s.noise)
            if not all(isfinite(v) and v >= 0 for v in vals) or s.exposure > 1:
                return bad("quality_scores_present", f"shot {s.shot_id}: {vals}", "finite, >= 0, exposure 0..1")
    if not checked:
        return skip("quality_scores_present", "no measured shots")
    return ok("quality_scores_present", f"{checked} shot(s) scored")

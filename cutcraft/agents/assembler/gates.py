from __future__ import annotations

from ...core.timebase import clip_length_ms, layout
from ..gates import GateContext, bad, gate, ok, skip
from .impl import camera_of, group_for, wide_assets


@gate("multicam_synced")
def multicam_synced(c: GateContext):
    """Every angle used by this cut must be in a group whose audio correlation is strong enough to trust."""
    groups = c.project.load_multicam()
    used = {g.group_id: g for clip in c.plan_after.clips for g in [group_for(groups, clip.asset_id)] if g}
    if not used:
        return skip("multicam_synced", "no multicam group in this cut")
    cams = [cam for g in used.values() for cam in g.cameras if cam.asset_id != g.reference_asset_id]
    if not cams:
        return skip("multicam_synced", "only the reference camera is used")
    worst = min(cam.sync_confidence for cam in cams)
    return ok("multicam_synced", f"{len(cams)} angle(s), min confidence {worst:.2f}") if worst >= c.rules["min_sync_confidence"] else bad(
        "multicam_synced", f"min confidence {worst:.2f}", f">= {c.rules['min_sync_confidence']:.2f}")


@gate("angle_switches_on_turns")
def angle_switches_on_turns(c: GateContext):
    """An angle change must land within the latency budget of a measured speaker-turn boundary in the reference clock.
    Switches into or out of a wide reset camera are deliberate resets, not speaker switches."""
    groups = c.project.load_multicam()
    placed = layout(c.plan_after)
    wide = {cam.asset_id for g in groups for cam in g.cameras if cam.asset_id in wide_assets(c.project, g)}
    switches = [(b.clip, a.clip) for a, b in zip(placed, placed[1:]) if a.clip.asset_id != b.clip.asset_id and not ({a.clip.asset_id, b.clip.asset_id} & wide)]
    if not switches:
        return skip("angle_switches_on_turns", "no angle switch in this cut")
    errs: list[int] = []
    for clip, _prev in switches:
        g = group_for(groups, clip.asset_id)
        if g is None:
            continue  # a cut between unrelated sources, not a multicam switch
        cam = camera_of(g, clip.asset_id)
        at = clip.src_in_ms - (cam.start_ms if cam else 0)
        master = c.project.load_diarisation(g.reference_asset_id)
        bounds = [x for t in (master.turns if master else []) for x in (t.start_ms, t.end_ms)]
        if bounds:
            errs.append(min(abs(at - x) for x in bounds))
    if not errs:
        return skip("angle_switches_on_turns", "no speaker turns to measure against")
    worst = max(errs)
    return ok("angle_switches_on_turns", f"worst switch {worst} ms from a turn ({len(errs)} switch(es))") if worst <= c.rules["switch_tolerance_ms"] else bad(
        "angle_switches_on_turns", f"worst switch {worst} ms", f"<= {c.rules['switch_tolerance_ms']} ms")


@gate("min_shot_length")
def min_shot_length(c: GateContext):
    """Every multicam shot this run created or changed must be at least the configured minimum length."""
    groups = c.project.load_multicam()
    if not groups:
        return skip("min_shot_length", "no multicam group in this cut")
    grouped = {cam.asset_id for g in groups for cam in g.cameras}
    before = {x.id: x.model_dump() for x in (c.plan_before.clips if c.plan_before else [])}
    changed = [x for x in c.plan_after.clips if x.asset_id in grouped and before.get(x.id) != x.model_dump()]
    if not changed:
        return skip("min_shot_length", "no multicam shot changed")
    lim = c.rules["min_shot_ms"]
    short = [x.id for x in changed if clip_length_ms(x) < lim]
    return bad("min_shot_length", f"{len(short)} shot(s) under {lim} ms", f">= {lim} ms", ", ".join(short[:3])) if short else \
        ok("min_shot_length", f"{len(changed)} changed shot(s), shortest {min(clip_length_ms(x) for x in changed)} ms", f">= {lim} ms")

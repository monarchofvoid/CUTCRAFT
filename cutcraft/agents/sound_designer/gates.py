from __future__ import annotations

from ...core.timebase import plan_duration_ms
from ...media.beats import grid_problem, nearest_beat
from ...sfx import END_ALIGNED
from ..gates import GateContext, bad, gate, ok, skip


@gate("music_fits_duration")
def music_fits_duration(c: GateContext):
    """The bed covers the edit (looped when short) and fades out; placed music sections stay inside the timeline."""
    plan = c.plan_after
    au, total = plan.audio, plan_duration_ms(plan)
    problems: list[str] = []
    if au.music_asset_id:
        try:
            music = c.project.asset(au.music_asset_id)
        except KeyError:
            return bad("music_fits_duration", f"music asset {au.music_asset_id} is missing")
        if au.music_src_in_ms >= music.duration_ms:
            problems.append(f"bed starts at {au.music_src_in_ms} ms, past the {music.duration_ms} ms track")
        if au.fade_out_ms < c.rules["min_fade_out_ms"]:
            problems.append(f"bed fade-out is {au.fade_out_ms} ms")
    for x in plan.sounds:
        if x.kind != "music" or x.muted:
            continue
        if x.start_ms + x.duration_ms > total + 50 and not x.loop:
            problems.append(f"music {x.id} ends at {x.start_ms + x.duration_ms} ms, past the {total} ms edit")
        if x.fade_out_ms < c.rules["min_fade_out_ms"] and x.start_ms + x.duration_ms >= total - 50:
            problems.append(f"music {x.id} stops at the edit end without a fade")
    if not au.music_asset_id and not any(x.kind == "music" for x in plan.sounds):
        return skip("music_fits_duration", "no music bed")
    return ok("music_fits_duration", f"bed inside the source, fades out over {au.fade_out_ms} ms") if not problems else bad(
        "music_fits_duration", "; ".join(problems[:3]), "inside the source, faded end")


@gate("sfx_density_ok")
def sfx_density_ok(c: GateContext):
    """No more than one new sound start per the density window, and no more than the cap in total."""
    starts = sorted(x.start_ms for x in c.plan_after.sounds if x.kind == "sfx" and not x.muted)
    if not starts:
        return skip("sfx_density_ok", "no sound effects placed")
    gap = c.rules["sfx_min_gap_ms"]
    tight = [f"{b - a} ms between {a} and {b}" for a, b in zip(starts, starts[1:]) if b - a < gap]
    if tight:
        return bad("sfx_density_ok", tight[0], f">= {gap} ms between starts")
    if len(starts) > c.rules["sfx_max_count"]:
        return bad("sfx_density_ok", f"{len(starts)} sound effects", f"<= {c.rules['sfx_max_count']}")
    return ok("sfx_density_ok", f"{len(starts)} sound(s), closest pair {min((b - a for a, b in zip(starts, starts[1:])), default=gap)} ms apart")


@gate("license_ok")
def license_ok(c: GateContext):
    """Every placed sound is a user upload or a built-in synthesised effect: nothing is fetched, nothing is unlicensed."""
    from ...sfx import LIBRARY

    plan, problems = c.plan_after, []
    ids = [plan.audio.music_asset_id] + [x.asset_id for x in plan.sounds]
    for aid in [a for a in ids if a]:
        try:
            a = c.project.asset(aid)
        except KeyError:
            problems.append(f"{aid} is missing")
            continue
        if a.role not in ("music", "sfx"):
            problems.append(f"{a.original_filename} is a {a.role} asset")
        elif a.original_filename.startswith("sfx_") and a.original_filename[4:-4] not in LIBRARY:
            problems.append(f"{a.original_filename} is not from the built-in library")
    if not [a for a in ids if a]:
        return skip("license_ok", "no music or effects placed")
    return ok("license_ok", f"{len([a for a in ids if a])} built-in or user-supplied asset(s)") if not problems else bad("license_ok", "; ".join(problems[:3]))


@gate("beat_aligned_hits")
def beat_aligned_hits(c: GateContext):
    """Beat-synced hits against the measured grid of the bed (plan 7.11: <= 40 ms)."""
    plan = c.plan_after
    hits = [x for x in plan.sounds if x.kind == "sfx" and not x.muted]
    if not hits:
        return skip("beat_aligned_hits", "no sound effects placed")
    aid = plan.audio.music_asset_id or next((x.asset_id for x in plan.sounds if x.kind == "music"), None)
    g = c.project.load_beats(aid) if aid else None
    if not g or not g.beats_ms:
        return skip("beat_aligned_hits", "no measured beat grid")
    problem = grid_problem(g, c.project.asset(aid).duration_ms, c.rules)
    if problem:
        return skip("beat_aligned_hits", f"beat grid not trustworthy: {problem}")
    worst, worst_id = 0, ""
    for x in hits:
        a = c.project.asset(x.asset_id)
        at = x.start_ms + x.duration_ms if a.original_filename[4:-4] in END_ALIGNED else x.start_ms
        _b, delta = nearest_beat(g.beats_ms, at)
        if abs(delta) > worst:
            worst, worst_id = abs(delta), x.id
    return ok("beat_aligned_hits", f"worst {worst} ms over {len(hits)} hit(s)", f"<= {c.rules['beat_tolerance_ms']} ms") if worst <= c.rules["beat_tolerance_ms"] else bad(
        "beat_aligned_hits", f"{worst_id} is {worst} ms off the beat", f"<= {c.rules['beat_tolerance_ms']} ms")


@gate("sfx_no_speech_mask")
def sfx_no_speech_mask(c: GateContext):
    """SFX must not overlap with speech words from the transcript (SFX never masks speech)."""
    plan = c.plan_after
    sfx = [x for x in plan.sounds if x.kind == "sfx" and not x.muted]
    if not sfx:
        return skip("sfx_no_speech_mask", "no sound effects placed")
    # Gather all speech word spans from transcripts
    word_spans: list[tuple[int, int]] = []
    for asset_id, tr in (c.transcripts or {}).items():
        if tr is None or tr.is_placeholder or not tr.words:
            continue
        for w in tr.words:
            word_spans.append((w.start_ms, w.end_ms))
    if not word_spans:
        return skip("sfx_no_speech_mask", "no speech words in transcript")
    problems: list[str] = []
    for x in sfx:
        for ws, we in word_spans:
            if x.start_ms < we and ws < x.start_ms + x.duration_ms:
                problems.append(f"{x.id} overlaps speech at {ws}-{we} ms")
                break
    if problems:
        return bad("sfx_no_speech_mask", f"{len(problems)} SFX mask speech", "SFX never mask speech", "; ".join(problems[:3]))
    return ok("sfx_no_speech_mask", f"{len(sfx)} SFX never mask speech")


@gate("music_mood_match")
def music_mood_match(c: GateContext):
    """Music BPM matches the brief mood (punchy = fast, calm = slow, balanced = medium)."""
    plan = c.plan_after
    au = plan.audio
    if not au.music_asset_id:
        return skip("music_mood_match", "no music bed")
    aid = au.music_asset_id
    try:
        music = c.project.asset(aid)
    except KeyError:
        return bad("music_mood_match", f"music asset {aid} is missing")
    g = c.project.load_beats(aid)
    if not g or not g.beats_ms:
        return skip("music_mood_match", "no measured beat grid for music")
    # Estimate BPM from beat grid
    beats = g.beats_ms
    if len(beats) < 2:
        return skip("music_mood_match", "not enough beats to measure BPM")
    intervals = [beats[i + 1] - beats[i] for i in range(len(beats) - 1) if beats[i + 1] > beats[i]]
    if not intervals:
        return skip("music_mood_match", "no valid beat intervals")
    avg_interval = sum(intervals) / len(intervals)
    bpm = 60000.0 / avg_interval if avg_interval > 0 else 0
    # Brief style → expected BPM range
    style = (plan.brief.style or "balanced").lower() if plan.brief else "balanced"
    if style == "punchy":
        lo, hi = 100, 200
    elif style == "calm":
        lo, hi = 60, 100
    else:  # balanced
        lo, hi = 90, 140
    if bpm < lo:
        return bad("music_mood_match", f"BPM {bpm:.0f} too slow for {style} style", f">= {lo} BPM")
    if bpm > hi:
        return bad("music_mood_match", f"BPM {bpm:.0f} too fast for {style} style", f"<= {hi} BPM")
    return ok("music_mood_match", f"BPM {bpm:.0f} matches {style} style", f"{lo}-{hi} BPM")

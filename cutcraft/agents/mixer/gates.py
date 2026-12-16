from __future__ import annotations

from ..gates import GateContext, bad, gate, ok


@gate("loudness_target_in_range")
def loudness_target_in_range(c: GateContext):
    v, lo, hi = c.plan_after.audio.loudness_lufs, c.rules["lufs_min"], c.rules["lufs_max"]
    return ok("loudness_target_in_range", f"{v} LUFS", f"{lo}..{hi}") if lo <= v <= hi else bad("loudness_target_in_range", f"{v} LUFS", f"{lo}..{hi}")


@gate("music_asset_valid")
def music_asset_valid(c: GateContext):
    mid = c.plan_after.audio.music_asset_id
    if mid is None:
        return ok("music_asset_valid", "no music bed")
    a = c.assets.get(mid)
    return ok("music_asset_valid", a.original_filename) if a and a.role == "music" and a.has_audio else bad("music_asset_valid", "missing or not audio", "an audio asset")


@gate("ducking_when_music")
def ducking_when_music(c: GateContext):
    au = c.plan_after.audio
    if au.music_asset_id is None:
        return ok("ducking_when_music", "no music bed")
    return ok("ducking_when_music", "ducking on") if au.ducking else bad("ducking_when_music", "ducking off", "on", "music will compete with speech")


@gate("dialogue_priority")
def dialogue_priority(c: GateContext):
    au = c.plan_after.audio
    if au.music_asset_id is None:
        return ok("dialogue_priority", "no music bed")
    lim = c.rules["max_music_gain_db"]
    return ok("dialogue_priority", f"music {au.music_gain_db} dB", f"<= {lim} dB") if au.music_gain_db <= lim else bad("dialogue_priority", f"music {au.music_gain_db} dB", f"<= {lim} dB", "music too loud under dialogue")


@gate("correction_bounded")
def correction_bounded(c: GateContext):
    """Judges only what THIS task changed: a loudness target the user set earlier is theirs to keep; a correction we make must stay near the platform value."""
    v, ref = c.plan_after.audio.loudness_lufs, c.rules["platform_lufs"]
    if c.plan_before is not None and c.plan_before.audio.loudness_lufs == v:
        return ok("correction_bounded", "loudness target not changed by this task")
    lim = c.rules["max_correction_db"] + 0.01
    return ok("correction_bounded", f"{v - ref:+.1f} dB from the platform target", f"within +/-{c.rules['max_correction_db']} dB") if abs(v - ref) <= lim else bad("correction_bounded", f"{v - ref:+.1f} dB", f"within +/-{c.rules['max_correction_db']} dB", "loudness target pushed too far from the platform value")

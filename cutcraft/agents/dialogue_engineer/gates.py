from __future__ import annotations

from ...media.dialogue import measure_clip
from ..gates import GateContext, bad, gate, ok, skip

CLEANUP = {"dehiss", "dehum", "highpass"}  # steps that are expected to lower the noise floor


def _pairs(c: GateContext):
    """(before, after, before stats, after stats) for every clip of the graded plan that has audio."""
    before = {x.id: x for x in (c.plan_before.clips if c.plan_before else [])}
    out = []
    for a in (c.plan_after.clips if c.plan_after else []):
        b = before.get(a.id)
        if b is None:
            continue
        sb = measure_clip(c.project, b)
        if sb is None:
            continue
        sa = measure_clip(c.project, a, a.audio_chain, a.gain_db)
        if sa is not None:
            out.append((b, a, sb, sa))
    return out


@gate("noise_floor_improved")
def noise_floor_improved(c: GateContext):
    pairs = _pairs(c)
    if not pairs:
        return skip("noise_floor_improved", "no audio to measure")
    for _b, a, sb, sa in pairs:
        if set(a.audio_chain) & CLEANUP and sb["noise_floor_db"] > c.rules["clean_floor_db"]:
            if sa["noise_floor_db"] > sb["noise_floor_db"] - c.rules["min_improvement_db"]:
                return bad("noise_floor_improved", f"{a.id}: floor {sb['noise_floor_db']} -> {sa['noise_floor_db']} dB",
                           f">= {c.rules['min_improvement_db']} dB lower")
        elif sa["noise_floor_db"] > sb["noise_floor_db"] + c.rules["tolerance_db"]:
            return bad("noise_floor_improved", f"{a.id}: floor {sb['noise_floor_db']} -> {sa['noise_floor_db']} dB", "never worse than source")
    return ok("noise_floor_improved", f"{len(pairs)} clip(s) no worse; cleaned clips lower")


@gate("no_over_processing")
def no_over_processing(c: GateContext):
    pairs = _pairs(c)
    if not pairs:
        return skip("no_over_processing", "no audio to measure")
    for _b, a, sb, sa in pairs:
        if len(a.audio_chain) > c.rules["max_steps"]:
            return bad("no_over_processing", f"{a.id}: {len(a.audio_chain)} chain steps", f"<= {c.rules['max_steps']}")
        drop = sb["intelligibility_db"] - sa["intelligibility_db"]
        if drop > c.rules["max_intelligibility_drop_db"]:
            return bad("no_over_processing", f"{a.id}: intelligibility proxy {sb['intelligibility_db']} -> {sa['intelligibility_db']} dB",
                       f"drop <= {c.rules['max_intelligibility_drop_db']} dB")
        if sa["speech_db"] < sb["speech_db"] - c.rules["max_speech_drop_db"]:
            return bad("no_over_processing", f"{a.id}: speech level {sb['speech_db']} -> {sa['speech_db']} dB",
                       f"drop <= {c.rules['max_speech_drop_db']} dB")
    return ok("no_over_processing", f"{len(pairs)} clip(s) keep their intelligibility and level")


@gate("speaker_levels_matched")
def speaker_levels_matched(c: GateContext):
    pairs = _pairs(c)
    if len(pairs) < 2:
        return skip("speaker_levels_matched", "fewer than two clips with audio")
    levels = {a.id: sa["speech_db"] for _b, a, _sb, sa in pairs}
    spread = max(levels.values()) - min(levels.values())
    return ok("speaker_levels_matched", f"spread {spread:.1f} dB over {len(levels)} clip(s)") if spread <= c.rules["level_spread_db"] else bad(
        "speaker_levels_matched", f"spread {spread:.1f} dB", f"<= {c.rules['level_spread_db']} dB")


@gate("no_clipping_introduced")
def no_clipping_introduced(c: GateContext):
    pairs = _pairs(c)
    if not pairs:
        return skip("no_clipping_introduced", "no audio to measure")
    for _b, a, sb, sa in pairs:
        if sa["peak_db"] > c.rules["peak_ceiling_db"] and sa["peak_db"] > sb["peak_db"] + c.rules["tolerance_db"]:
            return bad("no_clipping_introduced", f"{a.id}: peak {sb['peak_db']} -> {sa['peak_db']} dBFS", f"<= {c.rules['peak_ceiling_db']} dBFS")
    return ok("no_clipping_introduced", f"{len(pairs)} clip(s) below the peak ceiling")


@gate("no_spectral_artefacts")
def no_spectral_artefacts(c: GateContext):
    """Detect musical noise / spectral artefacts introduced by aggressive denoising.
    Spectral flatness rising by more than the threshold indicates unnatural noise-like
    artefacts (e.g. from over-aggressive dereverb or denoise)."""
    pairs = _pairs(c)
    if not pairs:
        return skip("no_spectral_artefacts", "no audio to measure")
    tol = float(c.rules.get("spectral_flatness_delta", 0.15))
    for _b, a, sb, sa in pairs:
        if "deverb" not in a.audio_chain and "dehiss" not in a.audio_chain:
            continue
        delta = sa["spectral_flatness"] - sb["spectral_flatness"]
        if delta > tol:
            return bad("no_spectral_artefacts", f"{a.id}: spectral flatness {sb['spectral_flatness']:.3f} -> {sa['spectral_flatness']:.3f} (delta {delta:.3f})",
                       f"delta <= {tol}")
    return ok("no_spectral_artefacts", f"{len(pairs)} clip(s) spectrally clean (flatness delta <= {tol})")

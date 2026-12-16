from __future__ import annotations

from ...media.colour import apply_rgb, clip_colour, delta_e, effective, hue_sat
from ..gates import GateContext, bad, gate, ok, skip


@gate("shots_matched")
def shots_matched(c: GateContext):
    """Predicted adjacent-shot colour difference after the grade (full-frame means: loose by design)."""
    clips = c.plan_after.clips
    errs: list[float] = []
    for a, b in zip(clips, clips[1:]):
        ca, cb = clip_colour(c.project, a), clip_colour(c.project, b)
        if ca is None or cb is None:
            continue
        errs.append(delta_e(apply_rgb(ca[0], a.color), apply_rgb(cb[0], b.color)))
    if not errs:
        return skip("shots_matched", "no measured colour for adjacent clips")
    worst = max(errs)
    return ok("shots_matched", f"worst adjacent dE {worst:.1f} ({len(errs)} pair(s))") if worst <= c.rules["match_delta_e"] else bad(
        "shots_matched", f"worst dE {worst:.1f}", f"<= {c.rules['match_delta_e']:.1f}")


@gate("skin_tone_in_range")
def skin_tone_in_range(c: GateContext):
    """Skin hue/saturation after the grade, when a real face detector gave a skin sample."""
    h0, h1 = c.rules["skin_hue"]
    v0, v1 = c.rules["skin_value"]
    seen, bad_ones = 0, []
    for clip in c.plan_after.clips:
        st = clip_colour(c.project, clip)
        if st is None or st[3] is None:
            continue
        seen += 1
        h, s, v = hue_sat(apply_rgb(st[3], clip.color))
        if not (h0 <= h <= h1 and s <= c.rules["skin_sat_max"] and v0 <= v <= v1):
            bad_ones.append(f"{clip.id}: hue {h:.0f}, sat {s:.2f}, val {v:.2f}")
    if not seen:
        return skip("skin_tone_in_range", "no skin sample (no real face detector ran)")
    detail = "; ".join(bad_ones[:3])
    return ok("skin_tone_in_range", f"{seen} skin sample(s) in band") if not bad_ones else bad(
        "skin_tone_in_range", detail, f"hue {h0}-{h1}, sat <= {c.rules['skin_sat_max']}, value {v0}-{v1}")


@gate("exposure_in_range")
def exposure_in_range(c: GateContext):
    """Predicted mean luma of every graded clip stays away from crushed and blown."""
    vals: list[tuple[str, float]] = []
    for clip in c.plan_after.clips:
        st = clip_colour(c.project, clip)
        if st is None:
            continue
        rgb = apply_rgb(st[0], clip.color)
        vals.append((clip.id, 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]))
    if not vals:
        return skip("exposure_in_range", "no measured colour")
    outside = [f"{cid} at {luma:.2f}" for cid, luma in vals if not (c.rules["exposure_min"] <= luma <= c.rules["exposure_max"])]
    detail = f"{len(outside)} clip(s) outside {c.rules['exposure_min']:.2f}-{c.rules['exposure_max']:.2f}" + (": " + ", ".join(outside[:3]) if outside else "")
    return ok("exposure_in_range", f"{len(vals)} clip(s) inside the band") if not outside else bad("exposure_in_range", detail)


def _product_ref(task: dict) -> tuple[float, float, float] | None:
    """The reference swatch a grading directive may carry (0..1 sRGB); nothing parses one from prose yet."""
    for d in (task.get("objective") or {}).get("directives") or []:
        v = (d.get("params") or {}).get("product_rgb")
        if isinstance(v, (list, tuple)) and len(v) == 3 and all(isinstance(x, (int, float)) and 0.0 <= x <= 1.0 for x in v):
            return float(v[0]), float(v[1]), float(v[2])
    return None


@gate("product_color_preserved")
def product_color_preserved(c: GateContext):
    """The global grade's predicted shift of a declared product-colour reference (no masks: the whole shot is graded)."""
    ref = _product_ref(c.task)
    if ref is None:
        return skip("product_color_preserved", "no product colour reference given")
    worst, worst_id = 0.0, ""
    for clip in c.plan_after.clips:
        d = delta_e(ref, apply_rgb(ref, clip.color))
        if d > worst:
            worst, worst_id = d, clip.id
    limit = c.rules["product_delta_e"]
    return ok("product_color_preserved", f"reference moves at most dE {worst:.1f}") if worst <= limit else bad(
        "product_color_preserved", f"{worst_id} shifts the reference by dE {worst:.1f}", f"<= {limit:.1f}")


@gate("legal_range_ok")
def legal_range_ok(c: GateContext):
    """The effective grade (correction + look) stays inside the safe parameter ranges."""
    for clip in c.plan_after.clips:
        b, ct, s, t = effective(clip.color)
        if not (-0.3 <= b <= 0.3 and 0.5 <= ct <= 1.8 and 0.0 <= s <= 2.0 and -1.0 <= t <= 1.0):
            return bad("legal_range_ok", f"{clip.id}: brightness {b}, contrast {ct}, saturation {s}, temperature {t}")
    return ok("legal_range_ok", f"{len(c.plan_after.clips)} clip(s) within range")

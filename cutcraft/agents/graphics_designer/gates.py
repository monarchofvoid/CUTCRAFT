from __future__ import annotations

from ...core.schemas import BrandKit, Overlay
from ...media.colour import contrast_ratio, hex_rgb
from ..gates import GateContext, bad, gate, ok, skip
from .layout import background_rgb, effective_size, face_boxes, overlaps, zone


def _brand(c: GateContext) -> BrandKit:
    return c.project.brand() if c.project is not None else BrandKit()


def _added(c: GateContext) -> list[Overlay]:
    """Only overlays this task placed; the user's own overlays are not re-judged on every run."""
    before = {o.id for o in (c.plan_before.overlays if c.plan_before else [])}
    return [o for o in (c.plan_after.overlays if c.plan_after else []) if o.id not in before]


@gate("text_size_legible")
def text_size_legible(c: GateContext):
    added, brand = _added(c), _brand(c)
    if not added:
        return skip("text_size_legible", "no new overlay")
    for o in added:
        floor = c.rules["lower_third_min_px"] if o.kind == "lower_third" else c.rules["title_min_px"]
        size = effective_size(o, brand)
        if size < floor:
            return bad("text_size_legible", f"{o.kind} at {size} px", f">= {floor} px")
    return ok("text_size_legible", f"{len(added)} overlay(s) legible at 1080 px")


@gate("min_dwell_ms")
def min_dwell_ms(c: GateContext):
    added = _added(c)
    if not added:
        return skip("min_dwell_ms", "no new overlay")
    for o in added:
        need = max(c.rules["min_dwell_ms"], len(o.text.split()) * c.rules["ms_per_word"])
        have = o.end_ms - o.start_ms
        if have < need:
            return bad("min_dwell_ms", f"'{o.text}' on screen {have} ms", f">= {need} ms")
    return ok("min_dwell_ms", f"{len(added)} overlay(s) readable for their word count")


@gate("no_collision")
def no_collision(c: GateContext):
    added = _added(c)
    if not added:
        return skip("no_collision", "no new overlay")
    caption_zone = zone(c.plan_after.captions.position, c.rules, "caption_zones") if c.plan_after.captions.enabled else None
    boxes_scanned = 0
    for o in added:
        z = zone(o.position, c.rules)
        if caption_zone and overlaps(z, caption_zone):
            return bad("no_collision", f"{o.position} overlay sits in the {c.plan_after.captions.position} caption zone", "clear of captions",
                       "captions and graphics would overlap")
        boxes = face_boxes(c.project, c.plan_after, o.start_ms, o.end_ms)
        boxes_scanned += len(boxes)
        hit = [b for b in boxes if overlaps(z, (b.y - b.h / 2, b.y + b.h / 2))]
        if hit:
            return bad("no_collision", f"{o.position} overlay covers a subject at y={hit[0].y:.2f}", "no subject in the overlay zone")
    return ok("no_collision", f"{len(added)} overlay(s) clear; {boxes_scanned} subject box(es) checked")


@gate("contrast_ok")
def contrast_ok(c: GateContext):
    added, brand = _added(c), _brand(c)
    if not added:
        return skip("contrast_ok", "no new overlay")
    for o in added:
        bg = background_rgb(c.project, c.plan_after, o.start_ms, o.end_ms) if c.project is not None else None
        if bg is None:
            return skip("contrast_ok", "no measured colour behind the overlay")
        ratio = contrast_ratio(hex_rgb(o.color or brand.primary), bg)
        if ratio < c.rules["contrast_min"]:
            return bad("contrast_ok", f"{ratio:.1f}:1 on the measured shot", f">= {c.rules['contrast_min']}:1")
    return ok("contrast_ok", f"{len(added)} overlay(s) above the contrast floor")


@gate("brand_conformance")
def brand_conformance(c: GateContext):
    added, brand = _added(c), _brand(c)
    if not added:
        return skip("brand_conformance", "no new overlay")
    fonts, colours = {brand.font}, {brand.primary, brand.secondary, "#FFFFFF", "#000000"}
    for o in added:
        if (o.font or brand.font) not in fonts:
            return bad("brand_conformance", f"font '{o.font or brand.font}'", f"brand font '{brand.font}'")
        if (o.color or brand.primary) not in colours:
            return bad("brand_conformance", f"colour {o.color or brand.primary}", "brand primary/secondary or black/white")
    return ok("brand_conformance", f"font and colours follow '{brand.font}'")


@gate("safe_zones_all_aspects")
def safe_zones_all_aspects(c: GateContext):
    """Every added overlay must stay clear of the caption zone at all 3 aspect ratios (9:16, 1:1, 16:9)."""
    added = _added(c)
    if not added:
        return skip("safe_zones_all_aspects", "no new overlay")
    caption_pos = c.plan_after.captions.position if c.plan_after.captions.enabled else None
    for ratio, table in (("9:16", "caption_zones_9_16"), ("1:1", "caption_zones_1_1"), ("16:9", "caption_zones_16_9")):
        cz = zone(caption_pos, c.rules, table) if caption_pos else None
        for o in added:
            z = zone(o.position, c.rules, "overlay_zones")
            if cz and overlaps(z, cz):
                return bad("safe_zones_all_aspects",
                           f"{o.kind} at {o.position} collides with caption zone at {ratio}",
                           "clear of captions at all aspect ratios")
    return ok("safe_zones_all_aspects", f"{len(added)} overlay(s) clear of caption zones at 9:16, 1:1 and 16:9")

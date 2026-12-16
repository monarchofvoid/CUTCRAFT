"""Overlay placement shared by the graphics agent and its gates.

Zones are fractions of the output height. They are estimated from the ASS styles the renderer uses (title anchored
near 8 %, lower third near 68 %) plus the caption margins, not from a rendered pixel check - the agent and the gate
always agree, but the estimate ignores crop/zoom and the exact text height.
"""
from __future__ import annotations

from ...core.schemas import BrandKit, EditPlan, FaceBox, Overlay
from ...core.timebase import layout
from ...media.colour import clip_colour


def zone(position: str, rules: dict, table: str = "overlay_zones") -> tuple[float, float]:
    lo, hi = rules[table][position]
    return float(lo), float(hi)


def overlaps(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def effective_size(o: Overlay, brand: BrandKit) -> int:
    return o.size or (brand.lower_third_size if o.kind == "lower_third" else brand.title_size)


def face_boxes(project, plan: EditPlan, start_ms: int, end_ms: int) -> list[FaceBox]:
    """Subject boxes whose source time falls inside a timeline window (approximate: speed is applied, crop is not)."""
    boxes: list[FaceBox] = []
    for placed in layout(plan):
        if placed.tl_end_ms <= start_ms or placed.tl_start_ms >= end_ms:
            continue
        c = placed.clip
        a, b = max(start_ms, placed.tl_start_ms), min(end_ms, placed.tl_end_ms)
        s0 = c.src_in_ms + round((a - placed.tl_start_ms) * c.speed)
        s1 = c.src_in_ms + round((b - placed.tl_start_ms) * c.speed)
        try:
            _provider, tracks = project.load_faces(c.asset_id)
        except (KeyError, FileNotFoundError):
            continue
        boxes += [box for t in tracks for box in t.boxes if s0 <= box.t_ms <= s1]
    return boxes


def free_positions(project, plan: EditPlan, overlay_kind: str, start_ms: int, end_ms: int, rules: dict) -> list[str]:
    """The kind's usual positions, minus any that would sit on the captions or a measured face."""
    caption_zone = zone(plan.captions.position, rules, "caption_zones") if plan.captions.enabled else None
    boxes = face_boxes(project, plan, start_ms, end_ms) if project is not None else []
    out = []
    for pos in rules["positions"][overlay_kind]:
        z = zone(pos, rules)
        if caption_zone and overlaps(z, caption_zone):
            continue
        if any(overlaps(z, (b.y - b.h / 2, b.y + b.h / 2)) for b in boxes):
            continue
        out.append(pos)
    return out


def background_rgb(project, plan: EditPlan, start_ms: int, end_ms: int) -> tuple[float, float, float] | None:
    """Timeline-weighted measured colour behind a window, for the contrast decision."""
    if project is None:
        return None
    hits: list[tuple[tuple[float, float, float], int]] = []
    for placed in layout(plan):
        overlap = min(end_ms, placed.tl_end_ms) - max(start_ms, placed.tl_start_ms)
        if overlap <= 0:
            continue
        st = clip_colour(project, placed.clip)
        if st is not None:
            hits.append((st[0], overlap))
    if not hits:
        return None
    total = sum(w for _rgb, w in hits)
    return tuple(sum(rgb[k] * w for rgb, w in hits) / total for k in range(3))  # type: ignore[return-value]

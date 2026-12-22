"""Graphics Designer: brand-kit titles/lower thirds + template graphics (callouts, progress bars, logos, stickers, end cards).

Templates are driven by the brand kit. Each template defines default size, position, duration and animation
for its kind. The agent picks a position that avoids the caption zone and measured faces, and chooses a colour
that passes the contrast floor on the measured background. Real easing animation (linear/ease_in/ease_out/
ease_in_out/hold) is available via GraphicItem animation_ease; the ASS renderer still renders fade/pop.

All placement decisions are measured: no guessing at face or caption geometry.
"""
from __future__ import annotations

from ...core.schemas import BrandKit
from ...core.timebase import plan_duration_ms
from ...media.colour import contrast_ratio, hex_rgb
from ..base import Agent, AgentContext, AgentOutput
from .layout import background_rgb, free_positions


# ------------------------------------------------------------------------------------------------ templates
# Template defaults per kind: size (px, 0 = brand default), position, duration_ms, animation.
# Missing fields fall back to the brand kit or rules.yaml.
TEMPLATES: dict[str, dict] = {
    "title": {"kind": "title", "size": 0, "position": "top", "duration_ms": 3000, "animation": "fade"},
    "lower_third": {"kind": "lower_third", "size": 0, "position": "bottom", "duration_ms": 3000, "animation": "fade"},
    "callout": {"kind": "callout", "size": 64, "position": "top", "duration_ms": 2000, "animation": "pop"},
    "progress_bar": {"kind": "progress_bar", "size": 8, "position": "bottom", "duration_ms": 5000, "animation": "none"},
    "logo": {"kind": "logo", "size": 120, "position": "top", "duration_ms": 4000, "animation": "fade"},
    "sticker": {"kind": "sticker", "size": 100, "position": "center", "duration_ms": 2000, "animation": "pop"},
    "end_card": {"kind": "end_card", "size": 72, "position": "center", "duration_ms": 3000, "animation": "fade"},
}

# Safe zones per aspect ratio (fraction of output height). These are the zones the renderer uses for
# caption/overlay anchoring; graphics must never sit inside the caption zone or on a measured face.
SAFE_ZONES: dict[str, dict[str, tuple[float, float]]] = {
    "9:16": {"title": (0.08, 0.18), "lower_third": (0.78, 0.92), "center": (0.42, 0.58),
             "callout": (0.10, 0.20), "progress_bar": (0.94, 1.0), "logo": (0.02, 0.10),
             "sticker": (0.42, 0.58), "end_card": (0.42, 0.58)},
    "1:1": {"title": (0.10, 0.20), "lower_third": (0.80, 0.90), "center": (0.45, 0.55),
            "callout": (0.12, 0.22), "progress_bar": (0.94, 1.0), "logo": (0.02, 0.10),
            "sticker": (0.45, 0.55), "end_card": (0.45, 0.55)},
    "16:9": {"title": (0.08, 0.16), "lower_third": (0.80, 0.90), "center": (0.40, 0.60),
             "callout": (0.10, 0.18), "progress_bar": (0.94, 1.0), "logo": (0.02, 0.10),
             "sticker": (0.40, 0.60), "end_card": (0.40, 0.60)},
}


def _template(kind: str) -> dict:
    return dict(TEMPLATES.get(kind, TEMPLATES["title"]))


# ------------------------------------------------------------------------------------------------ brand / text helpers
def _brand(ctx: AgentContext) -> BrandKit:
    if ctx.toolbelt is not None:
        return BrandKit.model_validate(ctx.toolbelt.call("get_brand"))
    return ctx.project.brand()


def _text(params: dict, plan) -> str:
    return (str(params.get("text") or plan.title or "")).strip()[:120]


def _colour(brand: BrandKit, background: tuple[float, float, float] | None, rules: dict) -> str:
    """Brand primary, or the first brand/neutral colour that stays legible on the measured background."""
    if background is None:
        return brand.primary
    for c in (brand.primary, brand.secondary, "#FFFFFF", "#000000"):
        if contrast_ratio(hex_rgb(c), background) >= rules["contrast_min"]:
            return c
    return "#FFFFFF"  # nothing passes on this background: keep the neutral, the gate reports it


# ------------------------------------------------------------------------------------------------ agent
class GraphicsDesigner(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        o, out, R = ctx.objective, AgentOutput(), ctx.rules
        dirs = [d for d in (o.get("directives") or []) if d["change_type"] == "graphics.text"]
        if not dirs:
            out.decision_notes.append("no title or lower third requested")
            return out

        brand = _brand(ctx)
        total = plan_duration_ms(ctx.plan)
        existing = {(x.text, x.kind, x.start_ms) for x in ctx.plan.overlays}
        ops: list[dict] = []
        skipped = 0
        for i, d in enumerate(dirs[: R["max_overlays"]]):
            p = d.get("params") or {}
            text = _text(p, ctx.plan)
            if not text:
                skipped += 1
                continue
            kind = p.get("kind") or p.get("template") or "title"
            if kind not in TEMPLATES:
                kind = "title"
            tmpl = _template(kind)
            words = max(1, len(text.split()))
            dur = min(15_000, max(500, int(p.get("duration_ms") or max(R["min_dwell_ms"],
                                                           words * R["ms_per_word"] + R["dwell_pad_ms"]))))
            start = p.get("start_ms")
            if start is None:
                start = max(0, total - dur) if p.get("at") == "end" else R["default_start_ms"]
            start = max(0, min(int(start), max(0, total - 500)))
            end = min(start + dur, max(total, start + 500))

            size = int(p.get("size") or tmpl["size"] or
                       (brand.lower_third_size if kind == "lower_third" else brand.title_size))
            free = free_positions(ctx.project, ctx.plan, kind, start, end, R)
            pos = p.get("position") if p.get("position") in R["positions"][kind] else None
            pos = pos or (free[0] if free else tmpl["position"])
            bg = background_rgb(ctx.project, ctx.plan, start, end)
            animation = p.get("animation") if p.get("animation") in ("none", "fade", "pop") else tmpl["animation"]

            if (text, kind, start) in existing:
                continue
            existing.add((text, kind, start))
            ctx.progress("graphics", i / max(1, len(dirs)), f"placing {kind.replace('_', ' ')}")
            ops.append({"tool": "add_overlay", "params": {
                "text": text, "kind": kind, "start_ms": start, "duration_ms": dur, "position": pos,
                "size": size, "color": _colour(brand, bg, R), "font": brand.font,
                "animation": animation, "animation_ms": R["animation_ms"]}})

        out.ops = ops
        if ops:
            out.decision_notes.append(f"placed {len(ops)} overlay(s) from the brand kit ({brand.font})")
        elif not skipped:
            out.decision_notes.append("the requested overlay is already in the plan")
        if skipped:
            out.warnings.append(f"skipped {skipped} request(s): no text to place (set a project title or quote the words)")
        out.handoffs["renderer"] = "Overlays are in the plan (ASS)." if ops else "No graphics change."
        out.data = {"overlays": len(ops), "font": brand.font, "skipped": skipped,
                    "positions": [op["params"]["position"] for op in ops],
                    "templates": [op["params"]["kind"] for op in ops]}
        return out


AGENT = GraphicsDesigner
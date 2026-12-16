from __future__ import annotations

from ...core.schemas import BrandKit
from ...core.timebase import plan_duration_ms
from ...media.colour import contrast_ratio, hex_rgb
from ..base import Agent, AgentContext, AgentOutput
from .layout import background_rgb, free_positions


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
            kind = "lower_third" if p.get("kind") == "lower_third" else "title"
            words = max(1, len(text.split()))
            dur = min(15_000, max(500, int(p.get("duration_ms") or max(R["min_dwell_ms"], words * R["ms_per_word"] + R["dwell_pad_ms"]))))
            start = p.get("start_ms")
            if start is None:
                start = max(0, total - dur) if p.get("at") == "end" else R["default_start_ms"]
            start = max(0, min(int(start), max(0, total - 500)))
            end = min(start + dur, max(total, start + 500))

            size = int(p.get("size") or (brand.lower_third_size if kind == "lower_third" else brand.title_size))
            free = free_positions(ctx.project, ctx.plan, kind, start, end, R)
            pos = p.get("position") if p.get("position") in R["positions"][kind] else None
            pos = pos or (free[0] if free else R["positions"][kind][0])
            bg = background_rgb(ctx.project, ctx.plan, start, end)
            animation = p.get("animation") if p.get("animation") in ("none", "fade", "pop") else R["animation"]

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
                    "positions": [op["params"]["position"] for op in ops]}
        return out


AGENT = GraphicsDesigner

from __future__ import annotations

from ...core.schemas import ColorSpec
from ...media.colour import LOOKS, effective
from ..base import Agent, AgentContext, AgentOutput
from ..loop import tool_choice

LOOK_WORDS = {"cinematic": "cinematic", "teal and orange": "cinematic", "warm": "warm", "luxury": "luxury",
              "moody": "moody", "pastel": "pastel", "clean": "clean", "natural": "natural"}


def _stats(shots: list[dict], clip) -> tuple[tuple[float, float, float], float, float] | None:
    """Overlap-weighted measured colour of a clip from the tool's per-shot records."""
    hits = [(s, min(s["end_ms"], clip.src_out_ms) - max(s["start_ms"], clip.src_in_ms)) for s in shots
            if min(s["end_ms"], clip.src_out_ms) > max(s["start_ms"], clip.src_in_ms)]
    if not hits:
        return None
    total = sum(w for _s, w in hits)
    return (tuple(sum(s[k] * w for s, w in hits) / total for k in ("r", "g", "b")),  # type: ignore[return-value]
            sum(s["luma"] * w for s, w in hits) / total, sum(s["saturation"] * w for s, w in hits) / total)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def auto_correct(rgb, luma: float, sat: float, R: dict) -> dict:
    """Conservative correction toward a common neutral target; returns set_color fields (possibly empty)."""
    upd: dict = {}
    if abs(luma - R["target_luma"]) > R["target_tolerance"]:
        d = _clamp((R["target_luma"] - luma) * R["brightness_step"], -R["max_brightness_step"], R["max_brightness_step"])
        if abs(d) >= R["min_change"]:
            upd["exposure"] = round(d, 3)
    t = _clamp((rgb[2] - rgb[0]) * R["temperature_step"], -R["max_temperature_step"], R["max_temperature_step"])
    if abs(t) >= R["min_change"]:
        upd["temperature"] = round(t, 3)
    if sat < R["flat_saturation"]:
        upd["saturation"] = round(1 + R["saturation_step"], 3)
    elif sat > R["saturated_cap"]:
        upd["saturation"] = round(1 - R["saturation_step"] * 0.65, 3)
    return upd


class Colorist(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        o, out, R = ctx.objective, AgentOutput(), ctx.rules
        dirs = o.get("directives") or []
        scope = set(o.get("scope_clip_ids") or []) or {c.id for c in ctx.plan.clips}
        want_look = next((d["params"].get("look") for d in dirs if d["change_type"] == "color.look"), None)
        if want_look is None:  # a create run may ask for a look in the brief's own words
            low = ctx.plan.brief.text.lower()
            want_look = next((v for k, v in LOOK_WORDS.items() if k in low), None)
        if want_look not in LOOKS or want_look == "none":
            want_look = None
        adjust = next((d["params"] for d in dirs if d["change_type"] == "color.correct"), {})
        matching = any(d["change_type"] in ("color.match", "color.correct") for d in dirs) or not dirs

        cache: dict[str, list[dict]] = {}
        scopes: dict[str, dict] = {}
        seen: list[tuple] = []          # (index, clip, (rgb, luma, sat)) actually measured
        for i, c in enumerate(ctx.plan.clips):
            if c.id not in scope or c.locked:
                continue
            if c.asset_id not in cache:
                ctx.toolbelt.call("measure_colour", asset_id=c.asset_id)
                cache[c.asset_id] = ctx.toolbelt.call("get_colour", asset_id=c.asset_id)["shots"]
                sc = ctx.toolbelt.call("color_scopes", asset_id=c.asset_id)
                scopes[c.asset_id] = {"provider": sc.get("provider", "none"), "shots": len(sc.get("shots") or [])}
            st = _stats(cache[c.asset_id], c)
            if st is not None:
                seen.append((i, c, st))

        intensity = float(adjust.get("intensity", R["look_intensity"]))
        model_note = ""
        if want_look is None and seen:  # nobody asked for a look: the model may read one from the brief + measurements
            choice = tool_choice(ctx, {"brief": ctx.plan.brief.text, "directives": [d["change_type"] for d in dirs],
                                       "looks": sorted(LOOKS),
                                       "clips": [{"id": c.id, "asset_id": c.asset_id, "r": round(st[0][0], 3), "g": round(st[0][1], 3),
                                                  "b": round(st[0][2], 3), "luma": round(st[1], 3), "saturation": round(st[2], 3)}
                                                 for _i, c, st in seen]},
                                 'Choose a look only if the brief clearly implies one (tone, mood, setting). Return {"look": one of the given looks or "none", "intensity": 0..1, "note": str}. '
                                 "Every in-scope clip's measured colour is already in the state; a tool call is only worth it for another asset (tools take an asset_id).",
                                 notes=out.decision_notes, max_steps=0)  # all measurements are in the state: inspecting cost 71 s on llama3.1:8b and still decided nothing (docs/STATUS.md)
            look = choice.get("look")
            if isinstance(look, str) and look in LOOKS and look != "none":
                want_look = look
                try:
                    intensity = _clamp(float(choice.get("intensity", intensity)), 0.0, 1.0)
                except (TypeError, ValueError):
                    pass
                model_note = f"model chose look '{look}'" + (f": {str(choice.get('note'))[:120]}" if choice.get("note") else "")

        ops: list[dict] = []
        measured = corrected = 0
        for i, c, st in seen:
            measured += 1
            rgb, luma, sat = st
            upd = auto_correct(rgb, luma, sat, R) if matching else {}
            for k, v in adjust.items():
                if k in ("exposure", "contrast", "saturation", "temperature"):
                    upd[k] = _clamp(float(v), *((-0.5, 0.5) if k == "exposure" else (0.5, 1.8) if k == "contrast" else (0.0, 2.0) if k == "saturation" else (-1.0, 1.0)))
                elif k in ("lut", "lut_intensity"):
                    upd[k] = v
            if want_look:
                upd.update({"look": want_look, "intensity": intensity})
            upd = {k: v for k, v in upd.items() if getattr(c.color, k) != v}
            if not upd:
                continue
            ctx.progress("colouring", i / max(1, len(ctx.plan.clips)), f"grading clip {i + 1}")
            ColorSpec.model_validate({**c.color.model_dump(), **upd})  # the op re-validates; fail here, not mid-run
            ops.append({"tool": "set_color", "params": {"clip_id": c.id, **upd}})
            corrected += 1

        out.ops = ops
        if not measured:
            out.decision_notes.append("no measured colour in range: grading left as it was")
        elif corrected:
            bits = [f"graded {corrected} clip(s)"]
            if want_look:
                bits.append(f"look '{want_look}' at {intensity:.0%}")
            if model_note:
                bits.append(model_note)
            if matching:
                bits.append("matched toward a common neutral target")
            out.decision_notes.append("; ".join(bits))
        else:
            out.decision_notes.append("colour already within tolerance; no change needed")
        out.handoffs["renderer"] = "Colour grade is in the plan." if ops else "No colour change."
        out.data = {"clips": corrected, "measured": measured, "look": want_look, "matched": matching,
                    "intensity": intensity, "model_note": model_note, "scopes": scopes,
                    "grade": {c.id: effective(c.color) for c in ctx.plan.clips}}
        return out


AGENT = Colorist

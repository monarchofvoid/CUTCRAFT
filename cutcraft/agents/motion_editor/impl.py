from __future__ import annotations

from ...core.timebase import clip_length_ms
from ..base import Agent, AgentContext, AgentOutput


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


class MotionEditor(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        o, out, R = ctx.objective, AgentOutput(), ctx.rules
        dirs = o.get("directives") or []
        scope = set(o.get("scope_clip_ids") or []) or {c.id for c in ctx.plan.clips}
        ramp = next((d["params"] for d in dirs if d["change_type"] == "motion.ramp"), None)
        speed = next((d["params"] for d in dirs if d["change_type"] == "motion.speed"), None)

        ops: list[dict] = []
        ramps = changed = skipped = 0
        for i, c in enumerate(ctx.plan.clips):
            if c.id not in scope or c.locked:
                continue
            if ramp is not None:
                at = int(ramp.get("at_src_ms") or (c.src_in_ms + c.src_out_ms) // 2)
                a = _clamp(float(ramp.get("speed_a", 1.0)), R["min_speed"], R["max_speed"])
                b = _clamp(float(ramp.get("speed_b") or (R["slow_factor"] if ramp.get("action") == "slow" else R["fast_factor"])), R["min_speed"], R["max_speed"])
                if abs(a - b) < 1e-3 or not (c.src_in_ms + 200 <= at <= c.src_out_ms - 200):
                    skipped += 1
                    continue
                if (at - c.src_in_ms) / a < R["min_segment_ms"] or (c.src_out_ms - at) / b < R["min_segment_ms"]:
                    skipped += 1
                    continue
                ctx.progress("motion", i / max(1, len(ctx.plan.clips)), f"ramping clip {i + 1}")
                ops.append({"tool": "set_speed_ramp", "params": {"clip_id": c.id, "at_src_ms": at, "speed_a": a, "speed_b": b}})
                ramps += 1
            elif speed is not None:
                factor = speed.get("factor")
                want = _clamp(float(factor) if factor else (R["slow_factor"] if speed.get("action") == "slow" else R["fast_factor"]), R["min_speed"], R["max_speed"])
                if abs(want - c.speed) < 1e-3:
                    continue
                if clip_length_ms(c.model_copy(update={"speed": want})) < R["min_segment_ms"]:
                    skipped += 1
                    continue
                ctx.progress("motion", i / max(1, len(ctx.plan.clips)), f"changing speed of clip {i + 1}")
                ops.append({"tool": "set_speed", "params": {"clip_id": c.id, "speed": want}})
                changed += 1

        out.ops = ops
        if not dirs:
            out.decision_notes.append("no speed change requested: the cut carries the motion")
        elif ramps:
            out.decision_notes.append(f"stepped speed ramp on {ramps} clip(s)")
        elif changed:
            out.decision_notes.append(f"speed changed on {changed} clip(s)")
        else:
            out.decision_notes.append("no clip could take the requested speed without getting too short")
        if skipped:
            out.warnings.append(f"skipped {skipped} clip(s): the ramp/speed point was too close to an edge")
        out.handoffs["captioner"] = "Timing changed: re-time the captions." if ops else "No timing change."
        out.handoffs["mixer"] = "Re-check the mix." if ops else "No audio change."
        out.data = {"ramps": ramps, "speed_changes": changed, "skipped": skipped}
        return out


AGENT = MotionEditor

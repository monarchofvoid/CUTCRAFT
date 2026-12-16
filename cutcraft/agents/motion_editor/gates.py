from __future__ import annotations

import math

from ...core.timebase import clip_length_ms, plan_duration_ms
from ..gates import GateContext, bad, gate, ok, skip


@gate("speed_within_limits")
def speed_within_limits(c: GateContext):
    for clip in c.plan_after.clips:
        if not (c.rules["min_speed"] <= clip.speed <= c.rules["max_speed"]):
            return bad("speed_within_limits", f"{clip.id} at {clip.speed}x", f"{c.rules['min_speed']}-{c.rules['max_speed']}x")
        if clip_length_ms(clip) < 200:
            return bad("speed_within_limits", f"{clip.id} is only {clip_length_ms(clip)} ms", ">= 200 ms")
    return ok("speed_within_limits", f"{len(c.plan_after.clips)} clip(s) within range")


@gate("ramp_bounded")
def ramp_bounded(c: GateContext):
    """Every contiguous pair of halves from one source must keep its speed ratio and segment length sane."""
    clips, seen = c.plan_after.clips, 0
    for a, b in zip(clips, clips[1:]):
        if a.asset_id == b.asset_id and a.src_out_ms == b.src_in_ms and abs(a.speed - b.speed) > 1e-3:
            seen += 1
            ratio = max(a.speed, b.speed) / min(a.speed, b.speed)
            if ratio > c.rules["max_ramp_ratio"]:
                return bad("ramp_bounded", f"ratio {ratio:.2f}", f"<= {c.rules['max_ramp_ratio']}")
            if clip_length_ms(a) < c.rules["min_segment_ms"] or clip_length_ms(b) < c.rules["min_segment_ms"]:
                return bad("ramp_bounded", f"{clip_length_ms(a)}/{clip_length_ms(b)} ms", f">= {c.rules['min_segment_ms']} ms each")
    return ok("ramp_bounded", f"{seen} ramp(s) inside limits") if seen else skip("ramp_bounded", "no speed ramp in the plan")


@gate("transition_budget")
def transition_budget(c: GateContext):
    total = plan_duration_ms(c.plan_after)
    used = sum(1 for clip in c.plan_after.clips if clip.transition_in.kind != "cut" and clip.transition_in.duration_ms > 0)
    allowed = max(1, math.ceil(total / 30_000 * c.rules["transitions_per_30s"]))
    return ok("transition_budget", f"{used} non-cut transition(s) in {total / 1000:.0f}s") if used <= allowed else bad(
        "transition_budget", f"{used} non-cut transitions", f"<= {allowed}")

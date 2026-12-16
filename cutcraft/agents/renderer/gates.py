from __future__ import annotations

from ...core.timebase import plan_duration_ms
from ..gates import GateContext, bad, gate, ok, skip


@gate("output_probe_matches_profile")
def output_probe_matches_profile(c: GateContext):
    m, pr = c.output.data["manifest"], c.output.data["probe"]
    got = (pr["width"], pr["height"], pr["vcodec"], pr["acodec"])
    want = (m["width"], m["height"], "h264", "aac")
    fps_ok = abs(pr["fps"] - m["fps"]) < 0.6
    return ok("output_probe_matches_profile", f"{pr['width']}x{pr['height']} {pr['fps']:.0f}fps {pr['vcodec']}/{pr['acodec']}") if got == want and fps_ok else bad("output_probe_matches_profile", str(got), str(want))


@gate("duration_matches_plan")
def duration_matches_plan(c: GateContext):
    exp, got, tol = plan_duration_ms(c.plan_before), c.output.data["probe"]["duration_ms"], c.rules["duration_tolerance_ms"]
    return ok("duration_matches_plan", f"{got:.0f} ms vs {exp} ms", f"+/- {tol} ms") if abs(got - exp) <= tol else bad("duration_matches_plan", f"{got:.0f} ms vs {exp} ms", f"+/- {tol} ms")


@gate("av_sync_ok")
def av_sync_ok(c: GateContext):
    pr, tol = c.output.data["probe"], c.rules["av_sync_tolerance_ms"]
    d = abs(pr["v_duration_ms"] - pr["a_duration_ms"])
    return ok("av_sync_ok", f"{d:.0f} ms apart", f"<= {tol} ms") if d <= tol else bad("av_sync_ok", f"{d:.0f} ms apart", f"<= {tol} ms", "audio and video lengths differ")


@gate("deterministic_hash")
def deterministic_hash(c: GateContext):
    m = c.output.data["manifest"]
    prev = [r for r in c.project.renders() if r["kind"] == m["kind"] and r["render_id"] != m["render_id"] and r.get("plan_hash") == m["plan_hash"] and r.get("ffmpeg") == m["ffmpeg"]]
    if not prev:
        return skip("deterministic_hash", "first render of this plan (nothing to compare)")
    same = prev[0]["sha256"] == m["sha256"]
    return ok("deterministic_hash", "identical bytes to the previous render of this plan") if same else bad("deterministic_hash", "bytes differ", "identical", "same plan and FFmpeg produced a different file")


@gate("playback_complete")
def playback_complete(c: GateContext):
    d = c.output.data["decode"]
    return ok("playback_complete", "decodes end to end") if d["ok"] else bad("playback_complete", d["error"] or "decode error", "no errors")

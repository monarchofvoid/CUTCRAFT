from __future__ import annotations

from ...media.ffmpeg import ffprobe_json
from ..gates import GateContext, bad, gate, ok, skip


def _health(c: GateContext) -> dict:
    return c.output.data.get("health", {})


@gate("probe_complete")
def probe_complete(c: GateContext):
    miss = [h["name"] for h in _health(c).values() if not (h["probe"]["duration_ms"] > 0 and h["probe"]["width"] > 0 and h["probe"]["fps"] > 0 and h["probe"]["video_codec"])]
    return ok("probe_complete", f"{len(_health(c))} assets") if not miss else bad("probe_complete", f"{len(miss)} incomplete", "0", "missing facts for: " + ", ".join(miss))


@gate("proxy_ok")
def proxy_ok(c: GateContext):
    tol, worst = c.rules["proxy_tolerance_ms"], 0.0
    for aid in _health(c):
        a = c.project.asset(aid)
        if not a.proxy_path:
            return bad("proxy_ok", "missing", "present", f"no proxy for {a.original_filename}")
        d = float(ffprobe_json(c.project.resolve(a.proxy_path))["format"]["duration"]) * 1000
        worst = max(worst, abs(d - a.duration_ms))
    return ok("proxy_ok", f"{worst:.0f} ms off", f"<= {tol} ms") if worst <= tol else bad("proxy_ok", f"{worst:.0f} ms off", f"<= {tol} ms", "proxy length does not match the source")


@gate("integrity_ok")
def integrity_ok(c: GateContext):
    broken = [h["name"] for h in _health(c).values() if not h["integrity"]["ok"]]
    return ok("integrity_ok", "no decode errors") if not broken else bad("integrity_ok", f"{len(broken)} damaged", "0", "decode errors in: " + ", ".join(broken))


@gate("vfr_handled")
def vfr_handled(c: GateContext):
    vfr = [aid for aid, h in _health(c).items() if h["probe"]["vfr"]]
    if not vfr:
        return ok("vfr_handled", "no variable-frame-rate sources")
    for aid in vfr:  # the proxy must be constant frame rate so editing time == audio time
        v = next(s for s in ffprobe_json(c.project.resolve(c.project.asset(aid).proxy_path))["streams"] if s["codec_type"] == "video")
        if v.get("r_frame_rate") != v.get("avg_frame_rate"):
            return bad("vfr_handled", "proxy still variable", "constant", "proxy is not constant frame rate")
    return ok("vfr_handled", f"{len(vfr)} normalised")


@gate("orientation_ok")
def orientation_ok(c: GateContext):
    tol = c.rules["orientation_aspect_tolerance"]
    for aid in _health(c):
        a = c.project.asset(aid)
        if a.proxy_width and a.proxy_height and a.width and a.height:
            if abs(a.proxy_width / a.proxy_height - a.width / a.height) > tol * (a.width / a.height):
                return bad("orientation_ok", f"{a.proxy_width}x{a.proxy_height} vs {a.width}x{a.height}", f"within {tol:.0%}", "proxy orientation differs from the display size")
    return ok("orientation_ok", "proxy matches display orientation")


@gate("hdr_handled")
def hdr_handled(c: GateContext):
    hdr = [aid for aid, h in _health(c).items() if h["probe"].get("hdr")]
    if not hdr:
        return ok("hdr_handled", "no HDR sources")
    for aid in hdr:  # the proxy must be tone-mapped to BT.709 SDR, never left in PQ/HLG or 10-bit
        a = c.project.asset(aid)
        if not a.proxy_path:
            return bad("hdr_handled", "missing", "proxy present", f"no proxy for {a.original_filename}")
        v = next(s for s in ffprobe_json(c.project.resolve(a.proxy_path))["streams"] if s["codec_type"] == "video")
        got = (v.get("color_transfer"), v.get("color_primaries"), v.get("pix_fmt"))
        if got != ("bt709", "bt709", "yuv420p"):
            return bad("hdr_handled", "/".join(str(x) for x in got), "bt709/bt709/yuv420p", "HDR proxy is not tone-mapped to SDR")
    return ok("hdr_handled", f"{len(hdr)} HDR source(s) tone-mapped to SDR")

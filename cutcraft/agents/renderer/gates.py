from __future__ import annotations

import json
import math
from pathlib import Path

from ...core.store import read_json, sha256_file
from ...core.timebase import plan_duration_ms
from ...media.ffmpeg import ffprobe_json
from ...media.thumbnail import WEIGHTS
from ...render.timeline_export import (
    FORMATS, OMITTED, PROVIDER, frames_for_ms, parse_edl, parse_fcpxml, parse_otio, timeline_segments,
)
from ..gates import GateContext, bad, gate, ok, skip


@gate("thumbnail_cover_valid")
def thumbnail_cover_valid(c: GateContext):
    """The picked cover must match its cached report, the render's size and the best-scored candidate frame."""
    data = (c.output.data if getattr(c, "output", None) is not None else None) or {}
    cov = data.get("cover")
    if not isinstance(cov, dict):
        return skip("thumbnail_cover_valid", "no cover frame report")
    if cov.get("provider", "none") == "none":
        if cov.get("cover_path") or cov.get("samples"):
            return bad("thumbnail_cover_valid", "provider none but a cover/samples were reported", "no cover when provider is none")
        return skip("thumbnail_cover_valid", cov.get("error") or "no cover frame picked (undecodable render)")
    man = data.get("manifest") or {}
    rid = man.get("render_id")
    if not isinstance(rid, str) or not rid or cov.get("render_id") != rid:
        return bad("thumbnail_cover_valid", f"cover render id {cov.get('render_id')!r}", f"manifest render id {rid!r}")
    if cov.get("provider") != "rgb_frames":
        return bad("thumbnail_cover_valid", f"provider {cov.get('provider')!r}", "rgb_frames")
    if cov.get("error"):
        return bad("thumbnail_cover_valid", f"picker error {cov['error']!r}", "no error")
    width, height = man.get("width"), man.get("height")
    if isinstance(width, bool) or isinstance(height, bool) or not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        return bad("thumbnail_cover_valid", f"manifest size {width!r}x{height!r}", "positive integer size")
    if cov.get("width") != width or cov.get("height") != height:
        return bad("thumbnail_cover_valid", f"reported cover size {cov.get('width')}x{cov.get('height')}", f"{width}x{height}")
    expected_cover = (Path(str(man.get("path", ""))).parent / f"{rid}_cover.jpg").as_posix()
    report_rel = f"reports/cover_{rid}.json"
    if cov.get("cover_path") != expected_cover or cov.get("report_path") != report_rel:
        return bad("thumbnail_cover_valid", "cover/report path mismatch", f"{expected_cover} and {report_rel}")
    report = read_json(c.project.resolve(report_rel), None)
    if not isinstance(report, dict) or report != cov:
        return bad("thumbnail_cover_valid", "cached cover report differs from run data", report_rel)
    samples = cov.get("samples")
    if not isinstance(samples, list) or not samples:
        return bad("thumbnail_cover_valid", "no scored candidate frames", "at least one sample")
    prev_t = -1
    for i, s in enumerate(samples):
        if not isinstance(s, dict):
            return bad("thumbnail_cover_valid", f"sample {i} is not an object", "object")
        t = s.get("t_ms")
        if isinstance(t, bool) or not isinstance(t, int) or t < 0 or t <= prev_t:
            return bad("thumbnail_cover_valid", f"sample {i} time {t!r}", "strictly increasing integer ms")
        prev_t = t
        for key in WEIGHTS:
            v = s.get(key)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or not 0.0 <= float(v) <= 1.0:
                return bad("thumbnail_cover_valid", f"sample {i} {key} {v!r}", "finite number in 0..1")
        sc = s.get("score")
        if isinstance(sc, bool) or not isinstance(sc, (int, float)) or not math.isfinite(float(sc)) or not 0.0 <= float(sc) <= 1.0:
            return bad("thumbnail_cover_valid", f"sample {i} score {sc!r}", "finite number in 0..1")
        want = round(sum(WEIGHTS[k] * float(s[k]) for k in WEIGHTS), 4)
        if abs(float(sc) - want) > 2e-4:
            return bad("thumbnail_cover_valid", f"sample {i} score {sc} != weighted components {want}", "matching weighted score")
    best = max(range(len(samples)), key=lambda i: (float(samples[i]["score"]), -i))
    chosen = samples[best]
    if cov.get("chosen_index") != best or cov.get("chosen_t_ms") != chosen["t_ms"] or abs(float(cov.get("score", -1)) - float(chosen["score"])) > 1e-9:
        return bad("thumbnail_cover_valid", f"chosen frame index {cov.get('chosen_index')} at {cov.get('chosen_t_ms')} ms", f"best candidate {best} at {chosen['t_ms']} ms")
    path = c.project.resolve(expected_cover)
    if not path.is_file():
        return bad("thumbnail_cover_valid", "cover file missing", expected_cover)
    if cov.get("cover_sha256") != sha256_file(path):
        return bad("thumbnail_cover_valid", "cover file hash mismatch", cov.get("cover_sha256"))
    try:
        ci = ffprobe_json(path)
        cv = next(s for s in ci.get("streams", []) if s.get("codec_type") == "video")
    except Exception as e:  # noqa: BLE001 - an unreadable cover is a gate failure, not a crash
        return bad("thumbnail_cover_valid", f"cover unreadable: {type(e).__name__}", "JPEG matching the render size")
    if (int(cv.get("width", 0)), int(cv.get("height", 0))) != (width, height):
        return bad("thumbnail_cover_valid", f"cover is {cv.get('width')}x{cv.get('height')}", f"{width}x{height}")
    return ok("thumbnail_cover_valid", f"{len(samples)} sample(s), frame at {chosen['t_ms'] / 1000:.1f}s, score {float(chosen['score']):.2f}", f"{width}x{height} JPEG matching the best candidate")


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


@gate("timeline_export_valid")
def timeline_export_valid(c: GateContext):
    """The EDL/FCPXML/OTIO files must parse back to the report and the plan's flattened main story cut."""
    data = (c.output.data if getattr(c, "output", None) is not None else None) or {}
    exp = data.get("timeline_export")
    if not isinstance(exp, dict) or not exp:
        return skip("timeline_export_valid", "no timeline export report")
    if exp.get("provider", "none") == "none":
        if exp.get("segments") or exp.get("duration_ms") or not exp.get("error"):
            return bad("timeline_export_valid", f"provider none but segments/duration/error {exp.get('segments')!r}/{exp.get('duration_ms')!r}/{exp.get('error')!r}", "no segments, zero duration and an error")
        return skip("timeline_export_valid", exp["error"])
    if exp.get("provider") != PROVIDER:
        return bad("timeline_export_valid", f"provider {exp.get('provider')!r}", PROVIDER)
    if exp.get("error"):
        return bad("timeline_export_valid", f"export error {exp['error']!r}", "no error")
    man = data.get("manifest") or {}
    plan = c.plan_after or c.plan_before
    if plan is None:
        return bad("timeline_export_valid", "no plan to compare", "the exported plan")
    rid = man.get("render_id")
    if not isinstance(rid, str) or not rid or exp.get("render_id") != rid:
        return bad("timeline_export_valid", f"export render id {exp.get('render_id')!r}", f"manifest render id {rid!r}")
    if exp.get("plan_revision") != plan.revision or man.get("plan_revision") != plan.revision:
        return bad("timeline_export_valid", f"revision {exp.get('plan_revision')!r} vs render {man.get('plan_revision')!r} vs plan {plan.revision}", "the render's plan revision")
    if exp.get("project_id") != plan.project_id:
        return bad("timeline_export_valid", f"project id {exp.get('project_id')!r}", plan.project_id)
    for key in ("fps", "width", "height"):
        want = getattr(plan.profile, key)
        if exp.get(key) != want:
            return bad("timeline_export_valid", f"{key} {exp.get(key)!r}", str(want))
    want_segments, want_transitions = timeline_segments(plan)
    if not want_segments:
        return bad("timeline_export_valid", "plan has no clips", "at least one clip")
    if exp.get("segments") != want_segments or exp.get("transitions_flattened") != want_transitions:
        return bad("timeline_export_valid", "segments/transitions differ from the plan's flattened cut", "the plan's main story cut")
    if exp.get("omitted") != list(OMITTED):
        return bad("timeline_export_valid", f"omitted {exp.get('omitted')!r}", "the documented omissions")
    if exp.get("duration_ms") != want_segments[-1]["tl_end_ms"]:
        return bad("timeline_export_valid", f"duration {exp.get('duration_ms')!r}", f"{want_segments[-1]['tl_end_ms']} ms")
    parent = Path(str(man.get("path", ""))).parent
    for fmt in FORMATS:
        want = (parent / f"{rid}.{fmt}").as_posix()
        entry = (exp.get("formats") or {}).get(fmt)
        if not isinstance(entry, dict) or entry.get("path") != want:
            return bad("timeline_export_valid", f"{fmt} path {entry!r}", want)
        path = c.project.resolve(want)
        if not path.is_file():
            return bad("timeline_export_valid", f"{fmt} file missing", want)
        if entry.get("sha256") != sha256_file(path):
            return bad("timeline_export_valid", f"{fmt} file hash mismatch", entry.get("sha256"))
    report = read_json(c.project.resolve(f"reports/timeline_{rid}.json"), None)
    if not isinstance(report, dict) or report != exp:
        return bad("timeline_export_valid", "cached timeline report differs from run data", f"reports/timeline_{rid}.json")
    fps = plan.profile.fps
    try:
        edl = parse_edl(c.project.resolve(parent / f"{rid}.edl").read_text(encoding="utf-8"), fps)
        fcp = parse_fcpxml(c.project.resolve(parent / f"{rid}.fcpxml").read_text(encoding="utf-8"))
        otio = parse_otio(json.loads(c.project.resolve(parent / f"{rid}.otio").read_text(encoding="utf-8")))
    except Exception as e:  # noqa: BLE001 - an unparseable export is a gate failure, not a crash
        return bad("timeline_export_valid", f"export unreadable: {type(e).__name__}: {str(e)[:120]}", "parseable EDL/FCPXML/OTIO")
    if len(edl) != len(want_segments):
        return bad("timeline_export_valid", f"EDL has {len(edl)} events", f"{len(want_segments)} clips")
    for i, (e, s) in enumerate(zip(edl, want_segments)):
        if e["event"] != i + 1 or e["code"] != "C":
            return bad("timeline_export_valid", f"EDL event {i + 1} is {e['event']}/{e['code']}", "a cut in plan order")
        for key, ms in (("src_in", s["src_in_ms"]), ("src_out", s["src_out_ms"]), ("rec_in", s["tl_start_ms"]), ("rec_out", s["tl_end_ms"])):
            if e[key] != frames_for_ms(ms, fps):
                return bad("timeline_export_valid", f"EDL event {i + 1} {key} frame {e[key]}", f"frame {frames_for_ms(ms, fps)} ({ms} ms)")
    if fcp["duration_ms"] != exp["duration_ms"] or len(fcp["clips"]) != len(want_segments):
        return bad("timeline_export_valid", f"FCPXML duration/clips {fcp['duration_ms']}/{len(fcp['clips'])}", f"{exp['duration_ms']}/{len(want_segments)}")
    for i, (f, s) in enumerate(zip(fcp["clips"], want_segments)):
        want_src = s["source_ms"] if abs(float(s["speed"]) - 1.0) > 1e-9 else None
        if (f["offset_ms"], f["start_ms"], f["duration_ms"]) != (s["tl_start_ms"], s["src_in_ms"], s["tl_end_ms"] - s["tl_start_ms"]) or f["source_ms"] != want_src:
            return bad("timeline_export_valid", f"FCPXML clip {i + 1} {f!r}", "the report's timeline range")
    if len(otio) != len(want_segments):
        return bad("timeline_export_valid", f"OTIO has {len(otio)} clips", f"{len(want_segments)} clips")
    for i, (o, s) in enumerate(zip(otio, want_segments)):
        if (o["start_ms"], o["duration_ms"], o["tl_start_ms"], o["tl_end_ms"]) != (s["src_in_ms"], s["source_ms"], s["tl_start_ms"], s["tl_end_ms"]) or abs(float(o["speed"]) - float(s["speed"])) > 1e-9:
            return bad("timeline_export_valid", f"OTIO clip {i + 1} {o!r}", "the report's source range and speed")
    return ok("timeline_export_valid", f"{len(want_segments)} clips over {exp['duration_ms'] / 1000:.1f}s as EDL/FCPXML/OTIO", "files parse back to the flattened plan cut")

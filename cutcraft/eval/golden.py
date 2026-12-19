"""Golden-set runner (v0.5 R0.3): materialize -> deterministic project -> render -> metrics -> JSON report.

`synthetic` clips are generated on demand from `golden/manifest.json` with FFmpeg lavfi inputs; no binaries are checked in.
The offline planner is the default; pass a provider to record its calls (token cost/latency) per clip.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from ..brain.planner import generate_plan
from ..brain.providers.base import ModelProvider
from ..brain.providers.mock import MockProvider
from ..config import get_settings
from ..core.schemas import FaceBox, FaceTrack, Transcript, Word
from ..core.store import Project, Workspace, atomic_write_json, sha256_file
from ..core.timebase import layout, plan_duration_ms
from ..media import ingest
from ..media.ffmpeg import ffmpeg, ffprobe_json
from ..render.ffmpeg_renderer import render
from . import metrics as M

MANIFEST_SCHEMA = "golden-v1"
REPORT_SCHEMA = "golden-report-v1"
DEFAULT_MANIFEST = Path(__file__).resolve().parents[2] / "golden" / "manifest.json"
REQUIRED_SCENARIOS = {"talking_head", "podcast_two_person", "screen_voice", "vlog_broll", "music_led", "tutorial", "noisy", "hdr"}
REQUIRED_LANGS = {"en", "hi", "hinglish"}
REQUIRED_ASPECTS = {"9:16", "16:9"}
REQUIRED_THRESHOLDS = {
    "max_mid_word_cuts", "max_click_count", "max_av_sync_ms", "target_lufs", "loudness_tolerance_lu",
    "max_true_peak_dbtp", "min_face_in_frame_share", "max_longest_silence_ms", "max_undisguised_jump_cuts",
    "max_render_rtf", "max_llm_cost_usd_per_clip", "max_llm_latency_ms_per_call", "caption_min_font_px_at_1080_short_edge",
    "caption_max_cps", "caption_min_contrast_ratio", "caption_max_missing_glyphs",
}


def load_manifest(path: Path | None = None) -> dict:
    import json

    p = Path(path) if path else DEFAULT_MANIFEST
    d = json.loads(p.read_text(encoding="utf-8"))
    validate_manifest(d)
    return d


def validate_manifest(m: dict) -> None:
    """Strict fixture check: size/coverage, rights cleared, honest human-rating waiver, deterministic source specs."""
    if not isinstance(m, dict) or m.get("schema") != MANIFEST_SCHEMA:
        raise ValueError(f"manifest schema must be {MANIFEST_SCHEMA!r}")
    clips = m.get("clips")
    if not isinstance(clips, list) or not (30 <= len(clips) <= 50):
        raise ValueError("golden manifest must contain 30-50 clips")
    rights = m.get("rights") or {}
    if not (rights.get("cleared") is True and rights.get("licence") and rights.get("id")):
        raise ValueError("manifest rights must be documented and cleared")
    if rights.get("third_party_media") is not False:
        raise ValueError("golden set must declare third_party_media=False")
    ratings = m.get("ratings") or {}
    if ratings.get("status") != "waived" and not ratings.get("items"):
        raise ValueError("ratings must be present or explicitly waived with a reason")
    if ratings.get("status") == "waived" and not ratings.get("reason"):
        raise ValueError("waived ratings need a reason")
    refs = m.get("reference_edits") or {}
    if refs.get("status") not in ("waived", "none", "present", "partial"):
        raise ValueError("reference_edits needs a known status")
    if refs.get("status") != "present" and not refs.get("reason") and not refs.get("items"):
        raise ValueError("reference_edits must be present or explicitly waived/none with a reason")
    th = m.get("thresholds") or {}
    missing = REQUIRED_THRESHOLDS - set(th)
    if missing:
        raise ValueError(f"manifest thresholds missing: {sorted(missing)}")
    ids, seen_scen, seen_lang, seen_aspect = set(), set(), set(), set()
    hdr = noisy = 0
    for c in clips:
        cid = c.get("id")
        if not isinstance(cid, str) or not cid or cid in ids:
            raise ValueError(f"bad or duplicate clip id: {cid!r}")
        ids.add(cid)
        if c.get("rights") != rights.get("id"):
            raise ValueError(f"{cid}: rights reference does not match manifest rights id")
        src = c.get("source") or {}
        if src.get("kind") != "synthetic" or not src.get("generator") or not isinstance(src.get("seed"), int):
            raise ValueError(f"{cid}: synthetic source needs generator and integer seed")
        if not (src.get("width", 0) > 0 and src.get("height", 0) > 0 and src.get("duration_ms", 0) >= 2000 and src.get("fps", 0) > 0):
            raise ValueError(f"{cid}: bad source dimensions/duration/fps")
        if src.get("pattern") not in ("testsrc2", "testsrc", "smptehdbars", "rgbtestsrc"):
            raise ValueError(f"{cid}: unsupported pattern {src.get('pattern')!r}")
        tr = c.get("transcript") or {}
        lines = tr.get("lines")
        if not lines or not all(isinstance(x.get("text"), str) and x["text"].strip() for x in lines):
            raise ValueError(f"{cid}: transcript needs non-empty lines")
        if c.get("language") not in REQUIRED_LANGS or c.get("aspect") not in REQUIRED_ASPECTS:
            raise ValueError(f"{cid}: unsupported language/aspect")
        if not isinstance(c.get("brief"), dict) or not c.get("expected"):
            raise ValueError(f"{cid}: brief and expected are required")
        seen_scen.add(c.get("scenario"))
        seen_lang.add(c.get("language"))
        seen_aspect.add(c.get("aspect"))
        hdr += int(bool(src.get("hdr")))
        noisy += int(c.get("scenario") == "noisy" or src.get("audio") == "speech_noise")
    if not REQUIRED_SCENARIOS <= seen_scen:
        raise ValueError(f"manifest missing scenarios: {sorted(REQUIRED_SCENARIOS - seen_scen)}")
    if seen_lang != REQUIRED_LANGS or seen_aspect != REQUIRED_ASPECTS:
        raise ValueError("manifest must cover English/Hindi/Hinglish and 9:16/16:9")
    if hdr < 3 or noisy < 3:
        raise ValueError("manifest needs at least 3 HDR and 3 noisy clips")


def build_transcript(clip: dict, asset_id: str) -> Transcript:
    """Deterministic word timings from the manifest's authored lines (same input -> identical timings).

    Speech sits inside 5%-ish margins so candidates fit the planner's target-based max; word durations are
    proportional to length so captions stay under the reading-speed cap.
    """
    total = int(clip["source"]["duration_ms"])
    lines = clip["transcript"]["lines"]
    nlines = max(1, sum(1 for line in lines if line["text"].split()))
    margin = max(120, int(math.ceil(0.05 * total)) + 1)  # word span <= 0.9 * duration - a little, the candidate cap
    gap = 220
    lines = [line for line in lines if line["text"].split()]
    speech = max(1, total - 2 * margin - gap * max(0, nlines - 1))
    weights = [(len(line["text"].split()), sum(len(tok) + 1 for tok in line["text"].split())) for line in lines]
    total_w = max(1, sum(w for _n, w in weights))
    ms_per_w = speech / total_w
    words: list[Word] = []
    t = float(margin)
    for line, (n, wsum) in zip(lines, weights):
        toks = line["text"].split()
        line_start = round(t)
        line_len = max(1, round(wsum * ms_per_w))
        acc = 0.0
        for tok in toks:
            s = line_start + round(line_len * acc / wsum)
            acc += len(tok) + 1
            e = line_start + round(line_len * min(acc, wsum) / wsum)
            if e <= s:
                e = s + 1
            if s < total:
                words.append(Word(text=tok, start_ms=s, end_ms=min(e, total), prob=0.99, speaker=line.get("speaker")))
        t = line_start + line_len + gap
    return Transcript(asset_id=asset_id, language=str(clip["transcript"].get("language", "en")),
                      model="synthetic-golden-v1", is_placeholder=False, words=words)


def _audio_expr(transcript: Transcript) -> str:
    """Active during each spoken line's word span (tone bursts aligned to the authored sentence slots)."""
    if not transcript.words:
        return "0"
    spans: list[list[int]] = []
    for w in transcript.words:
        if spans and w.start_ms <= spans[-1][1] + 450:
            spans[-1][1] = max(spans[-1][1], w.end_ms)
        else:
            spans.append([w.start_ms, w.end_ms])
    return "+".join(f"between(t,{a / 1000:.3f},{b / 1000:.3f})" for a, b in spans) or "0"


def materialize_clip(clip: dict, out_dir: Path) -> Path:
    """Render one clip's synthetic source deterministically via FFmpeg lavfi argument arrays."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    src = clip["source"]
    w, h, dur_ms, fps = int(src["width"]), int(src["height"]), int(src["duration_ms"]), int(src["fps"])
    dur = dur_ms / 1000.0
    seed = int(src["seed"])
    is_hdr = bool(src.get("hdr"))
    pattern = str(src.get("pattern", "testsrc2"))
    out = out_dir / f"{clip['id']}.mp4"
    tr = build_transcript(clip, "asset")
    expr = _audio_expr(tr)
    audio = src.get("audio", "speech_like")
    inputs = [
        "-f", "lavfi", "-i", f"{pattern}=size={w}x{h}:rate={fps}:duration={dur:.3f}",
        "-f", "lavfi", "-i", f"sine=f=220:sample_rate=48000:duration={dur:.3f}",
    ]
    chains = [f"[1:a]volume='if(gt({expr},0),0.30+0.12*sin(2*PI*3*t),0)':eval=frame[speech]"]
    mix = ["[speech]"]
    n_in = 2
    if audio == "speech_noise":
        noise_db = float(src.get("noise_db") or -12.0)
        inputs += ["-f", "lavfi", "-i", f"anoisesrc=color=white:amplitude=1:sample_rate=48000:duration={dur:.3f}:seed={seed % 2_000_000_000}"]
        chains.append(f"[{n_in}:a]volume={10 ** (noise_db / 20):.4f}[noise]")
        mix.append("[noise]")
        n_in += 1
    elif audio == "music_led":
        inputs += ["-f", "lavfi", "-i", f"sine=f=110:sample_rate=48000:duration={dur:.3f}"]
        chains.append(f"[{n_in}:a]volume='0.10+0.05*lt(mod(t,0.5),0.12)':eval=frame[bed]")
        mix.append("[bed]")
        n_in += 1
    if len(mix) > 1:
        chains.append("".join(mix) + f"amix=inputs={len(mix)}:duration=first:normalize=0[aout]")
    else:
        chains.append("[speech]anull[aout]")
    vmap = "0:v"
    if is_hdr:
        # apply the 10-bit conversion in filter_complex so the stream keeps HLG/BT.2020 tags below
        chains.insert(0, f"[0:v]format=yuv420p10le[vout]")
        vmap = "[vout]"
    args = ["-y", "-v", "error", *inputs, "-filter_complex", ";".join(chains), "-map", vmap, "-map", "[aout]",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-pix_fmt", "yuv420p10le" if is_hdr else "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2"]
    if is_hdr:
        args += ["-x264-params", "colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc",
                 "-color_primaries", "bt2020", "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc"]
    args += ["-threads", "1", "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact",
             "-map_metadata", "-1", "-t", f"{dur:.3f}", str(out)]
    ffmpeg(args)
    return out


def write_sidecars(project: Project, asset_id: str, clip: dict, transcript: Transcript) -> None:
    """Persist deterministic transcript and synthetic face tracks so metrics are measurable offline."""
    atomic_write_json(project.analysis_path(f"transcript_{asset_id}.json"), transcript.model_dump())
    subj = (clip.get("source") or {}).get("subject")
    if not subj:
        return
    dur = int(clip["source"]["duration_ms"])
    drift = float(subj.get("drift") or 0.0)
    boxes = []
    for t in range(0, dur, 400):
        x = max(0.02, min(0.98, float(subj.get("x", 0.5)) + drift * math.sin(2 * math.pi * t / 3200.0)))
        y = max(0.02, min(0.98, float(subj.get("y", 0.4)) + drift * 0.5 * math.sin(2 * math.pi * t / 4100.0)))
        boxes.append(FaceBox(t_ms=t, x=round(x, 4), y=round(y, 4), w=float(subj.get("w", 0.2)),
                             h=float(subj.get("h", 0.26)), score=0.99))
    track = FaceTrack(track_id="synthetic-face-1", asset_id=asset_id, boxes=boxes)
    atomic_write_json(project.analysis_path(f"faces_{asset_id}.json"),
                      {"provider": "synthetic-golden-v1", "tracks": [track.model_dump()]})


def _check(checks: list[dict], name: str, value: Any, limit: Any, ok: bool | None, detail: str = "") -> None:
    status = "skipped" if ok is None else ("passed" if ok else "failed")
    checks.append({"name": name, "value": value, "limit": limit, "status": status, "detail": detail})


def evaluate_clip(project: Project, plan, render_manifest: dict, clip: dict, thresholds: dict,
                  llm_calls: list[dict]) -> tuple[list[dict], dict]:
    """Collect every R0.3 metric for one rendered golden clip and check it against manifest thresholds."""
    transcripts = project.transcripts()
    render_path = project.resolve(render_manifest["path"])
    placed = layout(plan) if not hasattr(plan, "tracks") else []
    cut_times = [p.tl_end_ms for p in placed[:-1]]
    dur_ms = plan_duration_ms(plan)
    metrics = {
        "mid_word_cuts": M.mid_word_cuts(plan, transcripts),
        "click_detector": M.click_detector(render_path, cut_times),
        "av_sync": M.av_sync_error_ms(render_path),
        "loudness": M.loudness_metrics(render_path, float(thresholds["target_lufs"]),
                                       float(thresholds["loudness_tolerance_lu"]), float(thresholds["max_true_peak_dbtp"])),
        "captions": M.caption_metrics(plan, transcripts, out_w=render_manifest.get("width"), out_h=render_manifest.get("height")),
        "face_in_frame": M.face_in_frame_share(project, plan),
        "jump_cuts": M.jump_cut_rate(plan, duration_ms=dur_ms),
        "longest_silence": M.longest_silence_ms(plan, transcripts, duration_ms=dur_ms),
        "render_time": M.render_time_metrics(render_manifest),
        "llm_usage": M.llm_usage_metrics(llm_calls),
        "tuning_effort": M.tuning_effort(project),
    }
    checks: list[dict] = []
    exp = clip.get("expected") or {}
    mwc = metrics["mid_word_cuts"]["count"]
    _check(checks, "mid_word_cuts", mwc, exp.get("max_mid_word_cuts", thresholds["max_mid_word_cuts"]),
           mwc <= int(exp.get("max_mid_word_cuts", thresholds["max_mid_word_cuts"])))
    clicks = metrics["click_detector"]["clicks"]
    _check(checks, "click_detector", clicks, exp.get("max_click_count", thresholds["max_click_count"]),
           clicks <= int(exp.get("max_click_count", thresholds["max_click_count"])))
    sync = metrics["av_sync"]["error_ms"]
    _check(checks, "av_sync", sync, exp.get("max_av_sync_ms", thresholds["max_av_sync_ms"]),
           sync <= int(exp.get("max_av_sync_ms", thresholds["max_av_sync_ms"])))
    loud = metrics["loudness"]
    _check(checks, "loudness", loud["lufs"], f"{loud['target_lufs']} +/- {thresholds['loudness_tolerance_lu']} LU", loud["loudness_ok"])
    _check(checks, "true_peak", loud["true_peak"], f"<= {loud['max_true_peak']} dBTP", loud["true_peak_ok"])
    face = metrics["face_in_frame"]
    if exp.get("min_face_in_frame_share") is None:
        _check(checks, "face_in_frame", face["share"], None, None, "no face expected")
    else:
        _check(checks, "face_in_frame", face["share"], exp["min_face_in_frame_share"], bool(face["share"] is not None and face["share"] >= float(exp["min_face_in_frame_share"])))
    jc = metrics["jump_cuts"]["undisguised"]
    _check(checks, "jump_cuts", jc, exp.get("max_undisguised_jump_cuts", thresholds["max_undisguised_jump_cuts"]),
           jc <= int(exp.get("max_undisguised_jump_cuts", thresholds["max_undisguised_jump_cuts"])))
    sil = metrics["longest_silence"]["longest_silence_ms"]
    _check(checks, "longest_silence", sil, exp.get("max_longest_silence_ms", thresholds["max_longest_silence_ms"]),
           sil <= int(exp.get("max_longest_silence_ms", thresholds["max_longest_silence_ms"])))
    rtf = metrics["render_time"]["rtf"]
    _check(checks, "render_time_rtf", rtf, thresholds["max_render_rtf"], rtf is not None and rtf <= float(thresholds["max_render_rtf"]))
    llm = metrics["llm_usage"]
    _check(checks, "llm_cost_usd", llm["cost_usd"], thresholds["max_llm_cost_usd_per_clip"],
           llm["cost_usd"] <= float(thresholds["max_llm_cost_usd_per_clip"]))
    _check(checks, "llm_latency_ms", llm["max_latency_ms"], thresholds["max_llm_latency_ms_per_call"],
           llm["max_latency_ms"] <= float(thresholds["max_llm_latency_ms_per_call"]))
    caps = metrics["captions"]
    if not caps["enabled"]:
        _check(checks, "captions", None, None, None, "captions off")
    else:
        fmin = caps["min_font_px_at_1080"]
        _check(checks, "caption_font_px_at_1080", fmin, thresholds["caption_min_font_px_at_1080_short_edge"],
               fmin is not None and fmin >= float(thresholds["caption_min_font_px_at_1080_short_edge"]))
        _check(checks, "caption_safe_zone", caps["safe_zone_violations"], 0, caps["safe_zone_violations"] == 0)
        _check(checks, "caption_cps", caps["max_cps"], thresholds["caption_max_cps"], caps["max_cps"] <= float(thresholds["caption_max_cps"]))
        cr = caps["min_contrast_ratio"]
        _check(checks, "caption_contrast", cr, thresholds["caption_min_contrast_ratio"],
               cr is not None and cr >= float(thresholds["caption_min_contrast_ratio"]))
        _check(checks, "caption_missing_glyphs", caps["missing_glyph_count"], thresholds["caption_max_missing_glyphs"],
               caps["missing_glyph_count"] <= int(thresholds["caption_max_missing_glyphs"]),
               " ".join(f"U+{ord(ch):04X}" for ch in caps["missing_chars"]))
    return checks, metrics


def run_golden(manifest_path: Path | None = None, *, out: Path | None = None, ids: list[str] | None = None,
               limit: int | None = None, kind: str = "preview", home: Path | None = None,
               provider: ModelProvider | None = None) -> dict:
    """Run the golden suite, write the machine-readable report when `out` is given, and return it."""
    manifest = load_manifest(manifest_path)
    clips = manifest["clips"]
    if ids:
        wanted = set(ids)
        unknown = wanted - {c["id"] for c in clips}
        if unknown:
            raise ValueError(f"unknown golden clip id(s): {sorted(unknown)}")
        clips = [c for c in clips if c["id"] in wanted]
    if limit is not None:
        clips = clips[:max(0, int(limit))]
    ws_root = Path(home) if home is not None else get_settings().home
    ws = Workspace(ws_root)
    media_dir = ws_root / "golden_media"
    thresholds = manifest["thresholds"]
    prov = provider or MockProvider()
    results = []
    for clip in clips:
        cid = clip["id"]
        entry: dict[str, Any] = {"id": cid, "title": clip.get("title", cid), "scenario": clip.get("scenario"),
                                 "language": clip.get("language"), "aspect": clip.get("aspect")}
        try:
            src = materialize_clip(clip, media_dir)
            project = ws.create(f"Golden {cid}")
            asset = ingest.ingest_file(project, src, src.name, move=False)
            write_sidecars(project, asset.asset_id, clip, build_transcript(clip, asset.asset_id))
            brief = clip["brief"]
            text = str(brief.get("text") or clip.get("title") or cid)
            if brief.get("captions") is False:
                text += " no captions"
            if brief.get("music") is False:
                text += " no music"
            calls = getattr(prov, "calls", None)
            before = len(calls) if isinstance(calls, list) else 0
            plan = generate_plan(project, text, prov, target_duration_s=int(brief.get("target_duration_s") or 30),
                                 aspect=brief.get("aspect"), progress=lambda *_: None)
            after = len(calls) if isinstance(calls, list) else 0
            clip_calls = calls[before:after] if isinstance(calls, list) else []
            rm = render(project, plan, kind)
            checks, metrics = evaluate_clip(project, plan, rm, clip, thresholds, clip_calls)
            status = "failed" if any(c["status"] == "failed" for c in checks) else "passed"
            entry.update({"status": status, "project_id": project.id, "render": {
                "kind": rm.get("kind"), "path": rm.get("path"), "seconds_to_render": rm.get("seconds_to_render"),
                "width": rm.get("width"), "height": rm.get("height"), "sha256": rm.get("sha256")},
                "metrics": metrics, "checks": checks})
        except Exception as e:  # noqa: BLE001 - one broken clip must not hide the rest of the suite
            entry.update({"status": "error", "error": f"{type(e).__name__}: {str(e)[:400]}", "checks": [], "metrics": {}})
        results.append(entry)
    passed = sum(1 for r in results if r["status"] == "passed")
    failed = sum(1 for r in results if r["status"] == "failed")
    errors = sum(1 for r in results if r["status"] == "error")
    all_checks = [c for r in results for c in r.get("checks", [])]
    report = {
        "schema": REPORT_SCHEMA,
        "suite": manifest.get("name"),
        "manifest": str(Path(manifest_path) if manifest_path else DEFAULT_MANIFEST),
        "kind": kind,
        "provider": getattr(prov, "name", type(prov).__name__),
        "thresholds": thresholds,
        "clips": results,
        "summary": {
            "total": len(results), "passed": passed, "failed": failed, "errors": errors,
            "checks_passed": sum(1 for c in all_checks if c["status"] == "passed"),
            "checks_failed": sum(1 for c in all_checks if c["status"] == "failed"),
            "checks_skipped": sum(1 for c in all_checks if c["status"] == "skipped"),
        },
    }
    if out:
        atomic_write_json(Path(out), report)
    return report


def format_summary(report: dict) -> str:
    """Short readable companion to the JSON report."""
    s = report["summary"]
    lines = [f"CUTCRAFT golden report ({report.get('suite')}, {report.get('kind')}): "
             f"{s['passed']}/{s['total']} passed, {s['failed']} failed, {s['errors']} errors; "
             f"checks {s['checks_passed']} passed / {s['checks_failed']} failed / {s['checks_skipped']} skipped"]
    for r in report.get("clips", []):
        tag = {"passed": "PASS", "failed": "FAIL", "error": "ERROR"}.get(r.get("status"), "?")
        lines.append(f"{tag:5} {r.get('id')} ({r.get('scenario')}/{r.get('language')}/{r.get('aspect')})")
        if r.get("error"):
            lines.append(f"      {r['error']}")
        for c in r.get("checks", []):
            if c.get("status") == "failed":
                lines.append(f"      FAILED {c['name']}: {c.get('value')} vs {c.get('limit')} {c.get('detail') or ''}".rstrip())
    return "\n".join(lines)


def default_out_path(home: Path | None = None) -> Path:
    return (Path(home) if home else get_settings().home) / "golden_report.json"

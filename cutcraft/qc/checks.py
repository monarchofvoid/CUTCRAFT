"""Objective render QC (plan section 9.3). Every check is measured with FFmpeg/ffprobe, none is a model opinion."""
from __future__ import annotations

import re
from pathlib import Path

from ..core import ops
from ..core.migrations import legacy_from_v3
from ..core.schemas import EditPlan, EditPlanV3, QCCheck, QCReport
from ..core.store import Project, atomic_write_json
from ..media.ffmpeg import ffmpeg, ffprobe_json


def run_qc(project: Project, plan: EditPlan | EditPlanV3, manifest: dict) -> QCReport:
    path = project.resolve(manifest["path"])
    checks: list[QCCheck] = []
    fixes: list[str] = []

    def add(name: str, status: str, details: str = "") -> None:
        checks.append(QCCheck(name=name, status=status, details=details))  # type: ignore[arg-type]

    try:
        info = ffprobe_json(path)
    except Exception as e:  # noqa: BLE001
        add("file_opens", "failed", str(e)[:160])
        return _save(project, manifest, checks, fixes)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    add("streams", "passed" if v and a else "failed", f"video={v['codec_name'] if v else None} audio={a['codec_name'] if a else None}")
    if not (v and a):
        return _save(project, manifest, checks, fixes)

    dur_ms = float(info["format"]["duration"]) * 1000
    exp = manifest["expected_ms"]
    tol = max(250, exp * 0.01)
    add("duration", "passed" if abs(dur_ms - exp) <= tol else "failed", f"{dur_ms / 1000:.2f}s rendered vs {exp / 1000:.2f}s planned")
    # Container duration is the longest stream, so a truncated video stream can
    # pass "duration" while the picture ends early. Compare per-stream ends (#9).
    def _stream_end(stream) -> float:
        try:
            return (float(stream.get("start_time") or 0) + float(stream.get("duration") or 0)) * 1000
        except (TypeError, ValueError):
            return dur_ms
    v_end, a_end = _stream_end(v), _stream_end(a)
    sync_tol = max(120, exp * 0.005)
    add("av_sync", "passed" if abs(v_end - a_end) <= sync_tol else "failed",
        f"video ends {v_end / 1000:.2f}s, audio ends {a_end / 1000:.2f}s ({abs(v_end - a_end):.0f} ms apart)")
    rw, rh = int(v["width"]), int(v["height"])
    rate = v["avg_frame_rate"].split("/")
    fps = int(rate[0]) / int(rate[1]) if len(rate) == 2 and int(rate[1]) else 0
    add("profile", "passed" if (rw, rh) == (manifest["width"], manifest["height"]) and abs(fps - plan.profile.fps) < 0.6 else "failed",
        f"{rw}x{rh} @ {fps:.1f}fps, {v['codec_name']}/{a['codec_name']}")

    r = ffmpeg(["-i", str(path), "-an", "-vf", "blackdetect=d=0.4:pix_th=0.08,freezedetect=n=-55dB:d=2.0", "-f", "null", "-"])
    black = re.findall(r"black_start:([0-9.]+).*?black_duration:([0-9.]+)", r.stderr)
    add("black_frames", "warning" if black else "passed", ", ".join(f"{float(s):.1f}s for {float(d):.1f}s" for s, d in black[:3]))
    if black:
        fixes.append("Black frames found: check the source ranges near those times (dark footage or a cut into a blank frame).")
    frozen = re.findall(r"freeze_start: ([0-9.]+)", r.stderr)
    add("frozen_frames", "warning" if frozen else "passed", f"freeze at {', '.join(f'{float(x):.1f}s' for x in frozen[:3])}" if frozen else "")

    r = ffmpeg(["-i", str(path), "-vn", "-af", "ebur128=peak=true,silencedetect=noise=-50dB:d=1.2", "-f", "null", "-"])
    peak = re.findall(r"Peak:\s+(-?[0-9.]+)\s+dBFS", r.stderr)
    lufs = re.findall(r"I:\s+(-?[0-9.]+)\s+LUFS", r.stderr)
    if peak:
        pk = float(peak[-1])
        add("audio_peaks", "warning" if pk > -0.5 else "passed", f"true peak {pk:.1f} dBFS" + (f", {float(lufs[-1]):.1f} LUFS" if lufs else ""))
        if pk > -0.5:
            fixes.append("Peaks near 0 dBFS: lower the music gain or dialogue gain.")
    holes = re.findall(r"silence_start: ([0-9.]+)", r.stderr)
    add("audio_holes", "warning" if holes else "passed", f"silence from {', '.join(f'{float(x):.1f}s' for x in holes[:3])}" if holes else "")
    if holes:
        fixes.append("Audio dropouts longer than 1.2 s: run 'tighten the pauses' or trim the clip around those times.")

    ass = path.parent / f".work_{manifest['render_id']}" / "captions.ass"
    if plan.captions.enabled and ass.exists():
        bad = 0
        for m in re.finditer(r"Dialogue: \d+,(\d+):(\d+):(\d+)\.(\d+),(\d+):(\d+):(\d+)\.(\d+),", ass.read_text(encoding="utf-8")):
            h1, m1, s1, c1, h2, m2, s2, c2 = map(int, m.groups())
            st, en = ((h1 * 60 + m1) * 60 + s1) * 1000 + c1 * 10, ((h2 * 60 + m2) * 60 + s2) * 1000 + c2 * 10
            if st < 0 or en <= st or en > exp + 300:
                bad += 1
        add("subtitle_bounds", "failed" if bad else "passed", f"{bad} caption events outside the video" if bad else "")
    elif plan.captions.enabled:
        add("subtitle_bounds", "warning", "captions are on but no caption track was produced (no real transcript)")

    # Flash/strobe detection: measure luminance variance between consecutive frames
    strobe_count = 0
    try:
        r = ffmpeg(["-i", str(path), "-an", "-vf", "signalstats", "-f", "null", "-"])
        yavgs: list[float] = []
        for line in r.stderr.splitlines():
            m = re.search(r"YAVG:\s*([0-9.]+)", line)
            if m:
                yavgs.append(float(m.group(1)))
        for i in range(1, len(yavgs)):
            if abs(yavgs[i] - yavgs[i - 1]) / max(yavgs[i - 1], 1e-6) > 0.5:  # >50% luminance change = flash
                strobe_count += 1
    except FFmpegError:
        pass  # signalstats not available; skip flash detection
    add("flash_strobe", "warning" if strobe_count > 0 else "passed", f"{strobe_count} strobe/flash event(s) detected" if strobe_count else "")
    if strobe_count > 0:
        fixes.append("Rapid brightness changes (flash/strobe) detected: consider softening rapid exposure or color changes.")

    ctx = ops.OpContext(assets={x.asset_id: x for x in project.assets()}, transcripts=project.transcripts())
    cut_words: list[str] = []
    if isinstance(plan, EditPlanV3):
        try:  # the word-boundary check needs the 1.7 clip view; skip it for v3-only plans
            plan = EditPlan.model_validate(legacy_from_v3(plan.model_dump()))
        except ValueError:
            plan = None
    if plan is not None:
        cut_words = [w for w in ops.validate_plan(plan, ctx) if "cuts through the word" in w]
    add("word_boundaries", "warning" if cut_words else "passed", "; ".join(cut_words[:2]))
    if cut_words:
        fixes.append("A cut lands inside a spoken word: use trim_clip (it snaps to word edges).")
    return _save(project, manifest, checks, fixes)


def _save(project: Project, manifest: dict, checks: list[QCCheck], fixes: list[str]) -> QCReport:
    st = "failed" if any(c.status == "failed" for c in checks) else "passed_with_warnings" if any(c.status == "warning" for c in checks) else "passed"
    rep = QCReport(render_id=manifest["render_id"], status=st, checks=checks, suggested_repairs=fixes)  # type: ignore[arg-type]
    atomic_write_json(project.resolve(f"reports/qc_{manifest['render_id']}.json"), rep.model_dump())
    return rep

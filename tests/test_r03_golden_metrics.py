"""R0.3: golden-set manifest, every R0.3 metric with a seeded defect, LLM usage accounting, and the runner."""
from __future__ import annotations

import copy
import json
import math
import struct
import subprocess
import sys
import wave
from pathlib import Path

import pytest

from cutcraft import demo
from cutcraft.brain.providers import openai_compat
from cutcraft.brain.providers.openai_compat import OpenAICompatProvider
from cutcraft.config import Settings
from cutcraft.core.schemas import (
    Clip, CropSpec, EditPlan, FaceBox, FaceTrack, Transition, Transcript, Word,
)
from cutcraft.core.store import Workspace, atomic_write_json
from cutcraft.eval import golden, metrics as M
from cutcraft.media import ingest

TIER_THRESHOLDS = golden.load_manifest()["thresholds"]


# ----------------------------------------------------------------------------- manifest
def test_golden_manifest_is_complete_cleared_and_reproducible():
    m = golden.load_manifest()
    assert 30 <= len(m["clips"]) <= 50
    assert m["rights"]["cleared"] is True and m["rights"]["third_party_media"] is False
    assert m["ratings"]["status"] == "waived" and m["ratings"]["reason"]
    assert m["reference_edits"]["status"] == "none" and m["reference_edits"]["reason"]
    scenarios = {c["scenario"] for c in m["clips"]}
    assert golden.REQUIRED_SCENARIOS <= scenarios
    assert {c["language"] for c in m["clips"]} == {"en", "hi", "hinglish"}
    assert {c["aspect"] for c in m["clips"]} == {"9:16", "16:9"}
    assert sum(bool(c["source"]["hdr"]) for c in m["clips"]) >= 3
    assert sum(c["source"]["audio"] == "speech_noise" for c in m["clips"]) >= 3
    assert all(c["source"]["kind"] == "synthetic" and c["source"]["generator"] for c in m["clips"])
    assert len({c["id"] for c in m["clips"]}) == len(m["clips"])


@pytest.mark.parametrize("mutate", [
    lambda m: m["clips"].__delitem__(slice(5, None)),  # fewer than 30
    lambda m: m["rights"].update({"cleared": False}),
    lambda m: m["thresholds"].pop("max_mid_word_cuts"),
    lambda m: m["clips"][1].update({"id": m["clips"][0]["id"]}),
    lambda m: m["ratings"].update({"reason": ""}),
    lambda m: [c["source"].update({"hdr": False}) for c in m["clips"]],
    lambda m: m["clips"][0]["source"].update({"pattern": "mandelbrot"}),
    lambda m: m["clips"][0].update({"language": "fr"}),
])
def test_golden_manifest_validation_rejects_incomplete_or_unclear_fixtures(mutate):
    m = copy.deepcopy(golden.load_manifest())
    mutate(m)
    with pytest.raises(ValueError):
        golden.validate_manifest(m)


# ----------------------------------------------------------------------------- editing metrics
def _plan(*clips, profile="9:16"):
    from cutcraft.core.schemas import OutputProfile
    return EditPlan(project_id="p", profile=OutputProfile.for_aspect(profile), clips=list(clips))


def _transcript(words, asset_id="a"):
    return Transcript(asset_id=asset_id, language="en", model="test", words=words)


def test_mid_word_cut_metric_catches_a_cut_inside_a_word():
    t = _transcript([Word(text="hello", start_ms=300, end_ms=700)])
    bad = _plan(Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=500))
    good = _plan(Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=250))
    assert M.mid_word_cuts(bad, {"a": t})["count"] == 1
    assert M.mid_word_cuts(good, {"a": t})["count"] == 0


def test_longest_silence_metric_catches_a_long_dead_gap():
    words = [Word(text="a", start_ms=1000, end_ms=1500), Word(text="b", start_ms=4000, end_ms=4500)]
    bad = _plan(Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=5000))
    m = M.longest_silence_ms(bad, {"a": _transcript(words)}, duration_ms=5000)
    assert m["longest_silence_ms"] == 2500 and m["longest_silence_ms"] > TIER_THRESHOLDS["max_longest_silence_ms"]
    good_words = [Word(text="x", start_ms=s, end_ms=s + 600) for s in range(800, 4200, 600)]
    g = M.longest_silence_ms(_plan(Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=5000)),
                             {"a": _transcript(good_words)}, duration_ms=5000)
    assert g["longest_silence_ms"] <= TIER_THRESHOLDS["max_longest_silence_ms"]


def test_jump_cut_metric_catches_undisguised_same_source_jump_cut():
    a = Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=1000)
    b = Clip(id="c2", asset_id="a", src_in_ms=1800, src_out_ms=2800)
    bad = _plan(a, b)
    assert M.jump_cut_rate(bad)["undisguised"] == 1
    b_dissolve = b.model_copy(update={"transition_in": Transition(kind="dissolve", duration_ms=300)})
    assert M.jump_cut_rate(_plan(a, b_dissolve))["undisguised"] == 0
    b_punch = b.model_copy(update={"crop": CropSpec(zoom=1.08)})
    assert M.jump_cut_rate(_plan(a, b_punch))["undisguised"] == 0


def test_face_in_frame_share_catches_a_subject_cropped_out(tmp_path):
    src = demo.make_sample(tmp_path / "src", size="360x640", slot_s=2)
    p = Workspace(tmp_path / "ws").create("faces")
    a = ingest.ingest_file(p, src, src.name, move=False)
    boxes = [FaceBox(t_ms=t, x=0.5, y=0.5) for t in range(0, 2000, 250)]
    atomic_write_json(p.analysis_path(f"faces_{a.asset_id}.json"),
                      {"provider": "test", "tracks": [FaceTrack(track_id="t1", asset_id=a.asset_id, boxes=boxes).model_dump()]})
    plan = _plan(Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=2000))
    assert M.face_in_frame_share(p, plan)["share"] == 1.0
    plan.clips[0].crop = CropSpec(zoom=3.0, focus_x=0.02, focus_y=0.02)
    assert M.face_in_frame_share(p, plan)["share"] < TIER_THRESHOLDS["min_face_in_frame_share"]


# ----------------------------------------------------------------------------- rendered-media metrics
def _write_wav(path, *, amp=0.2, click_at: int | None = None, sr: int = 16000, secs: float = 1.0):
    n = int(sr * secs)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            v = amp * math.sin(2 * math.pi * 220 * i / sr)
            if click_at is not None and abs(i - click_at) <= 2:
                v = 0.9 if i < click_at else -0.9
            frames += struct.pack("<h", int(max(-1.0, min(1.0, v)) * 32767))
        w.writeframes(frames)
    return path


def test_click_detector_catches_a_step_click_at_a_cut(tmp_path):
    clean = _write_wav(tmp_path / "clean.wav")
    bad = _write_wav(tmp_path / "click.wav", click_at=8000)  # 500 ms
    assert M.click_detector(clean, [500])["clicks"] == 0
    res = M.click_detector(bad, [500])
    assert res["clicks"] == 1 and res["click_times_ms"] == [500]
    assert res["clicks"] > TIER_THRESHOLDS["max_click_count"]


def _av_file(path, *, offset_s: float = 0.0):
    from cutcraft.media.ffmpeg import ffmpeg
    args = ["-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=30:duration=1"]
    if offset_s:
        args += ["-itsoffset", str(offset_s)]
    args += ["-f", "lavfi", "-i", "sine=f=440:sample_rate=16000:duration=1",
             "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
             "-c:a", "aac", str(path)]
    ffmpeg(args)
    return path


def test_av_sync_metric_catches_delayed_audio(tmp_path):
    clean = _av_file(tmp_path / "clean.mp4")
    late = _av_file(tmp_path / "late.mp4", offset_s=0.25)
    assert M.av_sync_error_ms(clean)["error_ms"] <= TIER_THRESHOLDS["max_av_sync_ms"]
    bad = M.av_sync_error_ms(late)
    assert bad["error_ms"] > TIER_THRESHOLDS["max_av_sync_ms"]


def _ffmpeg_audio(path, af: str, secs: float = 2.0):
    from cutcraft.media.ffmpeg import ffmpeg
    ffmpeg(["-y", "-v", "error", "-f", "lavfi", "-i", f"sine=f=440:sample_rate=48000:duration={secs}",
            "-af", af, "-ac", "2", "-ar", "48000", str(path)])
    return path


def test_loudness_metric_catches_quiet_mix_and_hot_peak(tmp_path):
    norm = _ffmpeg_audio(tmp_path / "norm.wav", "loudnorm=I=-14:TP=-1.5:LRA=7")
    ok = M.loudness_metrics(norm, -14.0, 0.5, -1.0)
    assert ok["loudness_ok"] is True and ok["true_peak_ok"] is True
    quiet = _ffmpeg_audio(tmp_path / "quiet.wav", "volume=-15dB")
    q = M.loudness_metrics(quiet, -14.0, 0.5, -1.0)
    assert q["loudness_ok"] is False and q["error_lu"] > TIER_THRESHOLDS["loudness_tolerance_lu"]
    hot = _ffmpeg_audio(tmp_path / "hot.wav", "volume=30dB")
    h = M.loudness_metrics(hot, -14.0, 0.5, -1.0)
    assert h["true_peak_ok"] is False and h["true_peak"] > TIER_THRESHOLDS["max_true_peak_dbtp"]


# ----------------------------------------------------------------------------- caption metrics
def _cap_setup():
    plan = _plan(Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=2000))
    transcript = _transcript([Word(text="hello", start_ms=500, end_ms=900)])
    return plan, {"a": transcript}, plan.profile.width, plan.profile.height


def _ass(plan, transcripts, w, h):
    from cutcraft.render.captions_ass import build_ass
    return build_ass(plan, transcripts, w, h)


def _patch_cap_style(ass: str, *, size: int | None = None, margin: int | None = None,
                     primary: str | None = None, outline: str | None = None) -> str:
    """Style fields: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,...,Alignment,MarginL,MarginR,MarginV,Encoding."""
    out = []
    for line in ass.splitlines():
        if line.startswith("Style: Cap,"):
            p = line.split(",")
            if size is not None:
                p[2] = str(size)
            if primary is not None:
                p[3] = primary
            if outline is not None:
                p[5] = outline
            if margin is not None:
                p[19] = p[20] = p[21] = str(margin)
            line = ",".join(p)
        out.append(line)
    return "\n".join(out)


def test_caption_metric_passes_real_ass_and_catches_each_seeded_defect():
    plan, ts, w, h = _cap_setup()
    ass = _ass(plan, ts, w, h)
    ok = M.caption_metrics(plan, ts, w, h, ass_text=ass)
    assert ok["enabled"] and ok["violations"] == [] and ok["missing_glyph_count"] == 0
    assert ok["min_font_px_at_1080"] >= TIER_THRESHOLDS["caption_min_font_px_at_1080_short_edge"]
    assert ok["max_cps"] <= TIER_THRESHOLDS["caption_max_cps"]
    assert ok["min_contrast_ratio"] >= TIER_THRESHOLDS["caption_min_contrast_ratio"]

    tiny_unsafe = _patch_cap_style(ass, size=20, margin=0)
    d1 = M.caption_metrics(plan, ts, w, h, ass_text=tiny_unsafe)
    assert d1["safe_zone_violations"] > 0 and d1["min_font_px_at_1080"] < 40

    low_contrast = _patch_cap_style(ass, outline="&H00FEFEFE")
    d2 = M.caption_metrics(plan, ts, w, h, ass_text=low_contrast)
    assert d2["min_contrast_ratio"] < TIER_THRESHOLDS["caption_min_contrast_ratio"]

    long_ts = {"a": _transcript([Word(text="x" * 80, start_ms=500, end_ms=700)])}
    d3 = M.caption_metrics(plan, long_ts, w, h)
    assert d3["max_cps"] > TIER_THRESHOLDS["caption_max_cps"] and d3["high_cps"] >= 1

    pua_ts = {"a": _transcript([Word(text="bad\uE000glyph", start_ms=500, end_ms=900)])}
    d4 = M.caption_metrics(plan, pua_ts, w, h)
    assert d4["missing_glyph_count"] >= 1 and "\ue000" in d4["missing_chars"]


# ----------------------------------------------------------------------------- time / LLM / tuning metrics
def test_render_time_metric_catches_slow_renders():
    fast = M.render_time_metrics({"seconds_to_render": 2.0, "expected_ms": 4000})
    slow = M.render_time_metrics({"seconds_to_render": 20.0, "expected_ms": 4000})
    assert fast["rtf"] == 0.5 <= TIER_THRESHOLDS["max_render_rtf"]
    assert slow["rtf"] == 5.0 > TIER_THRESHOLDS["max_render_rtf"]


def test_llm_usage_metric_catches_cost_and_latency_budget_overruns():
    over = M.llm_usage_metrics([{"cost_usd": 0.9, "latency_ms": 150000, "prompt_tokens": 100, "completion_tokens": 50,
                                 "total_tokens": 150, "estimated_tokens": False}])
    assert over["cost_usd"] == 0.9 > TIER_THRESHOLDS["max_llm_cost_usd_per_clip"]
    assert over["max_latency_ms"] == 150000 > TIER_THRESHOLDS["max_llm_latency_ms_per_call"]
    clean = M.llm_usage_metrics([])
    assert clean["calls"] == 0 and clean["cost_usd"] == 0 and clean["max_latency_ms"] == 0


class _Resp:
    def __init__(self, payload, status_code=200):
        self._payload, self.status_code = payload, status_code

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_openai_compat_provider_records_usage_cost_and_latency(tmp_path, monkeypatch):
    s = Settings(home=tmp_path, llm_model="m", llm_cost_in_per_mtok_usd=1.0, llm_cost_out_per_mtok_usd=2.0)
    p = OpenAICompatProvider(s)
    payload = {"choices": [{"message": {"content": '{"ok": true}'}}],
               "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 500_000, "total_tokens": 1_500_000}}
    monkeypatch.setattr(openai_compat.httpx, "post", lambda *a, **kw: _Resp(payload))
    assert p._chat("hi") == {"ok": True}
    rec = p.calls[-1]
    assert rec["prompt_tokens"] == 1_000_000 and rec["completion_tokens"] == 500_000
    assert rec["cost_usd"] == 2.0 and rec["estimated_tokens"] is False and rec["latency_ms"] >= 0
    assert M.llm_usage_metrics(p.calls)["cost_usd"] == 2.0 > TIER_THRESHOLDS["max_llm_cost_usd_per_clip"]

    no_usage = {"choices": [{"message": {"content": '{"ok": true}'}}]}
    monkeypatch.setattr(openai_compat.httpx, "post", lambda *a, **kw: _Resp(no_usage))
    p._chat("hello there")
    est = p.calls[-1]
    assert est["estimated_tokens"] is True and est["prompt_tokens"] > 0


def test_tuning_effort_counts_human_revisions_restores_and_ops_after_ai(tmp_path):
    ws = Workspace(tmp_path / "ws")
    p = ws.create("tuning")
    c1 = Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=1000)
    p.commit_plan(EditPlan(project_id=p.id, clips=[c1]), "AI first draft", "ai", {"tool": "generate_plan"})
    clean = M.tuning_effort(p)
    assert clean["ai_revisions"] == 1 and clean["human_tuning_effort"] == 0 and clean["human_edits"] == 0

    c1_long = c1.model_copy(update={"src_out_ms": 1400})
    p.commit_plan(EditPlan(project_id=p.id, clips=[c1_long]), "human trim", "user", {"tool": "set_clip_range"})
    ck = p.checkpoint("good trim")
    p.commit_plan(EditPlan(project_id=p.id, clips=[c1_long, Clip(id="c2", asset_id="a", src_in_ms=2000, src_out_ms=2600)]),
                  "human adds shots", "user", {"tool": "add_clip"})
    p.restore_checkpoint(ck)
    res = M.tuning_effort(p)
    assert res["human_revisions_after_ai"] == 3
    assert res["human_edits"] == 2 and res["restores"] == 1
    assert res["human_ops_after_ai"] == 2
    assert res["ops_by_actor"]["user"] == 3 and res["ops_by_actor"]["ai"] == 1
    assert res["diff_lines_by_actor"]["user"] >= 1 and res["changed_clips_by_actor"]["user"] >= 2
    assert res["human_tuning_effort"] > 0


# ----------------------------------------------------------------------------- runner + CLI
def test_eval_golden_cli_runs_one_clip_and_writes_readable_and_json_report(tmp_path):
    out = tmp_path / "report.json"
    home = tmp_path / "ws"
    r = subprocess.run(
        [sys.executable, "-m", "cutcraft", "eval-golden", "--ids", "g01_talking_head_en_vertical",
         "--home", str(home), "--out", str(out)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    assert r.returncode == 0, r.stdout + "\n" + r.stderr
    assert "1/1 passed" in r.stdout and "report:" in r.stdout
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["schema"] == golden.REPORT_SCHEMA and rep["kind"] == "preview"
    assert rep["summary"]["total"] == 1 and rep["summary"]["passed"] == 1
    assert rep["summary"]["failed"] == 0 and rep["summary"]["errors"] == 0
    clip = rep["clips"][0]
    assert clip["id"] == "g01_talking_head_en_vertical" and clip["status"] == "passed"
    names = {c["name"] for c in clip["checks"]}
    assert {"mid_word_cuts", "click_detector", "av_sync", "loudness", "true_peak", "face_in_frame",
            "jump_cuts", "longest_silence", "render_time_rtf", "llm_cost_usd", "llm_latency_ms",
            "caption_font_px_at_1080", "caption_safe_zone", "caption_cps", "caption_contrast",
            "caption_missing_glyphs"} <= names
    assert clip["metrics"]["face_in_frame"]["share"] >= 0.98
    assert clip["metrics"]["loudness"]["loudness_ok"] is True


def test_run_golden_without_out_returns_report_and_empty_ids_errors(tmp_path):
    with pytest.raises(ValueError, match="unknown golden clip id"):
        golden.run_golden(out=None, ids=["nope"], home=tmp_path / "ws")
    assert golden.format_summary({"suite": "s", "kind": "preview", "clips": [],
                                  "summary": {"passed": 0, "total": 0, "failed": 0, "errors": 0,
                                              "checks_passed": 0, "checks_failed": 0, "checks_skipped": 0}}).startswith("CUTCRAFT golden report")

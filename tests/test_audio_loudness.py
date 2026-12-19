"""Wave A cross-cutting loudness_measure: EBU R128 LUFS/true peak/LRA, cache, offline degrade, gate."""
import json
import wave
from pathlib import Path

import numpy as np

from cutcraft.agents.audio_analyst import gates as _audio_gates  # noqa: F401  (registers the gates)
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.analysis.pipeline import STAGES, stage_derive, stage_loudness
from cutcraft.core.store import Workspace
from cutcraft.media import ingest
from cutcraft.media.ffmpeg import ffmpeg
from cutcraft.media.loudness import measure
from cutcraft.qa.technical import measure_audio
from cutcraft.tools.registry import ToolBelt

SR = 16000


def _tone(path: Path, amp: float, dur: float = 3.0) -> Path:
    t = np.arange(int(SR * dur)) / SR
    pcm = (amp * np.sin(2 * np.pi * 1000 * t) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return path


def _music_project(tmp_path, name: str, amp: float):
    p = Workspace(tmp_path / "ws").create(name)
    a = ingest.ingest_file(p, _tone(tmp_path / f"{name}.wav", amp), f"{name}.wav", role="music", move=False)
    a, _ = stage_derive(p, a)
    return p, a


def test_loudness_golden_tones_and_silence(tmp_path):
    loud = measure(_tone(tmp_path / "loud.wav", 0.5))
    quiet = measure(_tone(tmp_path / "quiet.wav", 0.05))
    silent = measure(_tone(tmp_path / "silent.wav", 0.0))
    assert abs(loud["lufs"] + 9.0) <= 0.1 and abs(loud["true_peak"] + 6.0) <= 0.1 and loud["lra"] > 0
    assert abs(quiet["lufs"] + 29.0) <= 0.1 and abs(quiet["true_peak"] + 26.0) <= 0.1
    assert loud["lufs"] - quiet["lufs"] > 15
    assert silent["lufs"] <= -69 and silent["true_peak"] is None and silent["lra"] == 0.0
    assert measure_audio(tmp_path / "loud.wav") == loud  # QA technical check shares the same measurement


def test_loudness_stage_caches_and_tool_offline_degrades_honestly(tmp_path, env):
    p, a = _music_project(tmp_path, "loud", 0.5)
    rep, cached = stage_loudness(p, a)
    assert cached is False and rep["provider"] == "ebur128" and abs(rep["lufs"] + 9.0) <= 0.1
    assert rep["true_peak"] is not None and rep["lra"] is not None and rep["error"] == ""
    assert p.analysis_path(f"loudness_{a.asset_id}.json").is_file()
    assert stage_loudness(p, a) == (rep, True)
    assert STAGES["loudness"] == "1"

    reg = get_registry()
    belt = ToolBelt("audio_analyst", reg.get("audio_analyst").manifest.tools, p)
    r = belt.call("loudness_measure", asset_id=a.asset_id)
    assert r["cached"] is True and r["provider"] == "ebur128" and r["lufs"] == rep["lufs"]
    m = reg.get("audio_analyst").manifest
    assert "loudness_measure" in m.tools and "loudness_report_valid" in {g.name for g in m.gates}

    silent_p, silent_a = _music_project(tmp_path, "silent", 0.0)
    srep, _ = stage_loudness(silent_p, silent_a)
    assert srep["provider"] == "ebur128" and srep["lufs"] <= -69 and srep["true_peak"] is None

    video = tmp_path / "mute.mp4"
    ffmpeg(["-y", "-f", "lavfi", "-i", "color=c=gray:s=160x90:r=10:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video)])
    vp = Workspace(tmp_path / "ws").create("mute")
    va = ingest.ingest_file(vp, video, video.name, move=False)
    va, _ = stage_derive(vp, va)
    vrep, _ = stage_loudness(vp, va)
    assert vrep["provider"] == "none" and vrep["lufs"] is None and vrep["error"] == "no audio"
    vb = ToolBelt("audio_analyst", m.tools, vp)
    vr = vb.call("loudness_measure", asset_id=va.asset_id)
    assert vr["provider"] == "none" and vr["error"] == "no audio" and vr["lufs"] is None


def _gate(project, loudness):
    out = type("O", (), {"data": {"loudness": loudness}})()
    return GATES["loudness_report_valid"](GateContext(project=project, task={}, plan_before=None, plan_after=None,
                                                      output=out, rules=get_registry().get("audio_analyst").rules,
                                                      assets={}, transcripts={}))


def test_loudness_gate_passes_skips_and_catches_seeded_defects(tmp_path):
    p, a = _music_project(tmp_path, "gate", 0.5)
    rep, _ = stage_loudness(p, a)
    data = {a.asset_id: {"provider": rep["provider"], "lufs": rep["lufs"], "true_peak": rep["true_peak"], "lra": rep["lra"]}}
    assert _gate(p, {}).status == "skipped"
    assert _gate(p, data).status == "passed"
    path = p.analysis_path(f"loudness_{a.asset_id}.json")
    good = json.loads(path.read_text(encoding="utf-8"))

    def check(mutator, run_data=None):
        bad = json.loads(json.dumps(good))
        mutator(bad)
        path.write_text(json.dumps(bad), encoding="utf-8")
        return _gate(p, run_data or data).status

    assert check(lambda r: r.update(provider="none")) == "failed"
    assert check(lambda r: r.update(error="ffmpeg missing")) == "failed"
    assert check(lambda r: r.update(lufs=None)) == "failed"
    assert check(lambda r: r.update(lufs=float("nan"))) == "failed"
    assert check(lambda r: r.update(lufs=10.0)) == "failed"
    assert check(lambda r: r.update(true_peak=None)) == "failed"
    assert check(lambda r: r.update(true_peak=float("inf"))) == "failed"
    assert check(lambda r: r.update(lra=-1.0)) == "failed"
    assert check(lambda r: None, {a.asset_id: {**data[a.asset_id], "lufs": 0.0}}) == "failed"
    path.unlink()
    assert _gate(p, data).status == "failed"

    sp, sa = _music_project(tmp_path, "silent_gate", 0.0)
    srep, _ = stage_loudness(sp, sa)
    sdata = {sa.asset_id: {"provider": srep["provider"], "lufs": srep["lufs"], "true_peak": srep["true_peak"], "lra": srep["lra"]}}
    assert _gate(sp, sdata).status == "passed"  # silent audio has no true peak but is a valid measurement

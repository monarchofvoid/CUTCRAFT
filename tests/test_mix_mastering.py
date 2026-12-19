"""Wave B mixer/renderer: two-pass loudnorm, true-peak limiter, silent-audio handling and fallback."""
import wave
from pathlib import Path

import numpy as np

from cutcraft.analysis.pipeline import stage_derive
from cutcraft.config import Settings, set_settings
from cutcraft.core.schemas import Clip, EditPlan, OutputProfile
from cutcraft.core.store import Workspace
from cutcraft.media import ingest, loudness
from cutcraft.media.ffmpeg import ffmpeg
from cutcraft.media.loudness import parse_loudnorm_json
from cutcraft.render import ffmpeg_renderer as fr

SR = 48000
PROFILE = OutputProfile(width=160, height=90, fps=10, name="test_small")


def _settings(tmp_path):
    s = Settings(home=tmp_path / "home", asr_provider="mock", llm_provider="mock").ensure()
    set_settings(s)
    return s


def _clip_asset(tmp_path, p, amp: float, dur: float = 3.0, freq: float = 440.0):
    wav = tmp_path / f"tone_{amp}_{freq}.wav"
    t = np.arange(int(SR * dur)) / SR
    pcm = (amp * np.sin(2 * np.pi * freq * t) * 32767).astype(np.int16)
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    mp4 = tmp_path / f"clip_{amp}_{freq}.mp4"
    ffmpeg(["-y", "-f", "lavfi", "-i", f"testsrc=size=160x90:rate=10:duration={dur}", "-i", str(wav),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(mp4)])
    a = ingest.ingest_file(p, mp4, mp4.name, move=False)
    a, _ = stage_derive(p, a)
    return a


def _plan(asset_ids):
    return EditPlan(project_id="p", profile=PROFILE,
                    clips=[Clip(id=f"c{i}", asset_id=aid, src_in_ms=0, src_out_ms=3000) for i, aid in enumerate(asset_ids)])


def test_loudnorm_chain_modes_and_json_parser():
    assert fr._loudnorm_chain(-14.0, 48000, "measure") == "loudnorm=I=-14.0:TP=-1.5:LRA=11:print_format=json"
    assert fr._loudnorm_chain(-14.0, 48000, "silent") == "aresample=48000"
    fb = fr._loudnorm_chain(-14.0, 48000, "fallback")
    assert "loudnorm=I=-14.0:TP=-1.5:LRA=11" in fb and "alimiter=" in fb and "measured_I" not in fb
    m = {"input_i": "-18.5", "input_tp": "-3.0", "input_lra": "2.0", "input_thresh": "-28.5", "target_offset": "0.1"}
    two = fr._loudnorm_chain(-14.0, 48000, "two_pass", m)
    assert "measured_I=-18.5" in two and "measured_TP=-3.0" in two and "measured_LRA=2.0" in two
    assert "measured_thresh=-28.5" in two and "offset=0.1" in two and "linear=true" in two and "alimiter=" in two
    assert fr._loudnorm_chain(-14.0, 48000, "two_pass", None) == fb      # no measurement -> single-pass
    assert parse_loudnorm_json("no json here") is None
    assert parse_loudnorm_json('{"input_i": "bad"}') is None
    parsed = parse_loudnorm_json('junk [Parsed_loudnorm_0 @ 0x] {\n"input_i" : "-35.75",\n"input_tp" : "-32.04",'
                                 '\n"input_lra" : "0.00",\n"input_thresh" : "-45.75",\n"target_offset" : "-0.05"\n}\n')
    assert parsed == {"input_i": -35.75, "input_tp": -32.04, "input_lra": 0.0, "input_thresh": -45.75, "target_offset": -0.05}
    silent = parse_loudnorm_json('{"input_i" : "-inf", "input_tp" : "-inf", "input_lra" : "0.00", '
                                 '"input_thresh" : "-70.00", "target_offset" : "0.00"}')
    assert silent["input_i"] == float("-inf")


def test_two_pass_render_hits_target_and_keeps_true_peak_under_minus_one(tmp_path):
    s = _settings(tmp_path)
    p = Workspace(s.home).create("mix")
    quiet = _clip_asset(tmp_path, p, 0.05, freq=440)
    loud = _clip_asset(tmp_path, p, 0.9, freq=220)
    plan = _plan([quiet.asset_id, loud.asset_id])
    man = fr.render(p, plan, "final")
    info = man["loudness"]
    assert info["mode"] == "two_pass" and info["target_lufs"] == -14.0 and info["error"] == ""
    assert -10.0 < info["measured"]["input_i"] < 0.0 and info["measured"]["input_tp"] < 0.0   # the pre-mix is loud and peaky
    graph = p.resolve(man["graph"]).read_text(encoding="utf-8")
    assert "linear=true" in graph and "alimiter=limit=0.891:level=false" in graph and "print_format=json" not in graph
    measured = loudness.measure(p.resolve(man["path"]))
    assert abs(measured["lufs"] + 14.0) <= 0.5, measured     # acceptance: within 0.5 LU of target
    assert measured["true_peak"] is not None and measured["true_peak"] <= -1.0
    manifest = next(r for r in p.renders() if r["render_id"] == man["render_id"])
    assert manifest["loudness"] == info                    # persisted render manifest carries the loudness record


def test_silent_audio_skips_loudnorm_and_renders(tmp_path):
    s = _settings(tmp_path)
    p = Workspace(s.home).create("silent")
    a = _clip_asset(tmp_path, p, 0.5)
    plan = _plan([a.asset_id])
    plan.clips[0] = plan.clips[0].model_copy(update={"muted": True})
    man = fr.render(p, plan, "final")
    info = man["loudness"]
    assert info["mode"] == "silent" and info["measured"] is None and "silent" in info["error"]
    graph = p.resolve(man["graph"]).read_text(encoding="utf-8")
    assert "loudnorm=" not in graph and "alimiter=" not in graph
    measured = loudness.measure(p.resolve(man["path"]))
    assert measured["lufs"] is not None and measured["lufs"] <= -69 and measured["true_peak"] is None


def test_failed_measurement_falls_back_to_single_pass(tmp_path, monkeypatch):
    s = _settings(tmp_path)
    p = Workspace(s.home).create("fallback")
    a = _clip_asset(tmp_path, p, 0.05)
    monkeypatch.setattr(fr, "parse_loudnorm_json", lambda _stderr: None)
    man = fr.render(p, _plan([a.asset_id]), "preview")
    info = man["loudness"]
    assert info["mode"] == "fallback" and info["measured"] is None and "measurement" in info["error"]
    graph = p.resolve(man["graph"]).read_text(encoding="utf-8")
    assert "loudnorm=I=-14.0:TP=-1.5:LRA=11," in graph and "alimiter=limit=0.891:level=false" in graph
    assert "measured_I" not in graph and "print_format=json" not in graph
    measured = loudness.measure(p.resolve(man["path"]))
    assert abs(measured["lufs"] + 14.0) <= 1.5, measured     # single-pass fallback still lands near target

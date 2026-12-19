"""Wave A audio_analyst: speech/music/noise/silence classification, its stage/tool, gate and seeded defects."""
import wave
from pathlib import Path

import numpy as np

from cutcraft.agents.audio_analyst import gates as _audio_gates  # registers gates in GATES
from cutcraft.agents.base import AgentOutput
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.analysis.pipeline import stage_classify, stage_derive
from cutcraft.core.store import Workspace, atomic_write_json, read_json
from cutcraft.media import audio_class, ingest
from cutcraft.tools.registry import ToolBelt

SR = 16000
LABELS = ["speech", "speech", "music", "music", "noise", "noise", "silence", "silence"]


def _speech(dur=2.0):
    rng = np.random.default_rng(1)
    out = np.zeros(int(SR * dur), dtype=np.float64)
    syl = int(SR * 0.25)
    for k in range(int(dur / 0.25)):
        s = k * syl
        gap = int(SR * (0.04 if k % 3 == 2 else 0.01))
        L = syl - gap
        tt = np.arange(L) / SR
        f0 = 110 + 30 * np.sin(2 * np.pi * 0.7 * k) + 15 * np.sin(2 * np.pi * 3 * tt)
        ph = 2 * np.pi * np.cumsum(f0) / SR
        formant = [500, 1500, 2500][k % 3]
        sig = np.zeros(L)
        for h in range(1, 14):
            fh = formant * 0.25 * h
            amp = 1.0 / h * np.exp(-0.5 * ((fh - formant) / 300) ** 2) + 0.05 / h
            sig += amp * np.sin(h * ph)
        env = np.sin(np.pi * np.arange(L) / max(1, L - 1)) ** 0.5
        out[s:s + L] = 0.4 * sig / (np.max(np.abs(sig)) + 1e-9) * env
        if k % 3 == 1:
            Ln = int(SR * 0.035)
            out[s:s + Ln] += 0.08 * rng.normal(size=Ln) * np.hanning(Ln)
    return out


def _music(dur=2.0):
    t = np.arange(int(SR * dur)) / SR
    chord = sum(np.sin(2 * np.pi * f * t) for f in (130.8, 164.8, 196.0, 261.6)) / 4
    return 0.45 * chord * (0.85 + 0.15 * np.sin(2 * np.pi * 1.5 * t))


def _noise(dur=2.0):
    return 0.25 * np.random.default_rng(2).normal(size=int(SR * dur))


def _write(path: Path, x) -> Path:
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return path


def _mixed(path: Path) -> Path:
    return _write(path, np.concatenate([_speech(), _music(), _noise(), np.zeros(SR * 2)]))


def _project(tmp_path):
    p = Workspace(tmp_path / "ws").create("audio-class")
    a = ingest.ingest_file(p, _mixed(tmp_path / "mixed.wav"), "mixed.wav", role="music", move=False)
    a, _ = stage_derive(p, a)
    return p, a


def test_synthetic_speech_music_noise_silence_windows_are_labelled_and_merged(tmp_path):
    wav = _mixed(tmp_path / "mixed.wav")
    rep = audio_class.classify_windows(wav)
    assert rep["provider"] == "spectral" and rep["window_ms"] == 1000 and rep["duration_ms"] == 8000
    assert [w["label"] for w in rep["windows"]] == LABELS
    assert rep["segments"] == [
        {"start_ms": 0, "end_ms": 2000, "label": "speech"},
        {"start_ms": 2000, "end_ms": 4000, "label": "music"},
        {"start_ms": 4000, "end_ms": 6000, "label": "noise"},
        {"start_ms": 6000, "end_ms": 8000, "label": "silence"},
    ]
    assert rep["shares"] == {"speech": 0.25, "music": 0.25, "noise": 0.25, "silence": 0.25}
    assert rep["mean_confidence"] >= 0.5
    for w in rep["windows"]:
        if w["label"] == "silence":
            assert w["confidence"] == 1.0 and w["speech"] == w["music"] == w["noise"] == 0.0
        else:
            scores = {"speech": w["speech"], "music": w["music"], "noise": w["noise"]}
            assert abs(sum(scores.values()) - 1.0) <= 0.01
            assert scores[w["label"]] == max(scores.values()) == w["confidence"]
    assert audio_class.classify_windows(wav, duration_ms=0)["duration_ms"] == 8000


def test_stage_classify_persists_caches_and_analyse_audio_tool_wraps_it(tmp_path):
    p, a = _project(tmp_path)
    rep, cached = stage_classify(p, a)
    assert not cached and rep["shares"]["speech"] == 0.25
    stored = p.analysis_path(f"audio_class_{a.asset_id}.json")
    assert read_json(stored, {})["provider"] == "spectral"
    again, cached = stage_classify(p, a)
    assert cached and again == rep
    forced, cached = stage_classify(p, a, force=True)
    assert not cached and forced["windows"] == rep["windows"]

    manifest = get_registry().get("audio_analyst").manifest
    assert "audio_classification_valid" in {g.name for g in manifest.gates}
    assert get_registry().get("audio_analyst").rules["min_mean_confidence"] == 0.5
    belt = ToolBelt("audio_analyst", manifest.tools, p)
    r = belt.call("analyse_audio", asset_id=a.asset_id)  # silence/energy stage runs once, classification is already cached
    assert r["cached"] is False and r["audio_classes"] == rep["shares"] and r["class_provider"] == "spectral"
    assert r["class_segments"] == 4 and r["class_confidence"] == rep["mean_confidence"]
    again = belt.call("analyse_audio", asset_id=a.asset_id)
    assert again["cached"] is True and again["audio_classes"] == rep["shares"]


def _gate(project, aid: str):
    rules = get_registry().get("audio_analyst").rules
    return GATES["audio_classification_valid"](GateContext(
        project=project, task={}, plan_before=None, plan_after=None, output=AgentOutput(data={"assets": [aid]}), rules=rules))


def test_gate_passes_measured_report_and_catches_seeded_defects(tmp_path):
    p, a = _project(tmp_path)
    stage_classify(p, a)
    assert _gate(p, a.asset_id).status == "passed"
    path = p.analysis_path(f"audio_class_{a.asset_id}.json")
    original = read_json(path, {})

    bad_label = {**original, "windows": [{**w} for w in original["windows"]]}
    bad_label["windows"][0]["label"] = "music"
    atomic_write_json(path, bad_label)
    res = _gate(p, a.asset_id)
    assert res.status == "failed" and res.measured == "label does not match the measured scores"

    bad_shares = {**original, "shares": {**original["shares"], "speech": 0.9}}
    atomic_write_json(path, bad_shares)
    res = _gate(p, a.asset_id)
    assert res.status == "failed" and "share mismatch" in res.measured

    low = {**original, "windows": [{**w} for w in original["windows"]], "shares": {"speech": 0.75, "music": 0.0, "noise": 0.0, "silence": 0.25}}
    for w in low["windows"]:
        if w["label"] != "silence":
            w.update({"label": "speech", "confidence": 0.4, "speech": 0.4, "music": 0.35, "noise": 0.25})
    atomic_write_json(path, low)
    res = _gate(p, a.asset_id)
    assert res.status == "failed" and "mean confidence 0.40" in res.measured and res.threshold == ">= 0.50 mean confidence"

    path.unlink()
    res = _gate(p, a.asset_id)
    assert res.status == "failed" and res.measured == "missing classification report"

    atomic_write_json(path, original)
    assert _gate(p, a.asset_id).status == "passed"
    rules = get_registry().get("audio_analyst").rules
    res = GATES["audio_classification_valid"](GateContext(
        project=p, task={}, plan_before=None, plan_after=None, output=AgentOutput(data={"assets": []}), rules=rules))
    assert res.status == "skipped"

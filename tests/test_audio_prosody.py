"""Wave A audio_analyst: laughter (repeated high voiced pulses) and emphasis (loud + high voiced run) candidates."""
import wave

import numpy as np

from cutcraft.agents.audio_analyst import gates as _audio_gates  # registers gates in GATES
from cutcraft.agents.base import AgentOutput
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.analysis.pipeline import stage_audio_events, stage_derive
from cutcraft.core.store import Workspace, atomic_write_json, read_json
from cutcraft.media import audio_events, ingest
from cutcraft.tools.registry import ToolBelt

SR = 16000


def _tone(x, start_s, dur_s, f, amp=0.35):
    t = np.arange(int(SR * dur_s)) / SR
    sig = sum(np.sin(2 * np.pi * f * h * t + 0.3 * h) / h for h in range(1, 6))
    env = np.minimum(1, np.minimum(np.arange(len(t)), len(t) - np.arange(len(t))) / (0.012 * SR))
    a = int(round(SR * start_s))
    x[a:a + len(sig)] += amp * sig / np.max(np.abs(sig)) * env


def _write(path, x):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    return path


def _clip(path):
    x = np.zeros(int(SR * 7.5))
    _tone(x, 0.2, 1.1, 120, 0.25)                       # calm baseline voice
    for k in range(4):                                  # laughter: 4 short high pulses
        _tone(x, 1.8 + k * 0.25, 0.15, 260, 0.38)
    _tone(x, 3.2, 0.9, 115, 0.25)                       # calm again
    _tone(x, 4.6, 0.35, 285, 0.65)                      # emphasis: louder and higher
    _tone(x, 5.5, 1.2, 125, 0.25)                       # calm
    rng = np.random.default_rng(3)
    b = int(SR * 0.3)
    breath = rng.normal(size=b) * np.hanning(b)
    x[int(SR * 7.0):int(SR * 7.0) + b] += 0.06 * breath / np.max(np.abs(breath))
    return _write(path, x)


def _overlaps(event, a, b, slack=80):
    return event["start_ms"] <= b + slack and event["end_ms"] >= a - slack


def test_laughter_pulses_and_a_loud_high_run_are_found_against_the_calm_baseline(tmp_path):
    rep = audio_events.detect_events(_clip(tmp_path / "prosody.wav"))
    assert rep["counts"]["laughter"] == 1 and rep["counts"]["emphasis"] == 1 and rep["counts"]["breath"] == 1
    laugh = next(e for e in rep["events"] if e["type"] == "laughter")
    emph = next(e for e in rep["events"] if e["type"] == "emphasis")
    assert _overlaps(laugh, 1800, 2700) and laugh["pitch_hz"] >= 240
    assert audio_events.MIN_LAUGHTER_MS <= laugh["duration_ms"] <= audio_events.MAX_LAUGHTER_MS
    assert _overlaps(emph, 4600, 4950) and emph["pitch_hz"] >= 260
    assert audio_events.MIN_EMPHASIS_MS <= emph["duration_ms"] <= audio_events.MAX_EMPHASIS_MS
    assert emph["mean_db"] >= -12.0  # clearly above the -17 dB calm baseline
    assert laugh["duration_ms"] == laugh["end_ms"] - laugh["start_ms"]
    assert not any(_overlaps(e, 200, 1300) or _overlaps(e, 5500, 6700) for e in rep["events"] if e["type"] in ("laughter", "emphasis"))


def test_steady_tone_noise_and_silence_have_no_prosody_events(tmp_path):
    rng = np.random.default_rng(4)
    clips = {
        "tone": 0.3 * np.sin(2 * np.pi * 220 * np.arange(SR * 3) / SR),
        "noise": 0.25 * rng.normal(size=SR * 3),
        "silence": np.zeros(SR * 2),
    }
    for name, sig in clips.items():
        rep = audio_events.detect_events(_write(tmp_path / f"{name}.wav", sig))
        assert rep["counts"] == {"breath": 0, "lip_smack": 0, "laughter": 0, "emphasis": 0}


def _project(tmp_path):
    p = Workspace(tmp_path / "ws").create("prosody")
    a = ingest.ingest_file(p, _clip(tmp_path / "prosody.wav"), "prosody.wav", role="music", move=False)
    a, _ = stage_derive(p, a)
    return p, a


def test_stage_and_tool_report_prosody_counts(tmp_path):
    p, a = _project(tmp_path)
    rep, cached = stage_audio_events(p, a)
    assert not cached and rep["counts"]["laughter"] == 1 and rep["counts"]["emphasis"] == 1
    again, cached = stage_audio_events(p, a)
    assert cached and again == rep
    belt = ToolBelt("audio_analyst", get_registry().get("audio_analyst").manifest.tools, p)
    r = belt.call("analyse_audio", asset_id=a.asset_id)
    assert r["laughter"] == 1 and r["emphases"] == 1 and r["breaths"] == 1


def _gate(project, aid: str):
    return GATES["audio_events_valid"](GateContext(
        project=project, task={}, plan_before=None, plan_after=None, output=AgentOutput(data={"assets": [aid]}),
        rules=get_registry().get("audio_analyst").rules))


def test_gate_validates_prosody_spans_and_catches_seeded_defects(tmp_path):
    p, a = _project(tmp_path)
    stage_audio_events(p, a)
    assert _gate(p, a.asset_id).status == "passed"
    path = p.analysis_path(f"audio_events_{a.asset_id}.json")
    original = read_json(path, {})

    emph = next(e for e in original["events"] if e["type"] == "emphasis")
    too_long = {**original, "events": [{**emph, "end_ms": emph["start_ms"] + 2600, "duration_ms": 2600}],
                "counts": {"breath": 0, "lip_smack": 0, "laughter": 0, "emphasis": 1}}
    atomic_write_json(path, too_long)
    res = _gate(p, a.asset_id)
    assert res.status == "failed" and res.measured == "emphasis of 2600 ms" and res.threshold == "150-2500 ms"

    bad_dur = {**original, "events": [{**e, "duration_ms": e["duration_ms"] + 50} if e["type"] == "laughter" else e
                                      for e in original["events"]]}
    atomic_write_json(path, bad_dur)
    res = _gate(p, a.asset_id)
    assert res.status == "failed" and res.measured == "duration/flatness mismatch"

    atomic_write_json(path, original)
    assert _gate(p, a.asset_id).status == "passed"

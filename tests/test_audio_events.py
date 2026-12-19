"""Wave A audio_analyst: breath/lip-smack candidates, stage/tool, gate and seeded defects."""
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


def _tone(x, start_s, dur_s, f=180.0, amp=0.4):
    t = np.arange(int(SR * dur_s)) / SR
    sig = sum(np.sin(2 * np.pi * f * h * t) / h for h in range(1, 7))
    env = np.minimum(1, np.minimum(np.arange(len(t)), len(t) - np.arange(len(t))) / (0.01 * SR))
    x[int(SR * start_s):int(SR * (start_s + dur_s))] += amp * sig / np.max(np.abs(sig)) * env


def _sample(path):
    x = np.zeros(SR * 5)
    _tone(x, 0.0, 0.8)
    rng = np.random.default_rng(3)
    b = int(SR * 0.3)
    breath = rng.normal(size=b) * np.hanning(b)
    x[int(SR * 1.3):int(SR * 1.3) + b] += 0.06 * breath / np.max(np.abs(breath))
    _tone(x, 2.2, 0.4)
    c = int(SR * 0.02)
    click = rng.normal(size=c) * np.hanning(c)
    x[int(SR * 3.0):int(SR * 3.0) + c] += 0.5 * click / np.max(np.abs(click))
    return _write(path, x)


def _write(path, x):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    return path


def _overlaps(event, a, b, slack=60):
    return event["start_ms"] <= b + slack and event["end_ms"] >= a - slack


def test_breath_and_lip_smack_are_found_in_quiet_gaps_and_steady_audio_is_ignored(tmp_path):
    rep = audio_events.detect_events(_sample(tmp_path / "events.wav"))
    assert rep["provider"] == "spectral_transient" and rep["duration_ms"] == 5000
    assert rep["counts"] == {"breath": 1, "lip_smack": 1, "laughter": 0, "emphasis": 0}
    breath, smack = rep["events"]
    assert breath["type"] == "breath" and smack["type"] == "lip_smack"
    assert _overlaps(breath, 1300, 1600) and _overlaps(smack, 3000, 3020)
    assert audio_events.MIN_BREATH_MS <= breath["duration_ms"] <= audio_events.MAX_BREATH_MS
    assert 1 <= smack["duration_ms"] <= audio_events.MAX_LIP_SMACK_MS
    assert breath["flatness"] >= audio_events.MIN_FLATNESS and smack["flatness"] >= audio_events.MIN_FLATNESS
    assert breath["duration_ms"] == breath["end_ms"] - breath["start_ms"]
    assert not any(_overlaps(e, 0, 800) or _overlaps(e, 2200, 2600) for e in rep["events"])

    rng = np.random.default_rng(4)
    tone = _write(tmp_path / "tone.wav", 0.3 * np.sin(2 * np.pi * 220 * np.arange(SR * 3) / SR))
    noise = _write(tmp_path / "noise.wav", 0.2 * rng.normal(size=SR * 3))
    silence = _write(tmp_path / "silence.wav", np.zeros(SR * 3))
    for p in (tone, noise, silence):
        assert audio_events.detect_events(p)["events"] == []


def _project(tmp_path):
    p = Workspace(tmp_path / "ws").create("events")
    a = ingest.ingest_file(p, _sample(tmp_path / "events.wav"), "events.wav", role="music", move=False)
    a, _ = stage_derive(p, a)
    return p, a


def test_stage_audio_events_persists_caches_and_analyse_audio_tool_reports_counts(tmp_path):
    p, a = _project(tmp_path)
    rep, cached = stage_audio_events(p, a)
    assert not cached and rep["counts"] == {"breath": 1, "lip_smack": 1, "laughter": 0, "emphasis": 0}
    stored = p.analysis_path(f"audio_events_{a.asset_id}.json")
    assert read_json(stored, {})["counts"] == rep["counts"]
    again, cached = stage_audio_events(p, a)
    assert cached and again == rep
    forced, cached = stage_audio_events(p, a, force=True)
    assert not cached and forced["events"] == rep["events"]

    manifest = get_registry().get("audio_analyst").manifest
    assert "audio_events_valid" in {g.name for g in manifest.gates}
    assert get_registry().get("audio_analyst").rules["max_event_share"] == 0.25
    belt = ToolBelt("audio_analyst", manifest.tools, p)
    r = belt.call("analyse_audio", asset_id=a.asset_id)
    assert r["cached"] is False and r["breaths"] == 1 and r["lip_smacks"] == 1
    again = belt.call("analyse_audio", asset_id=a.asset_id)
    assert again["cached"] is True and again["breaths"] == 1 and again["lip_smacks"] == 1


def _gate(project, aid: str):
    rules = get_registry().get("audio_analyst").rules
    return GATES["audio_events_valid"](GateContext(
        project=project, task={}, plan_before=None, plan_after=None, output=AgentOutput(data={"assets": [aid]}), rules=rules))


def test_gate_passes_measured_events_and_catches_seeded_defects(tmp_path):
    p, a = _project(tmp_path)
    stage_audio_events(p, a)
    assert _gate(p, a.asset_id).status == "passed"
    path = p.analysis_path(f"audio_events_{a.asset_id}.json")
    original = read_json(path, {})

    bad_type = {**original, "events": [{**original["events"][0], "type": "cough"}, original["events"][1]]}
    atomic_write_json(path, bad_type)
    assert _gate(p, a.asset_id).measured == "unknown event type cough"

    bad_span = {**original, "events": [{**original["events"][0], "end_ms": 9999}, original["events"][1]]}
    atomic_write_json(path, bad_span)
    assert "bad span" in _gate(p, a.asset_id).measured

    bad_counts = {**original, "counts": {"breath": 0, "lip_smack": 1}}
    atomic_write_json(path, bad_counts)
    res = _gate(p, a.asset_id)
    assert res.status == "failed" and "counts" in res.measured

    long_breath = {**original, "events": [{**original["events"][0], "end_ms": 2290, "duration_ms": 1000}, original["events"][1]]}
    atomic_write_json(path, long_breath)
    res = _gate(p, a.asset_id)
    assert res.status == "failed" and res.measured == "breath of 1000 ms" and res.threshold == "120-900 ms"

    two = [{**original["events"][0], "start_ms": 0, "end_ms": 900, "duration_ms": 900},
           {**original["events"][0], "start_ms": 900, "end_ms": 1800, "duration_ms": 900}]
    too_much = {**original, "events": two, "counts": {"breath": 2, "lip_smack": 0, "laughter": 0, "emphasis": 0}}
    atomic_write_json(path, too_much)
    res = _gate(p, a.asset_id)
    assert res.status == "failed" and "36.0% of audio" in res.measured and res.threshold == "<= 25% event share"

    path.unlink()
    res = _gate(p, a.asset_id)
    assert res.status == "failed" and res.measured == "missing event report"

    atomic_write_json(path, original)
    assert _gate(p, a.asset_id).status == "passed"
    rules = get_registry().get("audio_analyst").rules
    res = GATES["audio_events_valid"](GateContext(
        project=p, task={}, plan_before=None, plan_after=None, output=AgentOutput(data={"assets": []}), rules=rules))
    assert res.status == "skipped"

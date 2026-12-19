"""Wave A audio_analyst: accent meter, downbeats and energy-based music sections on the cached beat grid."""
import wave

import numpy as np

from cutcraft.agents.audio_analyst import gates as _audio_gates  # registers the gates in GATES
from cutcraft.agents.base import AgentOutput
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.analysis.pipeline import stage_beats
from cutcraft.core.store import Workspace, atomic_write_json
from cutcraft.media import ingest
from cutcraft.media.beats import detect_beats, grid_problem
from cutcraft.media.music_structure import annotate
from cutcraft.tools.registry import ToolBelt

SR = 16000
BPM = 120
STEP_MS = 60_000 // BPM  # 500 ms


def _music(path, meter=4, sections=((0, 8, -26), (8, 16, -18), (16, 24, -9)), seconds=24):
    x = np.zeros(int(SR * seconds), np.float32)
    for start_s, end_s, db in sections:
        amp = 10 ** (db / 20)
        t, i = start_s, 0
        while t < end_s - 0.05:
            a = amp if i % meter == 0 else amp * 0.5  # accented downbeat, weaker other beats
            n = int(0.05 * SR)
            tt = np.arange(n) / SR
            kick = a * np.exp(-tt * 40) * np.sin(2 * np.pi * 60 * tt)
            j = int(t * SR)
            x[j:j + n] += kick[: len(x) - j]
            t += 60.0 / BPM
            i += 1
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    return path


def _near(t: int, grid: list[int], tol: int) -> bool:
    return any(abs(t - g) <= tol for g in grid)


def test_accented_120_bpm_track_gets_meter_4_downbeats_and_intro_verse_drop(tmp_path):
    p = _music(tmp_path / "track4.wav")
    grid = annotate(p, detect_beats(p, "a", 24_000), 24_000)
    assert grid.bpm and abs(grid.bpm - BPM) < 2
    assert grid.meter == 4 and len(grid.downbeats_ms) >= 8
    assert all(_near(d, [k * 2000 for k in range(1, 12)], 40) for d in grid.downbeats_ms)
    assert all(abs(k * 2000 - d) <= 40 for k in range(1, 12) for d in [min(grid.downbeats_ms, key=lambda x: abs(x - k * 2000))])
    secs = grid.sections
    assert [s.kind for s in secs] == ["intro", "verse", "drop"]
    assert secs[0].start_ms == 0 and secs[-1].end_ms == 24_000
    assert abs(secs[0].end_ms - 8_000) <= 600 and abs(secs[1].end_ms - 16_000) <= 600
    assert secs[2].mean_db > secs[1].mean_db > secs[0].mean_db and secs[2].mean_db - secs[0].mean_db > 10
    assert grid_problem(grid, 24_000, {"bpm_min": 40, "bpm_max": 220}) is None


def test_three_four_accent_gets_meter_3(tmp_path):
    p = _music(tmp_path / "track3.wav", meter=3, sections=((0, 24, -16),))
    grid = annotate(p, detect_beats(p, "a", 24_000), 24_000)
    assert grid.meter == 3 and len(grid.downbeats_ms) >= 8
    assert all(_near(d, [k * 1500 for k in range(1, 16)], 40) for d in grid.downbeats_ms)


def test_even_clicks_have_no_meter_or_downbeats(tmp_path):
    p = tmp_path / "even.wav"
    x = np.zeros(SR * 24, np.float32)
    t = 0.0
    while t < 23.9:
        n = int(0.05 * SR)
        tt = np.arange(n) / SR
        j = int(t * SR)
        x[j:j + n] += (0.2 * np.exp(-tt * 40) * np.sin(2 * np.pi * 60 * tt)).astype(np.float32)
        t += STEP_MS / 1000
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((x * 32767).astype(np.int16).tobytes())
    grid = annotate(p, detect_beats(p, "a", 24_000), 24_000)
    assert grid.beats_ms and grid.meter == 0 and grid.downbeats_ms == []
    assert [s.kind for s in grid.sections] == ["intro"]


def _project(tmp_path):
    p = Workspace(tmp_path / "ws").create("sections")
    a = ingest.ingest_file(p, _music(tmp_path / "track.wav"), "track.wav", role="music", move=False)
    return p, a


def test_stage_beats_caches_sections_and_the_tool_reports_them(tmp_path):
    p, a = _project(tmp_path)
    assert not p.load_beats(a.asset_id) or not p.load_beats(a.asset_id).beats_ms
    bpm, cached = stage_beats(p, a)
    assert not cached and abs(bpm - BPM) < 2
    g = p.load_beats(a.asset_id)
    assert g.meter == 4 and [s.kind for s in g.sections] == ["intro", "verse", "drop"]
    again, cached = stage_beats(p, a)
    assert cached and again == bpm
    belt = ToolBelt("audio_analyst", get_registry().get("audio_analyst").manifest.tools, p)
    r = belt.call("detect_beats", asset_id=a.asset_id)
    assert r["cached"] and r["meter"] == 4 and r["sections"] == ["intro", "verse", "drop"] and r["downbeats"] >= 8
    full = belt.call("get_beat_grid", asset_id=a.asset_id)
    assert full["meter"] == 4 and len(full["downbeats_ms"]) == r["downbeats"]
    assert [s["kind"] for s in full["sections"]] == ["intro", "verse", "drop"]


def _gate(project, aid: str):
    rules = get_registry().get("audio_analyst").rules
    return GATES["music_sections_valid"](GateContext(
        project=project, task={}, plan_before=None, plan_after=None,
        output=AgentOutput(data={"beats": {aid: {"bpm": 120.0}}}), rules=rules))


def _seed(project, aid: str, base, **update):
    path = project.analysis_path(f"beats_{aid}.json")
    atomic_write_json(path, base.model_copy(update=update).model_dump())


def test_gate_accepts_real_sections_and_catches_seeded_defects(tmp_path):
    p, a = _project(tmp_path)
    stage_beats(p, a)
    assert _gate(p, a.asset_id).status == "passed"
    g = p.load_beats(a.asset_id)

    _seed(p, a.asset_id, g, sections=[])
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and r.measured == "no section report"

    bad_kind = [g.sections[0].model_copy(), g.sections[1].model_copy(), g.sections[2].model_copy(update={"kind": "chorus"})]
    _seed(p, a.asset_id, g, sections=bad_kind)
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and r.measured == "unknown section chorus"

    gap = [g.sections[0].model_copy(), g.sections[1].model_copy(update={"start_ms": 8_100}),
           g.sections[2].model_copy(update={"start_ms": 8_100})]
    _seed(p, a.asset_id, g, sections=gap)
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and "contiguous" in r.threshold

    past_end = [g.sections[0].model_copy(), g.sections[1].model_copy(),
                g.sections[2].model_copy(update={"end_ms": 25_000})]
    _seed(p, a.asset_id, g, sections=past_end)
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and r.measured == "section ends at 25000 ms"

    short = [g.sections[0].model_copy(update={"end_ms": 7_000}), g.sections[1].model_copy(update={"start_ms": 7_000, "end_ms": 8_000}),
             g.sections[2].model_copy(update={"start_ms": 8_000})]
    _seed(p, a.asset_id, g, sections=short)
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and r.measured == "verse of 1000 ms" and r.threshold == ">= 4000 ms"

    uncovered = [g.sections[0].model_copy(), g.sections[1].model_copy(),
                 g.sections[2].model_copy(update={"end_ms": 23_000})]
    _seed(p, a.asset_id, g, sections=uncovered)
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and "of 24000 ms" in r.measured

    _seed(p, a.asset_id, g, meter=5)
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and r.measured == "meter 5"

    off_grid = [d + 123 for d in g.downbeats_ms]
    _seed(p, a.asset_id, g, downbeats_ms=off_grid)
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and r.measured == "downbeat off the beat grid"

    _seed(p, a.asset_id, g, downbeats_ms=g.downbeats_ms[::2])
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and "downbeat spacing" in r.measured

    _seed(p, a.asset_id, g)
    assert _gate(p, a.asset_id).status == "passed"


def test_gate_skips_when_the_agent_measured_no_music(tmp_path):
    p = Workspace(tmp_path / "ws").create("nomusic")
    rules = get_registry().get("audio_analyst").rules
    r = GATES["music_sections_valid"](GateContext(
        project=p, task={}, plan_before=None, plan_after=None,
        output=AgentOutput(data={"beats": {}}), rules=rules))
    assert r.status == "skipped"

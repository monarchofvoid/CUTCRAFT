"""Phase 2 - beat grid: alignment (the plan's <= 40 ms criterion), rejection of pulse-less audio, caching."""
import threading
import time
import wave

import numpy as np
import pytest

from cutcraft.agents.audio_analyst.impl import AudioAnalyst
from cutcraft.agents.audio_analyst import gates as _audio_gates  # registers the gates in GATES
from cutcraft.agents.base import AgentContext
from cutcraft.agents.fine_cutter.impl import FineCutter
from cutcraft.agents.fine_cutter import gates as _cutter_gates  # registers the gates in GATES
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.analysis.pipeline import stage_beats
from cutcraft.core.ops import OpContext, execute
from cutcraft.core.schemas import BeatGrid, Clip, EditPlan, MediaAsset, Transcript, Word
from cutcraft.core.store import Workspace
from cutcraft.core.timebase import layout, timeline_words
from cutcraft.intent.revision import classify
from cutcraft.media import ingest
from cutcraft.media.beats import detect_beats, grid_problem
from cutcraft.qa.requirements import CHECKS, CheckContext
from cutcraft.tools.registry import ToolBelt

RULES = {"bpm_min": 40, "bpm_max": 220}


def write_clicks(path, bpm, seconds=20, sr=16000, start_ms=500):
    n = int(sr * seconds)
    x = np.zeros(n, np.float32)
    t = start_ms / 1000
    while t < seconds - 0.5:
        i = int(t * sr)
        x[i : i + int(0.02 * sr)] += np.hanning(int(0.02 * sr)).astype(np.float32) * 0.8
        t += 60.0 / bpm
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((x * 32767).astype(np.int16).tobytes())
    return [round(start_ms + i * 60_000 / bpm) for i in range(int((seconds - 0.5 - start_ms / 1000) * bpm / 60))]


@pytest.mark.parametrize("bpm", [90, 120, 140, 160, 200])
def test_beats_land_within_40ms_of_the_true_pulse(tmp_path, bpm):
    truth = write_clicks(tmp_path / f"click{bpm}.wav", bpm)
    grid = detect_beats(tmp_path / f"click{bpm}.wav", "asset")
    assert grid.provider == "onset_dp" and grid.bpm
    assert abs(grid.bpm - bpm) / bpm < 0.02
    errs = [min(abs(b - t) for b in grid.beats_ms) for t in truth]
    assert max(errs) <= 40
    assert all(abs(b - t) <= 40 for b in grid.beats_ms for t in truth if abs(b - t) <= 40)


def test_steady_tone_has_no_beat_grid(tmp_path):
    sr, seconds = 16000, 3
    x = 0.3 * np.sin(2 * np.pi * 110 * np.arange(sr * seconds) / sr)
    p = tmp_path / "tone.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((x * 32767).astype(np.int16).tobytes())
    grid = detect_beats(p, "asset")
    assert grid.provider == "none" and grid.beats_ms == []


def test_grid_problem_rejects_untrustworthy_grids():
    good = BeatGrid(asset_id="a", bpm=120.0, beats_ms=[500, 1000, 1500, 2000], provider="onset_dp")
    assert grid_problem(good, 3000, RULES) is None
    assert "BPM" in grid_problem(BeatGrid(asset_id="a", bpm=300.0, beats_ms=[200, 400, 600, 800]), 3000, RULES)
    assert "increasing" in grid_problem(BeatGrid(asset_id="a", bpm=120.0, beats_ms=[500, 400, 600, 800]), 3000, RULES)
    assert "few" in grid_problem(BeatGrid(asset_id="a", bpm=120.0, beats_ms=[500, 1000]), 3000, RULES)
    assert "past" in grid_problem(BeatGrid(asset_id="a", bpm=120.0, beats_ms=[500, 1000, 1500, 4000]), 3000, RULES)


def test_stage_beats_is_cached(env):
    music, project = env["music"], env["project"]
    bpm, cached = stage_beats(project, project.asset(music.asset_id))
    assert cached is False and bpm == 0.0  # the demo bed is a steady tone: no pulse, honestly reported
    grid = project.load_beats(music.asset_id)
    assert grid is not None and grid.provider == "none" and grid.beats_ms == []
    assert stage_beats(project, project.asset(music.asset_id)) == (0.0, True)


def test_audio_analyst_measures_and_gates_a_rhythmic_music_asset(tmp_path):
    ws = Workspace(tmp_path / "ws")
    project = ws.create("beats")
    src = tmp_path / "bed.wav"
    truth = write_clicks(src, 120, seconds=8)
    music = ingest.ingest_file(project, src, src.name, role="music", move=False)

    plan = EditPlan(project_id=project.id)
    rules = {"energy_hop_ms": 100, "energy_length_slack": 3, "quiet_source_db": -45, **RULES}
    belt = ToolBelt("audio_analyst", ["analyse_audio", "get_silences", "detect_beats", "get_beat_grid"], project)
    ctx = AgentContext(project=project, run_id="r", task={}, plan=plan, blackboard={}, toolbelt=belt, rules=rules, skill="", settings=None,
                       provider=None, attempt=1, feedback=[], use_fallback=False, cancel=threading.Event(), deadline=time.time() + 30,
                       emit=lambda *_a: None)
    out = AudioAnalyst().run(ctx)

    grid = project.load_beats(music.asset_id)
    assert grid and abs(grid.bpm - 120) < 2
    assert any("beat grid" in n for n in out.decision_notes)
    gate = GATES["beat_grid_valid"](GateContext(project=project, task={}, plan_before=plan, plan_after=plan, output=out, rules=rules, assets={}, transcripts={}))
    assert gate.status == "passed"
    errs = [min(abs(b - t) for b in grid.beats_ms) for t in truth]
    assert max(errs) <= 40


# ------------------------------------------------------------------ beat-aware cutting (fine_cutter v0.2)
class _StubProject:
    def __init__(self, assets, transcript, grid, silences=()):
        self._assets, self._tr, self._grid, self._sil = assets, transcript, grid, list(silences)

    def assets(self):
        return self._assets

    def asset(self, aid):
        return next(a for a in self._assets if a.asset_id == aid)

    def transcripts(self):
        return {self._tr.asset_id: self._tr}

    def load_beats(self, aid):
        return self._grid if aid == self._grid.asset_id else None

    def load_silences(self, aid):
        return self._sil


def _cutting_fixture(cut3_out=8060):
    foot = MediaAsset(asset_id="foot", original_filename="f.mp4", relative_path="assets/originals/f.mp4", sha256="0",
                      duration_ms=12000, width=1080, height=1920, fps_num=30, has_audio=True)
    music = MediaAsset(asset_id="mus", original_filename="m.wav", relative_path="assets/originals/m.wav", sha256="0",
                       role="music", duration_ms=20000, has_audio=True, has_video=False)
    words = [(200, 700), (900, 1300), (1500, 1900), (3100, 3400), (3500, 3800), (3850, 3950), (6150, 6500), (7000, 7500),
             (9200, 9600), (9800, 10200)]
    tr = Transcript(asset_id="foot", language="en", words=[Word(text=f"w{i}", start_ms=a, end_ms=b) for i, (a, b) in enumerate(words)])
    grid = BeatGrid(asset_id="mus", bpm=120.0, beats_ms=list(range(0, 20001, 500)), provider="onset_dp", confidence=0.9)
    plan = EditPlan(project_id="p", clips=[
        Clip(id="c1", asset_id="foot", src_in_ms=0, src_out_ms=2050),
        Clip(id="c2", asset_id="foot", src_in_ms=3000, src_out_ms=5000),
        Clip(id="c3", asset_id="foot", src_in_ms=6000, src_out_ms=cut3_out),
        Clip(id="c4", asset_id="foot", src_in_ms=9000, src_out_ms=10500),
    ])
    return plan, _StubProject([foot, music], tr, grid)


def _run_cutter(plan, project, directives=None):
    rules = get_registry().get("fine_cutter").rules
    ctx = AgentContext(project=project, run_id="r", task={"objective": {"directives": directives or [{"change_type": "timing.beat_sync", "params": {}}]}},
                       plan=plan, blackboard={}, toolbelt=None, rules=rules, skill="", settings=None, provider=None, attempt=1, feedback=[],
                       use_fallback=False, cancel=threading.Event(), deadline=time.time() + 30, emit=lambda *_a: None)
    out = FineCutter().run(ctx)
    octx = OpContext(assets={a.asset_id: a for a in project.assets()}, transcripts=project.transcripts(), actor="ai")
    after = plan
    for op in out.ops:
        after, _msg, _w = execute(after, op["tool"], op["params"], octx)
    return out, after, rules


def _gate(name, rules, plan, project, out):
    return GATES[name](GateContext(project=project, task={}, plan_before=plan, plan_after=plan, output=out, rules=rules, assets={}, transcripts={}))


def test_beat_sync_moves_hard_cuts_onto_the_pulse_and_the_gate_measures_it():
    plan, project = _cutting_fixture()
    before_words = len(timeline_words(plan, project.transcripts()))
    out, after, rules = _run_cutter(plan, project)
    cuts = [a.tl_end_ms for a, b in zip(layout(after), layout(after)[1:])]
    beats = set(project.load_beats("mus").beats_ms)
    assert cuts == [2000, 4000, 6000] and all(c in beats for c in cuts)
    assert len(out.data["beat_sync"]) == 3 and max(abs(m["error_ms"]) for m in out.data["beat_sync"]) <= 40
    assert len(timeline_words(after, project.transcripts())) == before_words
    assert _gate("beat_aligned_cuts", rules, after, project, out).status == "passed"
    qa = CHECKS["beat_aligned_cuts"](CheckContext(project=project, plan=after, manifest={}, qc={}, probe={}, transcripts={}), {"tolerance_ms": 40})
    assert qa.status == "passed" and "worst cut 0 ms" in qa.measured


def test_beat_sync_never_cuts_into_a_word_and_says_so():
    plan, project = _cutting_fixture()  # c3 ends 60 ms past the beat
    project._tr.words.append(Word(text="late", start_ms=7990, end_ms=8030))  # only 30 ms of silence after this word
    out, after, rules = _run_cutter(plan, project)
    cut3 = layout(after)[2].tl_end_ms
    assert cut3 == 6060 and next(c for c in after.clips if c.id == "c3").src_out_ms == 8060
    assert not any(m["clip_id"] == "c3" for m in out.data["beat_sync"]) and "left where speech needed them" in " ".join(out.decision_notes)
    qa = CHECKS["beat_aligned_cuts"](CheckContext(project=project, plan=after, manifest={}, qc={}, probe={}, transcripts={}), {"tolerance_ms": 40})
    assert qa.status == "failed"


def test_beat_sync_is_honest_without_a_pulse():
    plan, project = _cutting_fixture()
    project._grid = BeatGrid(asset_id="mus", provider="none")
    out, after, rules = _run_cutter(plan, project)
    assert out.ops == [] and out.data["beat_sync"] == [] and "no measured music pulse" in out.decision_notes[0]
    assert _gate("beat_aligned_cuts", rules, after, project, out).status == "skipped"


def test_revision_recognises_beat_requests():
    assert {d.change_type for d in classify("cut on the beat")[0]} == {"timing.beat_sync"}
    assert {d.change_type for d in classify("beat-sync the cuts to the music")[0]} == {"timing.beat_sync"}
    assert "timing.beat_sync" not in {d.change_type for d in classify("the story beats feel slow")[0]}


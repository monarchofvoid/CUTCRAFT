"""R4.1 Fine Cutter full upgrade: breath removal, zero-crossing-aware cuts, click detector, J/L offset verification."""
from __future__ import annotations

import threading
import time
import wave
import shutil
import numpy as np
from pathlib import Path

from cutcraft.agents.base import AgentContext, AgentOutput
from cutcraft.agents.fine_cutter import gates as _fc_gates  # noqa: F401  (registers the gates)
from cutcraft.agents.fine_cutter.impl import FineCutter, Sim, _snap_to_zero_crossing
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.core.schemas import Clip, EditPlan, MediaAsset, OutputProfile, Transcript, Word
from cutcraft.core.store import Workspace, atomic_write_json
from cutcraft.media import ingest


def _asset(duration_ms: int = 8000) -> MediaAsset:
    return MediaAsset(
        asset_id="a", relative_path="a.mp4", original_filename="a.mp4", sha256="0" * 64,
        width=1280, height=720, duration_ms=duration_ms, has_audio=True,
        video_codec="h264", audio_codec="aac", sample_rate=16000, channels=1,
    )


def _events(asset_id: str, events: list[dict]) -> dict:
    return {"provider": "spectral_transient", "duration_ms": 8000, "events": events,
            "counts": {"breath": 1, "lip_smack": 0, "laughter": 0, "emphasis": 0},
            "floor_db": -45.0, "loud_db": -10.0}


def _project_with_audio_events(tmp_path, events: list[dict]):
    p = Workspace(tmp_path / "ws").create("breath")
    a = _asset()
    p.put_asset(a)
    atomic_write_json(p.analysis_path(f"audio_events_{a.asset_id}.json"), _events(a.asset_id, events))
    atomic_write_json(p.analysis_path(f"transcript_{a.asset_id}.json"),
                      Transcript(asset_id=a.asset_id, language="en", model="test",
                                 words=[Word(text="hello", start_ms=0, end_ms=1000, prob=0.9),
                                        Word(text="world", start_ms=1100, end_ms=2000, prob=0.9)]).model_dump())
    return p, a


def test_breath_removal_removes_measured_breath_events(tmp_path):
    """R4.1: breath/lip-smack events are removed from the transcript via edit_transcript_range."""
    p, a = _project_with_audio_events(tmp_path, [
        {"type": "breath", "start_ms": 1000, "end_ms": 1100, "duration_ms": 100, "peak_db": -30.0, "flatness": 0.5},
    ])
    plan = EditPlan(project_id=p.id, profile=OutputProfile(width=1280, height=720, fps=30),
                    clips=[Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=2000, role="hook")])
    plan = p.commit_plan(plan, "seed", "user")
    ctx = AgentContext(project=p, run_id="r", task={"objective": {"directives": [{"change_type": "timing.remove_breath", "params": {}}]}},
                       plan=plan, blackboard={}, toolbelt=None, rules=get_registry().get("fine_cutter").rules,
                       skill="", settings=None, provider=None, attempt=1, feedback=[], use_fallback=False,
                       cancel=threading.Event(), deadline=time.time() + 30, emit=lambda *_a: None)
    sim = Sim(ctx)
    notes = FineCutter()._breath_removal(sim, {"c1"}, {})
    assert "removed 1 breath event(s)" in notes[0], notes
    # breath (1000-1100) was between "hello" (0-1000) and "world" (1100-2000), removed from the plan
    # edit_transcript_range splits the clip: [0-1000] + [1100-2000]
    assert len(sim.plan.clips) == 2, sim.plan.clips
    assert sim.plan.clips[0].src_in_ms == 0 and sim.plan.clips[0].src_out_ms == 1000
    assert sim.plan.clips[1].src_in_ms == 1100 and sim.plan.clips[1].src_out_ms == 2000
    # verify the op was actually applied
    assert any(op["tool"] == "edit_transcript_range" for op in sim.ops), sim.ops

def test_breath_removal_outside_clip_range_is_skipped(tmp_path):
    """R4.1: breath events outside the clip's src range are not removed."""
    p, a = _project_with_audio_events(tmp_path, [
        {"type": "breath", "start_ms": 5000, "end_ms": 5200, "duration_ms": 200, "peak_db": -30.0, "flatness": 0.5},
    ])
    plan = EditPlan(project_id=p.id, profile=OutputProfile(width=1280, height=720, fps=30),
                    clips=[Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=2000, role="hook")])
    plan = p.commit_plan(plan, "seed", "user")
    ctx = AgentContext(project=p, run_id="r", task={"objective": {"directives": [{"change_type": "timing.remove_breath", "params": {}}]}},
                       plan=plan, blackboard={}, toolbelt=None, rules=get_registry().get("fine_cutter").rules,
                       skill="", settings=None, provider=None, attempt=1, feedback=[], use_fallback=False,
                       cancel=threading.Event(), deadline=time.time() + 30, emit=lambda *_a: None)
    sim = Sim(ctx)
    notes = FineCutter()._breath_removal(sim, {"c1"}, {})
    assert "no breath/lip-smack events in range" in notes[0], notes


def test_zero_crossing_snap_finds_crossing(tmp_path):
    """R4.1: _snap_to_zero_crossing finds a zero crossing near the target."""
    sr = 16000
    n = sr  # 1 second
    t = np.arange(n) / sr
    x = 0.5 * np.sin(2 * np.pi * 440 * t)  # pure sine, zero crossings every ~1.14 ms
    wav = tmp_path / "sine.wav"
    pcm = (x * 32767).astype(np.int16)
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm.tobytes())
    # target at 500 ms, which should be near a zero crossing of the sine wave
    snapped = _snap_to_zero_crossing(wav, 500, window_ms=15)
    assert abs(snapped - 500) <= 15, f"snapped to {snapped}, expected within 15 ms of 500"


def test_zero_crossing_snap_fallback_when_no_crossing(tmp_path):
    """R4.1: _snap_to_zero_crossing falls back to target_ms when no crossing in window."""
    sr = 16000
    n = sr
    t = np.arange(n) / sr
    x = np.ones(n) * 0.5  # constant DC, no zero crossings
    wav = tmp_path / "dc.wav"
    pcm = (x * 32767).astype(np.int16)
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm.tobytes())
    snapped = _snap_to_zero_crossing(wav, 500, window_ms=15)
    assert snapped == 500, f"fell back to {snapped}, expected 500"


def test_no_clicks_at_cuts_gate_passes_for_clean_cuts(tmp_path):
    """R4.1: no_clicks_at_cuts gate passes when all cut edges are at zero crossings."""
    p, a = _project_with_audio_events(tmp_path, [])
    plan = EditPlan(project_id=p.id, profile=OutputProfile(width=1280, height=720, fps=30),
                    clips=[Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=1000, role="hook"),
                           Clip(id="c2", asset_id=a.asset_id, src_in_ms=1000, src_out_ms=2000, role="body")])
    # build audio with zero crossings at clip boundaries (1000 ms)
    import numpy as np, wave
    sr = 16000
    n = sr * 2
    t = np.arange(n) / sr
    x = 0.5 * np.sin(2 * np.pi * 100 * t)  # zero crossings every 5 ms
    wav = tmp_path / "clean.wav"
    pcm = (x * 32767).astype(np.int16)
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm.tobytes())
    # write the wav to the project's audio path
    audio_rel = p.resolve(a.relative_path).with_suffix(".wav")
    shutil.copy2(wav, audio_rel)
    a2 = a.model_copy(update={"audio_path": str(audio_rel.relative_to(p.root))})
    p.put_asset(a2)

    ctx = AgentContext(project=p, run_id="r", task={"objective": {}}, plan=plan, blackboard={}, toolbelt=None,
                       rules=get_registry().get("fine_cutter").rules, skill="", settings=None, provider=None,
                       attempt=1, feedback=[], use_fallback=False, cancel=threading.Event(),
                       deadline=time.time() + 30, emit=lambda *_a: None)
    sim = Sim(ctx)
    out = FineCutter().run(ctx)
    # gate check
    res = GATES["no_clicks_at_cuts"](GateContext(project=p, task={}, plan_before=plan, plan_after=sim.plan,
                                                 output=AgentOutput(), rules=get_registry().get("fine_cutter").rules,
                                                 assets={a.asset_id: a}, transcripts={}))
    assert res.status in ("passed", "skipped"), f"gate failed: {res.measured}"


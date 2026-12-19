"""Phase 2 - multicam: audio sync, speaker-driven angle switching, and the assembler gates."""
import json
import threading
import time

import pytest
import numpy as np

from cutcraft import demo
from cutcraft.agents.assembler import gates as _assembler_gates  # noqa: F401  (registers the gates)
from cutcraft.agents.assembler.impl import Assembler
from cutcraft.agents.base import AgentContext
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.analysis.pipeline import stage_derive
from cutcraft.core.ops import OpContext, execute
from cutcraft.core.schemas import Clip, Diarisation, EditPlan, FaceBox, FaceTrack, SpeakerTurn
from cutcraft.core.store import Workspace
from cutcraft.media import ingest
from cutcraft.media.ffmpeg import ffmpeg
from cutcraft.media.multicam import active_speaker, align, camera_speaker, map_speakers
from cutcraft.orchestrator.master import build_run

RULES = {"min_sync_confidence": 0.6, "switch_tolerance_ms": 300, "min_shot_ms": 1200, "wide_shot_every_ms": 15000, "wide_shot_ms": 1200,
         "breath_snap_ms": 150, "speaker_cover": 0.6, "speaker_exclude_cover": 0.4}


def _delayed(src, out, ms):
    ffmpeg(["-y", "-i", str(src), "-af", f"adelay={ms}:all=1", "-c:v", "copy", "-c:a", "aac", str(out)])
    return out


def _burst_wav(path, delay_ms=0, seconds=12, seed=0):
    """Non-periodic speech-like audio: irregular noise bursts both microphones would hear."""
    import wave

    sr, rng = 16000, np.random.default_rng(seed)
    n = sr * seconds
    env = np.zeros(n)
    for _ in range(60):
        i = int(rng.uniform(0, seconds - 0.4) * sr)
        env[i : i + int(rng.uniform(0.08, 0.3) * sr)] += rng.uniform(0.4, 1.0)
    x = (rng.standard_normal(n) * 0.01 + env * rng.standard_normal(n)) * 0.1
    d = int(delay_ms / 1000 * sr)
    y = np.concatenate([np.zeros(d), x[: n - d]]) if d else x
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((y / (np.abs(y).max() + 1e-9) * 0.9 * 32767).astype(np.int16).tobytes())
    return path


def _two_cameras(tmp_path, name="mc"):
    """One real video and a real copy of it whose audio is 1.5 s late."""
    src = demo.make_sample(tmp_path / "src", slot_s=2)
    p = Workspace(tmp_path / "ws").create(name)
    ref = ingest.ingest_file(p, src, src.name, move=False)
    cam = ingest.ingest_file(p, _delayed(src, tmp_path / "src" / "cam_b.mp4", 1500), "cam_b.mp4", move=False)
    for a in (ref, cam):
        stage_derive(p, p.asset(a.asset_id))
    return p, p.asset(ref.asset_id), p.asset(cam.asset_id)


def _write_faces(p, asset_id, boxes):
    d = {"provider": "yunet", "tracks": [FaceTrack(track_id="t1", asset_id=asset_id, boxes=boxes).model_dump()]}
    p.analysis_path(f"faces_{asset_id}.json").write_text(json.dumps(d), encoding="utf-8")


def _write_diar(p, asset_id, turns):
    full = [SpeakerTurn(speaker=s, start_ms=a, end_ms=b) for s, a, b in turns]
    d = Diarisation(asset_id=asset_id, provider="mfcc", speakers=sorted({t.speaker for t in full}), turns=full)
    p.analysis_path(f"diar_{asset_id}.json").write_text(json.dumps(d.model_dump()), encoding="utf-8")


def _ctx(plan, project):
    return AgentContext(project=project, run_id="r", task={}, plan=plan, blackboard={}, toolbelt=None, rules=RULES, skill="", settings=None,
                        provider=None, attempt=1, feedback=[], use_fallback=False, cancel=threading.Event(), deadline=time.time() + 30,
                        emit=lambda *_a: None)


def _apply(plan, assets, out):
    ctx = OpContext(assets={a.asset_id: a for a in assets}, transcripts={}, actor="ai")
    for op in out.ops:
        plan, _m, _w = execute(plan, op["tool"], op["params"], ctx)
    return plan


def _gate(name, plan, project):
    return GATES[name](GateContext(project=project, task={}, plan_before=plan, plan_after=plan, output=None, rules=RULES, assets={}, transcripts={}))


# ------------------------------------------------------------------------------------------------ sync
def test_sync_recovers_a_known_offset_and_groups_the_angles(tmp_path, env):
    from types import SimpleNamespace

    from cutcraft.media.multicam import detect_multicam

    class Project:
        def __init__(self, assets):
            self._assets = assets

        def footage(self):
            return self._assets

        def resolve(self, path):
            from pathlib import Path

            return Path(path)

    ref = SimpleNamespace(asset_id="ref", audio_path=str(_burst_wav(tmp_path / "ref.wav", seed=1)))
    cam = SimpleNamespace(asset_id="cam", audio_path=str(_burst_wav(tmp_path / "cam.wav", delay_ms=1500, seed=1)))
    groups = detect_multicam(Project([ref, cam]))
    assert len(groups) == 1 and groups[0].reference_asset_id == "ref"
    found = groups[0].cameras[1]
    assert (found.asset_id, found.start_ms) == ("cam", pytest.approx(1500, abs=100))
    assert found.sync_confidence >= 0.6
    assert align(np.zeros(0, "float32"), np.zeros(0, "float32")) == (0, 0.0)


# ------------------------------------------------------------------------------------------------ mapping / choice
def test_local_speaker_labels_are_mapped_and_one_camera_is_tied_to_one_speaker():
    master = Diarisation(asset_id="r", turns=[SpeakerTurn(speaker="S1", start_ms=0, end_ms=2000), SpeakerTurn(speaker="S2", start_ms=2000, end_ms=4000)])
    local = Diarisation(asset_id="c", turns=[SpeakerTurn(speaker="X", start_ms=0, end_ms=2000), SpeakerTurn(speaker="Y", start_ms=2000, end_ms=4000)])
    assert map_speakers(local, 0, master) == {"X": "S1", "Y": "S2"}
    assert active_speaker(master, 2100, 3900) == "S2"
    faces = [FaceTrack(track_id="t", asset_id="c", boxes=[FaceBox(t_ms=2100, x=0.5, y=0.5), FaceBox(t_ms=3900, x=0.5, y=0.5)])]
    assert camera_speaker(local, faces, 0, master, RULES) == "S2"


# ------------------------------------------------------------------------------------------------ assembler + gates
def test_assembler_switches_to_the_speaker_camera_and_both_gates_pass(tmp_path, env):
    p, ref, cam = _two_cameras(tmp_path, "mc2")
    # reference: S1 at 0-2 s and 4-6 s, S2 at 2-4 s and 6-8 s (the whole conversation)
    _write_diar(p, ref.asset_id, [("S1", 0, 2000), ("S2", 2000, 4000), ("S1", 4000, 6000), ("S2", 6000, 8000)])
    _write_diar(p, cam.asset_id, [("B", 0, 2000), ("A", 2000, 4000), ("B", 4000, 6000), ("A", 6000, 8000)])  # camera B labels speakers the other way round
    _write_faces(p, ref.asset_id, [FaceBox(t_ms=t, x=0.5, y=0.5) for t in (500, 1500, 4500, 5500)])
    _write_faces(p, cam.asset_id, [FaceBox(t_ms=t, x=0.5, y=0.5) for t in (2500, 3500, 6500, 7500)])
    p.analysis_path("multicam.json").write_text(json.dumps({"signature": "", "groups": [{
        "group_id": f"mc_{ref.asset_id}", "reference_asset_id": ref.asset_id,
        "cameras": [{"asset_id": ref.asset_id, "start_ms": 0, "sync_confidence": 0.0},
                    {"asset_id": cam.asset_id, "start_ms": 0, "sync_confidence": 0.9}]}]}), encoding="utf-8")
    plan = EditPlan(project_id=p.id, clips=[Clip(id=f"c{i + 1}", asset_id=ref.asset_id, src_in_ms=i * 2000, src_out_ms=(i + 1) * 2000) for i in range(4)])
    out = Assembler().run(_ctx(plan, p))
    assert [o["tool"] for o in out.ops] == ["set_clip_source", "set_clip_source"]
    new = _apply(plan, [ref, cam], out)
    assert [c.asset_id for c in new.clips] == [ref.asset_id, cam.asset_id, ref.asset_id, cam.asset_id]
    assert [(c.src_in_ms, c.src_out_ms) for c in new.clips] == [(0, 2000), (2000, 4000), (4000, 6000), (6000, 8000)]
    assert _gate("multicam_synced", new, p).status == "passed"
    g = _gate("angle_switches_on_turns", new, p)
    assert g.status == "passed" and "0 ms" in (g.measured or "")


def test_assembler_holds_the_angle_when_no_camera_can_be_shown_to_have_the_speaker(tmp_path, env):
    p, ref, cam = _two_cameras(tmp_path, "mc3")
    _write_diar(p, ref.asset_id, [("S1", 0, 3000), ("S2", 3000, 6000)])
    _write_faces(p, ref.asset_id, [FaceBox(t_ms=t, x=0.5, y=0.5) for t in (500, 1500, 4500, 5500)])  # a wide shot sees both, always
    p.analysis_path("multicam.json").write_text(json.dumps({"signature": "", "groups": [{
        "group_id": f"mc_{ref.asset_id}", "reference_asset_id": ref.asset_id,
        "cameras": [{"asset_id": ref.asset_id, "start_ms": 0, "sync_confidence": 0.0}]}]}), encoding="utf-8")
    plan = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=ref.asset_id, src_in_ms=2000, src_out_ms=4000)])
    out = Assembler().run(_ctx(plan, p))
    assert out.ops == [] and _gate("multicam_synced", plan, p).status == "skipped"
    assert _gate("angle_switches_on_turns", plan, p).status == "skipped"


def test_weak_sync_fails_the_sync_gate(tmp_path, env):
    p, ref, cam = _two_cameras(tmp_path, "mc4")
    p.analysis_path("multicam.json").write_text(json.dumps({"signature": "", "groups": [{
        "group_id": f"mc_{ref.asset_id}", "reference_asset_id": ref.asset_id,
        "cameras": [{"asset_id": ref.asset_id, "start_ms": 0, "sync_confidence": 0.0},
                    {"asset_id": cam.asset_id, "start_ms": 0, "sync_confidence": 0.2}]}]}), encoding="utf-8")
    plan = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=cam.asset_id, src_in_ms=0, src_out_ms=2000)])
    g = _gate("multicam_synced", plan, p)
    assert g.status == "failed" and "0.20" in (g.measured or "")


# ------------------------------------------------------------------------------------------------ scheduling
def _mc_file(p, ref, cams):
    p.analysis_path("multicam.json").write_text(json.dumps({"signature": "", "groups": [{
        "group_id": f"mc_{ref.asset_id}", "reference_asset_id": ref.asset_id, "cameras": cams}]}), encoding="utf-8")


def test_assembler_splits_inside_a_long_clip_and_switches_on_turns(tmp_path, env):
    p, ref, cam = _two_cameras(tmp_path, "mc5")
    _write_diar(p, ref.asset_id, [("S1", 0, 2000), ("S2", 2000, 4000), ("S1", 4000, 6000), ("S2", 6000, 8000)])
    _write_diar(p, cam.asset_id, [("B", 0, 2000), ("A", 2000, 4000), ("B", 4000, 6000), ("A", 6000, 8000)])
    _write_faces(p, ref.asset_id, [FaceBox(t_ms=t, x=0.5, y=0.5) for t in (500, 1500, 4500, 5500)])
    _write_faces(p, cam.asset_id, [FaceBox(t_ms=t, x=0.5, y=0.5) for t in (2500, 3500, 6500, 7500)])
    _mc_file(p, ref, [{"asset_id": ref.asset_id, "start_ms": 0, "sync_confidence": 0.0},
                      {"asset_id": cam.asset_id, "start_ms": 0, "sync_confidence": 0.9}])
    plan = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=ref.asset_id, src_in_ms=0, src_out_ms=8000)])
    out = Assembler().run(_ctx(plan, p))
    assert out.data["splits"] == 3 and out.data["switches"] == 2
    new = _apply(plan, [ref, cam], out)
    assert [c.asset_id for c in new.clips] == [ref.asset_id, cam.asset_id, ref.asset_id, cam.asset_id]
    assert [(c.src_in_ms, c.src_out_ms) for c in new.clips] == [(0, 2000), (2000, 4000), (4000, 6000), (6000, 8000)]
    assert _gate("angle_switches_on_turns", new, p).status == "passed"
    g = GATES["min_shot_length"](GateContext(project=p, task={}, plan_before=plan, plan_after=new, output=out, rules=RULES, assets={}, transcripts={}))
    assert g.status == "passed" and "2000 ms" in (g.measured or "")


def test_short_turns_hold_the_angle_and_the_min_shot_gate_catches_a_seeded_short_shot(tmp_path, env):
    p, ref, cam = _two_cameras(tmp_path, "mc6")
    _write_diar(p, ref.asset_id, [("S1", 0, 3000), ("S2", 3000, 3800), ("S1", 3800, 8000)])
    _write_diar(p, cam.asset_id, [("A", 0, 3000), ("B", 3000, 3800), ("A", 3800, 8000)])
    _write_faces(p, ref.asset_id, [FaceBox(t_ms=t, x=0.5, y=0.5) for t in (500, 1500, 2500, 5000, 6500, 7500)])
    _write_faces(p, cam.asset_id, [FaceBox(t_ms=t, x=0.5, y=0.5) for t in (3200, 3600)])
    _mc_file(p, ref, [{"asset_id": ref.asset_id, "start_ms": 0, "sync_confidence": 0.0},
                      {"asset_id": cam.asset_id, "start_ms": 0, "sync_confidence": 0.9}])
    plan = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=ref.asset_id, src_in_ms=0, src_out_ms=8000)])
    out = Assembler().run(_ctx(plan, p))
    assert out.ops == [] and out.data["switches"] == 0 and out.data["splits"] == 0   # the 800 ms turn is absorbed
    before = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=ref.asset_id, src_in_ms=0, src_out_ms=2000)])
    short = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=ref.asset_id, src_in_ms=0, src_out_ms=800)])
    g = GATES["min_shot_length"](GateContext(project=p, task={}, plan_before=before, plan_after=short, output=None, rules=RULES, assets={}, transcripts={}))
    assert g.status == "failed" and "under 1200 ms" in (g.measured or "")


def test_angle_change_snaps_onto_a_measured_breath_edge(tmp_path, env):
    p, ref, cam = _two_cameras(tmp_path, "mc7")
    _write_diar(p, ref.asset_id, [("S1", 0, 3000), ("S2", 3000, 6000)])
    _write_diar(p, cam.asset_id, [("A", 0, 3000), ("B", 3000, 6000)])
    _write_faces(p, ref.asset_id, [FaceBox(t_ms=t, x=0.5, y=0.5) for t in (500, 1500, 2500)])
    _write_faces(p, cam.asset_id, [FaceBox(t_ms=t, x=0.5, y=0.5) for t in (3500, 4500, 5500)])
    _mc_file(p, ref, [{"asset_id": ref.asset_id, "start_ms": 0, "sync_confidence": 0.0},
                      {"asset_id": cam.asset_id, "start_ms": 0, "sync_confidence": 0.9}])
    p.analysis_path(f"audio_events_{ref.asset_id}.json").write_text(json.dumps({"provider": "test", "events": [{"type": "breath", "start_ms": 2920, "end_ms": 3100}]}), encoding="utf-8")
    plan = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=ref.asset_id, src_in_ms=0, src_out_ms=6000)])
    out = Assembler().run(_ctx(plan, p))
    new = _apply(plan, [ref, cam], out)
    assert [(c.asset_id, c.src_in_ms, c.src_out_ms) for c in new.clips] == [(ref.asset_id, 0, 2920), (cam.asset_id, 2920, 6000)]
    g = _gate("angle_switches_on_turns", new, p)
    assert g.status == "passed" and "80 ms" in (g.measured or "")


def test_wide_shot_reset_uses_a_two_face_camera_and_passes_both_gates(tmp_path, env):
    p, ref, cam = _two_cameras(tmp_path, "mc8")
    src = tmp_path / "src" / "sample_talk.mp4"
    wide = ingest.ingest_file(p, _delayed(src, tmp_path / "src" / "wide.mp4", 0), "wide.mp4", move=False)
    _write_diar(p, ref.asset_id, [("S1", 0, 4000), ("S2", 4000, 8000), ("S1", 8000, 12000), ("S2", 12000, 16000)])
    _write_diar(p, cam.asset_id, [("A", 0, 4000), ("B", 4000, 8000), ("A", 8000, 12000), ("B", 12000, 16000)])
    _write_faces(p, ref.asset_id, [FaceBox(t_ms=t, x=0.5, y=0.5) for t in (500, 1500, 2500, 3500, 8500, 9500, 10500, 11500)])
    _write_faces(p, cam.asset_id, [FaceBox(t_ms=t, x=0.5, y=0.5) for t in (4500, 5500, 6500, 7500, 12500, 13500, 14500, 15500)])
    p.analysis_path(f"faces_{wide.asset_id}.json").write_text(json.dumps({"provider": "yunet", "tracks": [
        FaceTrack(track_id="t1", asset_id=wide.asset_id, boxes=[FaceBox(t_ms=1000, x=0.3, y=0.5)]).model_dump(),
        FaceTrack(track_id="t2", asset_id=wide.asset_id, boxes=[FaceBox(t_ms=1000, x=0.7, y=0.5)]).model_dump()]}), encoding="utf-8")
    _mc_file(p, ref, [{"asset_id": ref.asset_id, "start_ms": 0, "sync_confidence": 0.0},
                      {"asset_id": cam.asset_id, "start_ms": 0, "sync_confidence": 0.9},
                      {"asset_id": wide.asset_id, "start_ms": 0, "sync_confidence": 0.8}])
    rules = {**RULES, "wide_shot_every_ms": 8000}
    plan = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=ref.asset_id, src_in_ms=0, src_out_ms=16000)])
    ctx = AgentContext(project=p, run_id="r", task={}, plan=plan, blackboard={}, toolbelt=None, rules=rules, skill="", settings=None,
                       provider=None, attempt=1, feedback=[], use_fallback=False, cancel=threading.Event(), deadline=time.time() + 30,
                       emit=lambda *_a: None)
    out = Assembler().run(ctx)
    assert out.data["wide_shots"] == 1 and out.data["splits"] == 4
    new = _apply(plan, [ref, cam, wide], out)
    assert [c.asset_id for c in new.clips] == [ref.asset_id, cam.asset_id, wide.asset_id, ref.asset_id, cam.asset_id]
    assert (new.clips[2].src_in_ms, new.clips[2].src_out_ms) == (8000, 9200)
    g1 = GATES["angle_switches_on_turns"](GateContext(project=p, task={}, plan_before=plan, plan_after=new, output=out, rules=rules, assets={}, transcripts={}))
    g2 = GATES["min_shot_length"](GateContext(project=p, task={}, plan_before=plan, plan_after=new, output=out, rules=rules, assets={}, transcripts={}))
    assert g1.status == "passed" and g2.status == "passed" and "1200 ms" in (g2.measured or "")


def test_the_template_adds_the_assembler_only_when_there_are_two_cameras(tmp_path, env):
    from cutcraft.config import Settings

    settings = Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock")
    src = demo.make_sample(tmp_path / "src", slot_s=2)
    one = Workspace(tmp_path / "ws").create("one")
    ingest.ingest_file(one, src, src.name, move=False)
    assert "assembler" not in [t.agent for t in build_run(one, get_registry(), settings, brief="x").tasks]
    two = Workspace(tmp_path / "ws").create("two")
    ingest.ingest_file(two, src, src.name, move=False)
    ingest.ingest_file(two, _delayed(src, tmp_path / "src" / "cam_b.mp4", 100), "cam_b.mp4", move=False)
    run = build_run(two, get_registry(), settings, brief="x")
    assert [t.agent for t in run.tasks].index("assembler") == [t.agent for t in run.tasks].index("fine_cutter") + 1
    framer = next(t for t in run.tasks if t.agent == "framer")
    assert "t06a" in framer.depends_on

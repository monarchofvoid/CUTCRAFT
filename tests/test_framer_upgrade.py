"""Wave B framer upgrade: tracker identity, One-Euro smoothing, headroom/lead-room safe area, scene-cut resets,
multi-person wide framing and Brain-requested emphasis punch-ins."""
import json
import threading
import time

import pytest

from cutcraft.agents.base import AgentContext, AgentOutput
from cutcraft.agents.framer import gates as _framer_gates  # noqa: F401  (registers the gates)
from cutcraft.agents.framer.impl import _focus_point, _one_euro, plan_path
from cutcraft.agents.framer.impl import Framer
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.core.ops import OpContext
from cutcraft.core.schemas import (Clip, CropKey, CropSpec, EditPlan, FaceBox, FaceTrack, MediaAsset, OutputProfile, Scene,
                                   Transcript, Word)
from cutcraft.core.store import Workspace
from cutcraft.core.txn import execute_batch
from cutcraft.intent.revision import classify
from cutcraft.media.faces import _assign_frame

RULES = get_registry().get("framer").rules


def _asset(width=1280, height=720, duration_ms=8000):
    return MediaAsset(asset_id="a", relative_path="x.mp4", original_filename="x.mp4", sha256="0" * 64,
                      width=width, height=height, duration_ms=duration_ms, has_audio=False)


class Stub:
    def __init__(self, asset, tracks=None, scenes=None, diarisation=None):
        self._asset, self.tracks, self.scenes, self._d = asset, tracks or [], scenes or [], diarisation

    def load_faces(self, asset_id):
        return ("yunet" if self.tracks else "none"), self.tracks

    def asset(self, asset_id):
        return self._asset

    def load_scenes(self):
        return self.scenes

    def load_diarisation(self, asset_id):
        return self._d


def _ctx(plan, project, objective=None, rules=RULES):
    return AgentContext(project=project, run_id="r", task={"objective": objective or {}}, plan=plan, blackboard={}, toolbelt=None,
                        rules=rules, skill="", settings=None, provider=None, attempt=1, feedback=[], use_fallback=False,
                        cancel=threading.Event(), deadline=time.time() + 30, emit=lambda *_a: None)


def _gate(name, plan, project, rules=RULES, output=None):
    return GATES[name](GateContext(project=project, task={}, plan_before=plan, plan_after=plan, output=output, rules=rules,
                                   assets={}, transcripts={}))


def _faces(x, y=0.5, t0=0, t1=8000, step=400, w=0.15, h=0.3, track_id="t"):
    return FaceTrack(track_id=track_id, asset_id="a",
                     boxes=[FaceBox(t_ms=t, x=x, y=y, w=w, h=h, score=0.9) for t in range(t0, t1 + 1, step)])


# ------------------------------------------------------------------ tracker identity
def test_tracker_assigns_one_detection_per_track_and_never_swallows_a_new_face():
    track = {"boxes": [FaceBox(t_ms=0, x=0.2, y=0.5, w=0.2, h=0.3), FaceBox(t_ms=100, x=0.25, y=0.5, w=0.2, h=0.3)]}
    tracks = [track]
    _assign_frame(tracks, [FaceBox(t_ms=200, x=0.30, y=0.5, w=0.2, h=0.3),
                           FaceBox(t_ms=200, x=0.34, y=0.5, w=0.2, h=0.3)], 100)
    assert [b.x for b in tracks[0]["boxes"]] == [0.2, 0.25, 0.30]
    assert len(tracks) == 2 and [b.x for b in tracks[1]["boxes"]] == [0.34]


def test_tracker_uses_motion_prediction_to_keep_identities_across_moving_people():
    tracks = [{"boxes": [FaceBox(t_ms=0, x=0.2, y=0.5, w=0.2, h=0.3), FaceBox(t_ms=100, x=0.3, y=0.5, w=0.2, h=0.3)]},
              {"boxes": [FaceBox(t_ms=0, x=0.8, y=0.5, w=0.2, h=0.3), FaceBox(t_ms=100, x=0.7, y=0.5, w=0.2, h=0.3)]}]
    # detections arrive in the opposite order; predicted positions are 0.4 and 0.6
    _assign_frame(tracks, [FaceBox(t_ms=200, x=0.6, y=0.5, w=0.2, h=0.3),
                           FaceBox(t_ms=200, x=0.4, y=0.5, w=0.2, h=0.3)], 100)
    assert [b.x for b in tracks[0]["boxes"]] == [0.2, 0.3, 0.4]
    assert [b.x for b in tracks[1]["boxes"]] == [0.8, 0.7, 0.6]


# ------------------------------------------------------------------ One-Euro + safe area
def test_one_euro_smooths_jitter_and_adapts_quickly_to_real_motion():
    ts = [i * 400 for i in range(12)]
    jitter = [0.5 + (0.015 if i % 2 else -0.015) for i in range(12)]
    smooth = _one_euro(ts, jitter, RULES["one_euro_min_cutoff"], RULES["one_euro_beta"], RULES["one_euro_d_cutoff"])
    assert max(smooth[1:]) - min(smooth[1:]) < 0.025  # +-0.015 jitter damped well below half its range
    step = [0.2] * 8 + [0.8] * 4
    adapted = _one_euro(ts, step, RULES["one_euro_min_cutoff"], RULES["one_euro_beta"], RULES["one_euro_d_cutoff"])
    assert adapted[8] - adapted[7] > 0.35  # speed-adaptive cutoff follows a real move at once


def test_focus_point_adds_headroom_and_lead_room_inside_the_safe_area():
    frame, aspect, zoom = (720, 1280), 1080 / 1920, 1.5
    fx, fy = _focus_point(0.5, 0.5, 0.15, 0.2, 0.3, RULES, frame, aspect, zoom)
    assert fx > 0.54 and fy < 0.45  # lead room ahead of motion, headroom above the face
    still_x, _still_y = _focus_point(0.5, 0.5, 0.0, 0.2, 0.3, RULES, frame, aspect, zoom)
    assert still_x == pytest.approx(0.5, abs=1e-6)
    edge_x, _edge_y = _focus_point(0.9, 0.5, 0.0, 0.2, 0.3, RULES, frame, aspect, zoom)
    assert edge_x <= 1.0 - (480 / 720) / 2 + 1e-6  # crop stays inside the source frame


def test_subject_in_frame_measures_the_safe_area_not_just_the_crop_centre():
    plan = EditPlan(project_id="p", clips=[Clip(id="c", asset_id="a", src_in_ms=0, src_out_ms=8000,
                                                crop=CropSpec(focus_x=0.5, focus_y=0.5))])
    boxes = [FaceBox(t_ms=t, x=0.637, y=0.5, w=0.04, h=0.3, score=0.9) for t in range(0, 8001, 400)]
    project = Stub(_asset(), tracks=[FaceTrack(track_id="t", asset_id="a", boxes=boxes)])
    g = _gate("subject_in_frame", plan, project)
    assert g.status == "failed" and "0.0%" in (g.measured or "")


def test_subject_in_frame_keeps_an_unfittable_box_centred_instead_of_failing_impossible_geometry():
    # motion-fallback boxes are 0.30 wide: wider than the 0.291 vertical safe width, so they cannot sit inside it
    boxes = [FaceBox(t_ms=t, x=0.5, y=0.5, w=0.3, h=0.4, score=0.3) for t in range(0, 4001, 400)]
    project = Stub(_asset(), tracks=[FaceTrack(track_id="motion0", asset_id="a", boxes=boxes)])
    centred = EditPlan(project_id="p", clips=[Clip(id="c", asset_id="a", src_in_ms=0, src_out_ms=4000,
                                                   crop=CropSpec(focus_x=0.5, focus_y=0.5))])
    assert _gate("subject_in_frame", centred, project).status == "passed"
    off = EditPlan(project_id="p", clips=[Clip(id="c", asset_id="a", src_in_ms=0, src_out_ms=4000,
                                               crop=CropSpec(focus_x=0.85, focus_y=0.5))])
    g = _gate("subject_in_frame", off, project)
    assert g.status == "failed" and "0.0%" in (g.measured or "")
    # motion-centroid fallback boxes are blobs, not faces: only the centroid must sit in the safe area
    blob = [FaceBox(t_ms=t, x=0.5, y=0.79, w=0.3, h=0.4, score=0.3) for t in range(0, 4001, 400)]
    motion = Stub(_asset(), tracks=[FaceTrack(track_id="motion0", asset_id="a", boxes=blob)])

    class MotionStub(Stub):
        def load_faces(self, asset_id):
            return "motion", self.tracks

    centred = EditPlan(project_id="p", clips=[Clip(id="c", asset_id="a", src_in_ms=0, src_out_ms=4000,
                                                   crop=CropSpec(focus_x=0.5, focus_y=0.5))])
    assert _gate("subject_in_frame", centred, MotionStub(_asset(), tracks=motion.tracks)).status == "passed"
    assert _gate("subject_in_frame", centred, motion).status == "failed"  # a real face box hanging off the bottom fails


# ------------------------------------------------------------------ scene-cut resets
def test_path_resets_at_scene_cuts_and_the_smooth_gate_ignores_the_cut_jump():
    boxes = [FaceBox(t_ms=t, x=(0.2 + 0.1 * t / 3000 if t < 3000 else 0.8 - 0.1 * (t - 3000) / 3000),
                     y=0.5, w=0.2, h=0.3, score=0.9)
             for t in list(range(0, 3000, 200)) + list(range(3000, 6000, 200))]
    keys = plan_path(boxes, 0, 6000, RULES, "yunet", scene_cuts=[3000])
    before = [k for k in keys if k.t_ms < 3000]
    after = [k for k in keys if k.t_ms >= 3000]
    assert before[-1].t_ms == 2999 and before[-1].focus_x == pytest.approx(0.3, abs=0.05)
    assert after[0].t_ms == 3000 and after[0].focus_x == pytest.approx(0.8, abs=0.05)
    assert abs(after[0].focus_x - before[-1].focus_x) > 0.4  # fresh filter, no pull across the cut
    scenes = [Scene(scene_id="s1", asset_id="a", start_ms=0, end_ms=3000), Scene(scene_id="s2", asset_id="a", start_ms=3000, end_ms=6000)]
    plan = EditPlan(project_id="p", clips=[Clip(id="c", asset_id="a", src_in_ms=0, src_out_ms=6000, crop=CropSpec(path=keys))])
    project = Stub(_asset(), scenes=scenes)
    assert _gate("framing_smooth", plan, project).status == "passed"
    bad = EditPlan(project_id="p", clips=[Clip(id="c", asset_id="a", src_in_ms=0, src_out_ms=6000,
                                               crop=CropSpec(path=[CropKey(t_ms=0, focus_x=0.1, focus_y=0.5),
                                                                   CropKey(t_ms=400, focus_x=0.5, focus_y=0.5)]))])
    assert _gate("framing_smooth", bad, project).status == "failed"


# ------------------------------------------------------------------ multi-person wide framing
def test_two_person_shot_uses_a_wide_crop_and_resets_zoom_when_both_faces_fit():
    plan = EditPlan(project_id="p", profile=OutputProfile(width=1920, height=1080, name="landscape_1080"),
                    clips=[Clip(id="c", asset_id="a", src_in_ms=0, src_out_ms=6000, crop=CropSpec(zoom=1.5))])
    tracks = [_faces(0.3, t1=6000, track_id="A"), _faces(0.7, t1=6000, track_id="B")]
    project = Stub(_asset(), tracks=tracks)
    out = Framer().run(_ctx(plan, project))
    assert out.data["multi_person"] == 1 and "multi-person" in out.decision_notes[0]
    assert any(o["tool"] == "set_crop" and o["params"]["zoom"] == 1.0 for o in out.ops)
    res = execute_batch(plan, out.ops, OpContext(assets={"a": _asset()}, transcripts={}, actor="ai"),
                        allowed_ops=set(get_registry().get("framer").manifest.ops))
    clip = res.plan.clips[0]
    assert clip.crop.zoom == 1.0 and clip.crop.path
    assert clip.crop.path[len(clip.crop.path) // 2].focus_x == pytest.approx(0.5, abs=0.05)
    assert _gate("subject_in_frame", res.plan, project).status == "passed"
    assert _gate("active_speaker_framed", res.plan, project).status == "skipped"


# ------------------------------------------------------------------ emphasis punch-ins
def _punch_project(tmp_path):
    p = Workspace(tmp_path / "ws").create("punch")
    p.put_asset(_asset())
    p.analysis_path("transcript_a.json").write_text(json.dumps(Transcript(asset_id="a", language="en", words=[
        Word(text="take", start_ms=2600, end_ms=3000), Word(text="this", start_ms=3000, end_ms=3400),
        Word(text="point", start_ms=3400, end_ms=4100), Word(text="here", start_ms=4100, end_ms=4600),
        Word(text="now", start_ms=4600, end_ms=5200)]).model_dump()), encoding="utf-8")
    p.analysis_path("audio_events_a.json").write_text(json.dumps({"duration_ms": 8000, "events": [
        {"type": "emphasis", "start_ms": 3200, "end_ms": 3900}]}), encoding="utf-8")
    return p


def test_brain_punch_in_directive_is_parsed_for_emphasis_not_whole_clip_zoom():
    d, _u = classify("punch in on the emphasis")
    assert any(x.change_type == "framing.focus" and x.params == {"action": "punch_in"} for x in d)
    d, _u = classify("zoom in on my face")
    assert any(x.change_type == "framing.focus" and x.params == {"action": "in"} for x in d)


def test_emphasis_punch_in_splits_on_word_edges_and_replays_deterministically(tmp_path):
    p = _punch_project(tmp_path)
    plan = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=8000)])
    out = Framer().run(_ctx(plan, p, {"directives": [{"change_type": "framing.focus", "params": {"action": "punch_in"}}]}))
    assert [o["tool"] for o in out.ops] == ["split_clip", "split_clip", "set_crop"]
    assert len(out.data["punch_ins"]) == 1 and "emphasis punch-in" in out.decision_notes[0]
    octx = OpContext(assets={a.asset_id: a for a in p.assets()}, transcripts=p.transcripts(), actor="ai")
    allowed = set(get_registry().get("framer").manifest.ops)
    first = execute_batch(plan, out.ops, octx, allowed_ops=allowed)
    second = execute_batch(plan, Framer().run(_ctx(plan, p, {"directives": [
        {"change_type": "framing.focus", "params": {"action": "punch_in"}}]})).ops, octx, allowed_ops=allowed)
    assert [(c.id, c.src_in_ms, c.src_out_ms) for c in first.plan.clips] == [(c.id, c.src_in_ms, c.src_out_ms) for c in second.plan.clips]
    claim = out.data["punch_ins"][0]
    left, mid, right = first.plan.clips
    assert (left.src_in_ms, left.src_out_ms) == (0, 3000) and left.crop.zoom == 1.0
    assert (mid.id, mid.src_in_ms, mid.src_out_ms) == (claim["clip_id"], 3000, 4100) and mid.crop.zoom == RULES["emphasis_zoom"]
    assert (right.src_in_ms, right.src_out_ms) == (4100, 8000) and right.crop.zoom == 1.0
    words = p.transcripts()["a"].words
    assert not any(w.start_ms < b < w.end_ms for w in words for b in (3000, 4100))
    assert _gate("emphasis_punch_ins", first.plan, p, output=out).status == "passed"
    bad = AgentOutput(data={"punch_ins": [{**claim, "zoom": 1.5}]})
    assert _gate("emphasis_punch_ins", first.plan, p, output=bad).status == "failed"
    # without the Brain directive the same clip is not split or punched
    assert Framer().run(_ctx(plan, p)).ops == []


def test_emphasis_punch_in_leaves_locked_clips_alone(tmp_path):
    p = _punch_project(tmp_path)
    locked = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=8000, locked=True)])
    out = Framer().run(_ctx(locked, p, {"directives": [{"change_type": "framing.focus", "params": {"action": "punch_in"}}]}))
    assert out.ops == [] and out.data["punch_ins"] == []

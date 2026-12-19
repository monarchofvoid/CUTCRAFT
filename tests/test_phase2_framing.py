"""Phase 2 framing: subject tracks -> smoothed crop path -> animated render, with measurable gates."""
import json
import time
import threading

import pytest

from cutcraft import demo
from cutcraft.agents.base import AgentContext
from cutcraft.agents.framer.impl import Framer, plan_path
from cutcraft.agents.framer import gates as _framer_gates  # noqa: F401  (registers the gates)
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.core.ops import OpError, OpContext, execute
from cutcraft.core.schemas import Clip, CropKey, CropSpec, EditPlan, FaceBox, FaceTrack, ShotInfo, SCHEMA_VERSION
from cutcraft.core.migrations import migrate_plan
from cutcraft.core.store import Workspace
from cutcraft.media import ingest
from cutcraft.orchestrator.impact import agents_for
from cutcraft.orchestrator.master import load_template
from cutcraft.render.ffmpeg_renderer import SPECS, build_graph, render
from cutcraft.tools.registry import ToolBelt

RULES = {"key_interval_ms": 400, "max_pan_per_s": 0.45, "max_jerk_per_s2": 5.0, "min_subject_share": 0.98,
         "safe_margin": 0.04, "headroom": 0.18, "lead_room": 0.12, "lead_room_vmax": 0.15, "zoom_step": 1.15,
         "max_zoom": 2.5, "min_track_boxes": 2, "speaker_cover": 0.6, "speaker_exclude_cover": 0.4,
         "shake_threshold": 0.02, "stable_dead_zone": 0.01, "one_euro_min_cutoff": 1.2, "one_euro_beta": 0.02,
         "one_euro_d_cutoff": 1.0, "motion_min_cutoff": 0.8, "stable_min_cutoff": 0.08, "multi_sync_ms": 600,
         "emphasis_zoom": 1.25, "emphasis_min_ms": 300, "min_punch_piece_ms": 400, "max_emphasis_punch_ins": 3,
         "emphasis_min_overlap": 0.5}


def _boxes(y=0.5, x0=0.2, x1=0.8, n=21):
    return [FaceBox(t_ms=i * 400, x=x0 + (x1 - x0) * i / (n - 1), y=y, w=0.2, h=0.3, score=0.9) for i in range(n)]


class Stub:
    def __init__(self, asset, provider="yunet", tracks=None):
        self._asset, self.provider, self.tracks = asset, provider, tracks or []

    def load_faces(self, asset_id):
        return self.provider, self.tracks

    def asset(self, asset_id):
        return self._asset


def _plan(asset_id, locked=False, crop=None, src_out=8000):
    return EditPlan(project_id="p", clips=[Clip(id="c1", asset_id=asset_id, src_in_ms=0, src_out_ms=src_out, locked=locked,
                                                crop=crop or CropSpec())])


def _ctx(plan, project, toolbelt=None, rules=RULES):
    return AgentContext(project=project, run_id="r", task={}, plan=plan, blackboard={}, toolbelt=toolbelt, rules=rules, skill="", settings=None,
                        provider=None, attempt=1, feedback=[], use_fallback=False, cancel=threading.Event(), deadline=time.time() + 30,
                        emit=lambda *_a: None)


def _apply(plan, project, out):
    ctx = OpContext(assets={project.asset("a").asset_id: project.asset("a")}, transcripts={}, actor="ai")
    for op in out.ops:
        plan, _msg, _w = execute(plan, op["tool"], op["params"], ctx)
    return plan


def _gate(name, plan, project, rules=RULES):
    return GATES[name](GateContext(project=project, task={}, plan_before=plan, plan_after=plan, output=None, rules=rules, assets={}, transcripts={}))


# ------------------------------------------------------------------------------------------------ model + op
def test_schema_1_2_plan_migrates_to_1_3_with_an_empty_crop_path():
    d = EditPlan(project_id="p", clips=[Clip(id="c", asset_id="a", src_in_ms=0, src_out_ms=3000)]).model_dump()
    d["schema_version"] = "1.2"
    d["clips"][0]["crop"].pop("path")
    out, changed = migrate_plan(d)
    assert changed and out["schema_version"] == SCHEMA_VERSION and out["clips"][0]["crop"]["path"] == []


def test_crop_path_op_rejects_unsorted_or_out_of_clip_keys():
    plan = _plan("a")
    ctx = OpContext(assets={"a": _asset()}, transcripts={}, actor="ai")
    with pytest.raises(OpError, match="strictly increasing"):
        execute(plan, "set_crop_path", {"clip_id": "c1", "path": [{"t_ms": 2000, "focus_x": .5}, {"t_ms": 1000, "focus_x": .5}]}, ctx)
    with pytest.raises(OpError, match="inside the clip"):
        execute(plan, "set_crop_path", {"clip_id": "c1", "path": [{"t_ms": 0, "focus_x": .5}, {"t_ms": 9000, "focus_x": .5}]}, ctx)
    with_path, _, _ = execute(plan, "set_crop_path", {"clip_id": "c1", "path": [{"t_ms": 0, "focus_x": .2}, {"t_ms": 8000, "focus_x": .8}]}, ctx)
    manual, _, _ = execute(with_path, "set_crop", {"clip_id": "c1", "focus_x": 0.4}, ctx)
    assert manual.clips[0].crop.path == [] and manual.clips[0].crop.focus_x == 0.4


# ------------------------------------------------------------------------------------------------ framer
def test_plan_path_follows_the_subject_and_stays_bounded():
    keys = plan_path(_boxes(), 0, 8000, RULES, "yunet")
    assert keys[0].t_ms == 0 and keys[-1].t_ms == 8000
    assert keys[0].focus_x == pytest.approx(0.2, abs=0.05) and keys[-1].focus_x == pytest.approx(0.8, abs=0.05)
    assert all(abs(b.focus_x - a.focus_x) / ((b.t_ms - a.t_ms) / 1000) <= RULES["max_pan_per_s"] + 1e-6 for a, b in zip(keys, keys[1:]))
    assert [k.t_ms for k in keys] == sorted(k.t_ms for k in keys)


def test_framer_applies_a_path_and_both_gates_pass():
    plan = _plan("a")
    project = Stub(_asset(), tracks=[FaceTrack(track_id="t", asset_id="a", boxes=_boxes())])
    out = Framer().run(_ctx(plan, project))
    assert [o["tool"] for o in out.ops] == ["set_crop_path"]
    new = _apply(plan, project, out)
    assert len(new.clips[0].crop.path) > 2
    assert _gate("subject_in_frame", new, project).status == "passed"
    assert _gate("framing_smooth", new, project).status == "passed"


def test_estimate_shake_reads_the_measured_shot_motion(tmp_path, env):
    src = demo.make_sample(tmp_path / "src", slot_s=2)
    p = Workspace(tmp_path / "ws").create("shake")
    a = ingest.ingest_file(p, src, src.name, move=False)
    p.analysis_path(f"shots_{a.asset_id}.json").write_text(json.dumps({"provider": "metrics", "shots": [
        ShotInfo(shot_id="s1", asset_id=a.asset_id, start_ms=0, end_ms=1000, motion=0.01).model_dump(),
        ShotInfo(shot_id="s2", asset_id=a.asset_id, start_ms=1000, end_ms=2000, motion=0.06).model_dump()]}), encoding="utf-8")
    belt = ToolBelt("framer", ["estimate_shake"], p)
    assert belt.call("estimate_shake", asset_id=a.asset_id, start_ms=0, end_ms=500)["shake"] == 0.01
    assert belt.call("estimate_shake", asset_id=a.asset_id, start_ms=500, end_ms=1500)["shake"] == 0.06


def test_shaky_footage_widens_the_smoothing_and_keeps_the_gate_green():
    boxes = [FaceBox(t_ms=i * 200, x=0.5 + (0.04 if i % 2 else -0.04), y=0.5, w=0.2, h=0.3) for i in range(41)]

    class Belt:
        def call(self, _name, **_p):
            return {"shake": 0.06}

    plan = _plan("a")
    project = Stub(_asset(), tracks=[FaceTrack(track_id="t", asset_id="a", boxes=boxes)])
    out = Framer().run(_ctx(plan, project, Belt()))
    new = _apply(plan, project, out)
    assert out.data["stabilized"] == 1 and "stabilized" in out.decision_notes[0]
    assert new.clips[0].crop.path[0].t_ms == 0 and new.clips[0].crop.path[-1].t_ms == 8000
    # the strong One-Euro cutoff damps the +-0.04 jitter to a slow <0.03 drift and the dead zone holds the final key still
    xs = [k.focus_x for k in new.clips[0].crop.path]
    assert max(xs) - min(xs) < 0.03 and len(xs) <= 4 and xs[-1] == xs[-2]
    assert _gate("framing_smooth", new, project).status in ("passed", "skipped")


def test_subject_in_frame_fails_when_the_crop_ignores_the_face():
    plan = _plan("a", crop=CropSpec(path=[CropKey(t_ms=0, focus_x=0.1, focus_y=0.5), CropKey(t_ms=8000, focus_x=0.1, focus_y=0.5)]))
    project = Stub(_asset(), tracks=[FaceTrack(track_id="t", asset_id="a", boxes=_boxes(x0=0.9, x1=0.9))])
    g = _gate("subject_in_frame", plan, project)
    assert g.status == "failed" and "0.0%" in (g.measured or "")


def test_lock_and_missing_tracks_leave_framing_alone():
    locked = _plan("a", locked=True)
    project = Stub(_asset(), tracks=[FaceTrack(track_id="t", asset_id="a", boxes=_boxes())])
    assert Framer().run(_ctx(locked, project)).ops == []
    empty = _plan("a")
    assert Framer().run(_ctx(empty, Stub(_asset()))).ops == []
    assert _gate("subject_in_frame", empty, Stub(_asset())).status == "skipped"


# ------------------------------------------------------------------------------------------------ render + orchestration
def _asset():
    from cutcraft.core.schemas import MediaAsset
    return MediaAsset(asset_id="a", relative_path="x.mp4", original_filename="x.mp4", sha256="0" * 64, width=1280, height=720, duration_ms=8000, has_audio=False)


def test_animated_crop_expression_and_real_render(tmp_path, env):
    src = demo.make_sample(tmp_path / "src", slot_s=2, name="short.mp4")
    ws = Workspace(tmp_path / "ws")
    p = ws.create("framing")
    a = ingest.ingest_file(p, src, src.name, move=False)
    plan = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=a.asset_id, src_in_ms=1000, src_out_ms=3500,
                                                crop=CropSpec(path=[CropKey(t_ms=1000, focus_x=0.2, focus_y=0.45),
                                                                    CropKey(t_ms=3500, focus_x=0.8, focus_y=0.55)]))])
    plan.captions.enabled = False
    graph = build_graph(p, plan, SPECS["preview"], 540, 960, None)[1]
    assert "if(lt(t" in graph and "crop=" in graph
    m = render(p, plan, "preview")
    assert (p.resolve(m["path"])).exists() and m["width"] == 540 and m["expected_ms"] == 2500


def test_animated_crop_really_moves_across_the_source(tmp_path, env):
    """A red|blue split source; the crop is red at the start and blue at the end only if x is animated."""
    from cutcraft.media.ffmpeg import ffmpeg

    scr = tmp_path / "split.mp4"
    ffmpeg(["-y", "-f", "lavfi", "-i", "color=red:s=640x720:r=30:d=2", "-f", "lavfi", "-i", "color=blue:s=640x720:r=30:d=2",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2", "-filter_complex", "[0][1]hstack[out]",
            "-map", "[out]", "-map", "2:a", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(scr)])
    p = Workspace(tmp_path / "ws2").create("motion")
    a = ingest.ingest_file(p, scr, scr.name, move=False)
    plan = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=2000,
                                                crop=CropSpec(path=[CropKey(t_ms=0, focus_x=0.1, focus_y=0.5),
                                                                    CropKey(t_ms=2000, focus_x=0.9, focus_y=0.5)]))])
    plan.captions.enabled = False
    rendered = p.resolve(render(p, plan, "preview")["path"])

    def luma(t):
        r = ffmpeg(["-ss", str(t), "-i", str(rendered), "-frames:v", "1", "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG", "-f", "null", "-"])
        return float(r.stderr.rsplit("YAVG=", 1)[1].split()[0])

    assert luma(0.15) - luma(1.85) > 20  # red is much brighter than blue


def test_framing_change_is_scheduled_and_the_template_runs_the_framer():
    assert agents_for(["framing.auto"]) == ["framer", "renderer", "qa"]
    assert "framer" in [t["agent"] for t in load_template("shorts_talking_head")["tasks"]]

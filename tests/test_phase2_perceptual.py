"""Phase 2 - perceptual review: the picture checks code can make, and honest 'unverified' for taste."""
import json

from cutcraft import demo
from cutcraft.core.schemas import Clip, CropSpec, EditPlan, FaceBox, FaceTrack, Transcript, Word
from cutcraft.core.store import Workspace
from cutcraft.media import ingest
from cutcraft.qa.perceptual import run_perceptual
from cutcraft.qa.suite import run_qa
from cutcraft.render.ffmpeg_renderer import render


def _project(tmp_path, name="perc"):
    src = demo.make_sample(tmp_path / "src", slot_s=2)
    p = Workspace(tmp_path / "ws").create(name)
    a = ingest.ingest_file(p, src, src.name, move=False)
    return p, a, src


def _faces(p, asset_id, boxes):
    d = {"provider": "yunet", "tracks": [FaceTrack(track_id="t1", asset_id=asset_id, boxes=boxes).model_dump()]}
    p.analysis_path(f"faces_{asset_id}.json").write_text(json.dumps(d), encoding="utf-8")


def _plan(p, asset_id, captions=False):
    plan = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=asset_id, src_in_ms=0, src_out_ms=2000)])
    plan.captions.enabled = captions
    return plan


def test_static_crop_keeps_the_subject_and_a_bad_focus_is_reported(tmp_path, env):
    p, a, _src = _project(tmp_path)
    _faces(p, a.asset_id, [FaceBox(t_ms=t, x=0.5, y=0.5) for t in range(0, 2000, 250)])
    plan = _plan(p, a.asset_id)
    checks = {c.name: c for c in run_perceptual(p, plan)}
    assert checks["subject_in_picture"].status == "passed" and "100.0%" in checks["subject_in_picture"].measured
    plan.clips[0].crop = CropSpec(zoom=3.0, focus_x=0.02, focus_y=0.02)  # face at the centre, crop on the corner
    checks = {c.name: c for c in run_perceptual(p, plan)}
    assert checks["subject_in_picture"].status == "warning"
    assert checks["captions_clear_of_subject"].status == "unverified"  # captions are off
    assert checks["hook_visually_engaging"].status == "unverified" and "vision-language" in checks["hook_visually_engaging"].detail


def test_captions_over_the_face_are_flagged_but_clear_captions_pass(tmp_path, env):
    p, a, _src = _project(tmp_path, "caps")
    _faces(p, a.asset_id, [FaceBox(t_ms=t, x=0.5, y=0.85) for t in range(0, 2000, 250)])  # low in frame
    p.analysis_path(f"transcript_{a.asset_id}.json").write_text(json.dumps(Transcript(asset_id=a.asset_id,
        language="en", words=[Word(text=f"w{i}", start_ms=i * 400, end_ms=i * 400 + 360, prob=0.9) for i in range(5)]).model_dump()), encoding="utf-8")
    plan = _plan(p, a.asset_id, captions=True)
    checks = {c.name: c for c in run_perceptual(p, plan)}
    assert checks["captions_clear_of_subject"].status == "warning" and "of 5" in checks["captions_clear_of_subject"].measured
    _faces(p, a.asset_id, [FaceBox(t_ms=t, x=0.5, y=0.5) for t in range(0, 2000, 250)])  # face at the centre, clear of the bottom band
    checks = {c.name: c for c in run_perceptual(p, plan)}
    assert checks["captions_clear_of_subject"].status == "passed"


def test_no_face_tracks_is_unverified_not_a_pass(tmp_path, env):
    p, a, _src = _project(tmp_path, "noface")
    checks = {c.name: c for c in run_perceptual(p, _plan(p, a.asset_id))}
    assert checks["subject_in_picture"].status == "unverified" and "no face tracks" in checks["subject_in_picture"].detail


def test_qa_report_carries_the_picture_checks(tmp_path, env):
    p, a, _src = _project(tmp_path, "suite")
    _faces(p, a.asset_id, [FaceBox(t_ms=t, x=0.5, y=0.5) for t in range(0, 2000, 250)])
    plan = _plan(p, a.asset_id)
    rep = run_qa(p, plan, render(p, plan, "preview"), None)
    names = {c.name for c in rep.perceptual}
    assert {"subject_in_picture", "captions_clear_of_subject", "hook_visually_engaging"} <= names
    assert rep.verdict in ("passed", "passed_with_warnings", "needs_human")

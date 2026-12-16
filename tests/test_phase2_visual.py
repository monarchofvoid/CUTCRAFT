"""Phase 2 - visual analysis: per-shot labels and quality scores measured from decoded grey frames."""
import json

from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.visual_analyst import gates as _gates  # noqa: F401  (registers the gates)
from cutcraft.agents.registry import get_registry
from cutcraft.analysis.pipeline import stage_derive, stage_faces, stage_scenes, stage_shots
from cutcraft.core.schemas import FaceBox, FaceTrack, Scene, ShotInfo
from cutcraft.core.store import Workspace
from cutcraft.media import ingest
from cutcraft.media.ffmpeg import ffmpeg
from cutcraft.media.shots import measure_shots

W, H = 320, 180


def _two_shot_video(path):
    """A textured testsrc shot then a flat grey shot: one clear cut at 2 s."""
    ffmpeg(["-y", "-f", "lavfi", "-i", f"testsrc=size={W}x{H}:rate=15:duration=2",
            "-f", "lavfi", "-i", f"color=c=gray:s={W}x{H}:r=15:d=2",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)])
    return path


def _project(tmp_path, name="vis"):
    mp4 = _two_shot_video(tmp_path / "two.mp4")
    p = Workspace(tmp_path / "ws").create(name)
    a = ingest.ingest_file(p, mp4, mp4.name, move=False)
    a, _ = stage_derive(p, a)
    return p, a


def test_measure_shots_scores_and_labels_from_frames(tmp_path):
    p, a = _project(tmp_path)
    scenes = [Scene(scene_id="s0", asset_id=a.asset_id, start_ms=0, end_ms=2000),
              Scene(scene_id="s1", asset_id=a.asset_id, start_ms=2000, end_ms=4000)]
    p.analysis_path("scene_index.json").write_text(json.dumps([s.model_dump() for s in scenes]), encoding="utf-8")
    track = FaceTrack(track_id="face0", asset_id=a.asset_id,
                      boxes=[FaceBox(t_ms=t, x=0.5, y=0.4, w=0.5, h=0.6, score=0.9) for t in range(0, 2000, 500)])
    p.analysis_path(f"faces_{a.asset_id}.json").write_text(json.dumps({"provider": "yunet", "tracks": [track.model_dump()]}), encoding="utf-8")
    provider, shots = measure_shots(p, a)
    assert provider == "luma_laplacian" and len(shots) == 2
    close, blank = shots
    assert (close.shot_type, blank.shot_type) == ("close_up", "b_roll")
    assert close.sharpness > blank.sharpness
    assert 0.0 <= close.exposure <= 1.0 and close.noise > 0 and close.sharpness > 1.0


def test_stage_shots_caches_and_reruns_when_the_face_tracks_change(tmp_path):
    p, a = _project(tmp_path, "cache")
    stage_scenes(p, a)
    stage_faces(p, a)
    provider, cached = stage_shots(p, a)
    assert cached is False and provider == "luma_laplacian"
    assert p.load_shots(a.asset_id)[1]
    assert stage_shots(p, a) == ("luma_laplacian", True)
    _prov, _cached = stage_faces(p, a, force=True)
    assert stage_shots(p, a)[1] is False  # the labels are read off the face tracks
    assert {s.shot_type for s in p.load_shots(a.asset_id)[1]} == {"unknown"}


def _gate(name, shots, provider="luma_laplacian", face="yunet", rules=None):
    class _P:
        def load_shots(self, asset_id):
            return provider, shots

    out = type("O", (), {"data": {"assets": ["a"], "providers": {"a": face}, "shot_providers": {"a": provider}}})()
    return GATES[name](GateContext(project=_P(), task={}, plan_before=None, plan_after=None, output=out,
                                   rules=rules or get_registry().get("visual_analyst").rules, assets={}, transcripts={}))


def _shot(**kw):
    return ShotInfo(shot_id="s", asset_id="a", start_ms=0, end_ms=1000, **kw)


def test_shot_gates_pass_fail_and_skip_honestly():
    rules = get_registry().get("visual_analyst").rules
    labelled = [_shot(shot_type="close_up", sharpness=12.5, exposure=0.5, motion=0.02, noise=0.01)]
    assert _gate("shot_labels_assigned", labelled, rules=rules).status == "passed"
    assert _gate("shot_labels_assigned", [_shot(shot_type="unknown")], rules=rules).status == "failed"
    assert _gate("shot_labels_assigned", [_shot(shot_type="unknown")], face="motion", rules=rules).status == "skipped"
    assert _gate("quality_scores_present", labelled, rules=rules).status == "passed"
    assert _gate("quality_scores_present", [_shot(exposure=float("nan"))], rules=rules).status == "failed"
    assert _gate("quality_scores_present", [], provider="none", rules=rules).status == "skipped"


def test_manifest_registered_the_new_tools_and_gates():
    m = get_registry().get("visual_analyst").manifest
    assert {"measure_shots", "get_shots"} <= set(m.tools)
    assert {"shot_labels_assigned", "quality_scores_present"} <= {g.name for g in m.gates}

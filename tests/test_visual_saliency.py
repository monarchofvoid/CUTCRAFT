"""Wave A visual_analyst - per-shot saliency for non-face subjects and its gate."""
import json

import numpy as np

from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.agents.visual_analyst import gates as _gates  # noqa: F401  (registers the gates)
from cutcraft.analysis.pipeline import STAGES, stage_derive, stage_scenes, stage_shots
from cutcraft.core.schemas import Scene, ShotInfo
from cutcraft.core.store import Workspace
from cutcraft.media import ingest
from cutcraft.media.ffmpeg import ffmpeg
from cutcraft.media.saliency import shot_saliency

W, H, FPS = 320, 180, 10


def _clip(path, frames):
    raw = path.with_suffix(".raw")
    raw.write_bytes(b"".join(f.tobytes() for f in frames))
    ffmpeg(["-y", "-f", "rawvideo", "-pix_fmt", "gray", "-video_size", f"{W}x{H}", "-framerate", str(FPS),
            "-i", str(raw), "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", str(path)])
    return path


def _block_frame(x0, x1):
    img = np.full((H, W), 40, np.uint8)
    img[int(0.3 * H):int(0.7 * H), x0:x1] = 220
    return img


def _project(tmp_path, name="sal"):
    left = [_block_frame(32, 96) for _ in range(FPS * 2)]
    right = [_block_frame(224, 288) for _ in range(FPS * 2)]
    mp4 = _clip(tmp_path / "two.mp4", left + right)
    p = Workspace(tmp_path / "ws").create(name)
    a = ingest.ingest_file(p, mp4, mp4.name, move=False)
    a, _ = stage_derive(p, a)
    stage_scenes(p, a)
    scenes = [Scene(scene_id="s0", asset_id=a.asset_id, start_ms=0, end_ms=2000),
              Scene(scene_id="s1", asset_id=a.asset_id, start_ms=2000, end_ms=4000)]
    p.analysis_path("scene_index.json").write_text(json.dumps([s.model_dump() for s in scenes]), encoding="utf-8")
    return p, a


def test_saliency_finds_left_and_right_subjects_in_a_two_shot_golden_clip(tmp_path):
    p, a = _project(tmp_path)
    provider, cached = stage_shots(p, a)
    assert cached is False and provider == "luma_laplacian" and STAGES["shots"] == "2"
    shots = p.load_shots(a.asset_id)[1]
    assert len(shots) == 2
    left, right = shots
    assert left.salient_x < 0.35 and abs(left.salient_y - 0.5) < 0.08
    assert right.salient_x > 0.65 and abs(right.salient_y - 0.5) < 0.08
    assert left.saliency_strength > 0.5 and 0 < left.saliency_area < 0.2
    assert right.saliency_strength > 0.5 and 0 < right.saliency_area < 0.2
    assert stage_shots(p, a) == (provider, True)


def test_flat_frames_report_centre_with_zero_saliency(tmp_path):
    flat = [np.full((H, W), 80, np.uint8) for _ in range(FPS * 2)]
    mp4 = _clip(tmp_path / "flat.mp4", flat)
    p = Workspace(tmp_path / "ws").create("flat")
    a = ingest.ingest_file(p, mp4, mp4.name, move=False)
    a, _ = stage_derive(p, a)
    stage_scenes(p, a)
    scenes = [Scene(scene_id="s0", asset_id=a.asset_id, start_ms=0, end_ms=2000)]
    p.analysis_path("scene_index.json").write_text(json.dumps([s.model_dump() for s in scenes]), encoding="utf-8")
    provider, cached = stage_shots(p, a)
    assert cached is False and provider == "luma_laplacian"
    shots = p.load_shots(a.asset_id)[1]
    assert len(shots) == 1
    assert (shots[0].salient_x, shots[0].salient_y, shots[0].saliency_strength, shots[0].saliency_area) == (0.5, 0.5, 0.0, 0.0)
    assert shot_saliency(np.zeros((0, H, W), np.float32)) == {"salient_x": 0.5, "salient_y": 0.5, "saliency_strength": 0.0, "saliency_area": 0.0}


def _gate(project, assets, rules):
    out = type("O", (), {"data": {"assets": assets}})()
    return GATES["saliency_scores_present"](GateContext(project=project, task={}, plan_before=None, plan_after=None, output=out,
                                                        rules=rules, assets={}, transcripts={}))


class _Stub:
    def __init__(self, provider, shots):
        self._provider, self._shots = provider, shots

    def load_shots(self, asset_id):
        return self._provider, self._shots


def test_saliency_gate_passes_skips_and_catches_seeded_defects():
    rules = get_registry().get("visual_analyst").rules
    good = ShotInfo(shot_id="s", asset_id="a", start_ms=0, end_ms=1000, salient_x=0.22, salient_y=0.5,
                    saliency_strength=0.9, saliency_area=0.05)
    assert _gate(_Stub("luma_laplacian", [good]), ["a"], rules).status == "passed"
    assert _gate(_Stub("none", []), ["a"], rules).status == "skipped"
    flat = ShotInfo(shot_id="s", asset_id="a", start_ms=0, end_ms=1000)
    assert _gate(_Stub("luma_laplacian", [flat]), ["a"], rules).status == "passed"
    for bad in (
        good.model_copy(update={"salient_x": 1.2}),
        good.model_copy(update={"salient_y": -0.1}),
        good.model_copy(update={"saliency_strength": float("nan")}),
        good.model_copy(update={"saliency_strength": 1.5}),
        good.model_copy(update={"saliency_area": -0.1}),
        good.model_copy(update={"saliency_strength": 0.5, "saliency_area": 0.0}),
    ):
        assert _gate(_Stub("luma_laplacian", [bad]), ["a"], rules).status == "failed"
    m = get_registry().get("visual_analyst").manifest
    assert "saliency_scores_present" in {g.name for g in m.gates}
    assert {"measure_shots", "get_shots"} <= set(m.tools)

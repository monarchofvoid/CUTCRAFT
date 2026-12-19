"""Cross-cutting thumbnail_pick: frame quality scoring, cover extraction, tool/renderer manifest, and gate checks."""
import copy
import json
import math
import shutil

import numpy as np
import pytest

from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.core.ops import OpError, ToolBeltViolation
from cutcraft.core.store import Workspace
from cutcraft.media.ffmpeg import ffmpeg
from cutcraft.media.thumbnail import WEIGHTS, pick_thumbnail, score_frame
from cutcraft.tools.registry import ToolBelt


def _frame(rgb):
    return np.full((90, 160, 3), rgb, dtype=np.float32)


def test_score_frame_golden_components_and_weighted_total():
    black = score_frame(_frame((0.0, 0.0, 0.0)))
    assert black["exposure"] == 0.0 and black["contrast"] == 0.0 and black["colour"] == 0.0
    assert black["sharpness"] == 0.0 and black["subject"] == 0.0 and black["score"] == 0.0

    grey = score_frame(_frame((0.5, 0.5, 0.5)))
    assert grey["exposure"] == 1.0 and grey["contrast"] == 0.0 and grey["colour"] == 0.0
    assert grey["sharpness"] == 0.0 and grey["subject"] == 0.0
    assert grey["score"] == pytest.approx(0.25, abs=1e-4)  # exposure weight alone

    board = np.zeros((90, 160, 3), dtype=np.float32)
    yy, xx = np.mgrid[0:90, 0:160]
    mask = ((yy // 5 + xx // 5) % 2) == 0
    board[mask] = (1.0, 0.0, 0.0)
    board[~mask] = (0.0, 1.0, 1.0)
    colourful = score_frame(board)
    assert colourful["sharpness"] > 0.5 and colourful["contrast"] > 0.7 and colourful["colour"] == 1.0
    assert colourful["exposure"] == 1.0  # red luma 0.213 and cyan luma 0.787 average to 0.5
    assert 0.0 <= colourful["subject"] <= 1.0  # a regular checkerboard has little spectral-residual saliency
    want = round(sum(WEIGHTS[k] * colourful[k] for k in WEIGHTS), 4)
    assert colourful["score"] == want and colourful["score"] > grey["score"] + 0.4
    assert all(0.0 <= v <= 1.0 and math.isfinite(v) for v in colourful.values())

    subject_frame = _frame((40 / 255, 40 / 255, 40 / 255))
    subject_frame[27:63, 48:112] = (220 / 255, 220 / 255, 220 / 255)
    subject = score_frame(subject_frame)
    assert subject["subject"] > 0.5 and subject["sharpness"] > 0.3 and subject["score"] > grey["score"]


def _pick_clip(path):
    """Six seconds: black, colourful testsrc2, black. The middle 2-4 s must win."""
    args = ["-y",
            "-f", "lavfi", "-i", "color=c=black:s=320x180:r=10:d=2",
            "-f", "lavfi", "-i", "testsrc2=s=320x180:r=10:d=2",
            "-f", "lavfi", "-i", "color=c=black:s=320x180:r=10:d=2",
            "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]", "-map", "[v]",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    ffmpeg(args)
    return path


def _setup(tmp_path):
    src = _pick_clip(tmp_path / "pick.mp4")
    p = Workspace(tmp_path / "ws").create("thumb")
    rel = "renders/preview/render_test.mp4"
    video = p.resolve(rel)
    video.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, video)
    manifest = {"render_id": "render_test", "kind": "preview", "path": rel, "width": 320, "height": 180,
                "expected_ms": 6000, "full": True, "created": 1.0}
    from cutcraft.core.store import atomic_write_json
    atomic_write_json(p.resolve("renders/preview/render_test.json"), manifest)
    return p, manifest


def test_thumbnail_pick_extracts_best_frame_and_is_registered_for_the_renderer(tmp_path):
    p, manifest = _setup(tmp_path)
    reg = get_registry()
    m = reg.get("renderer").manifest
    assert "thumbnail_pick" in m.tools and "thumbnail_cover_valid" in {g.name for g in m.gates}
    assert m.version == "0.4.0" and m.skill_version == 4
    belt = ToolBelt("renderer", m.tools, p)
    r = belt.call("thumbnail_pick", render_id="render_test")
    assert r["provider"] == "rgb_frames" and r["error"] == ""
    assert r["width"] == 320 and r["height"] == 180 and r["chosen_index"] >= 0
    assert 2000 <= r["chosen_t_ms"] < 4000
    assert len(r["samples"]) >= 8 and r["samples"] == sorted(r["samples"], key=lambda s: s["t_ms"])
    best = max(range(len(r["samples"])), key=lambda i: (r["samples"][i]["score"], -i))
    assert best == r["chosen_index"] and r["score"] == r["samples"][best]["score"]
    assert r["chosen_t_ms"] == r["samples"][best]["t_ms"]
    cover = p.resolve(r["cover_path"])
    assert cover.is_file() and cover.name == "render_test_cover.jpg"
    assert r["cover_path"] == "renders/preview/render_test_cover.jpg"
    report = json.loads(p.resolve("reports/cover_render_test.json").read_text(encoding="utf-8"))
    assert report == r
    assert pick_thumbnail(p, manifest) == r  # deterministic, idempotent

    with pytest.raises(OpError):
        belt.call("thumbnail_pick", render_id="unknown")
    with pytest.raises(ToolBeltViolation):
        ToolBelt("story_editor", ["plan_story"], p).call("thumbnail_pick", render_id="render_test")


def _gate(project, cover, manifest):
    out = type("O", (), {"data": {"manifest": manifest, "cover": cover}})()
    return GATES["thumbnail_cover_valid"](GateContext(project=project, task={}, plan_before=None, plan_after=None,
                                                      output=out, rules={}, assets={}, transcripts={}))


def test_thumbnail_cover_gate_skips_passes_and_catches_seeded_defects(tmp_path):
    p, manifest = _setup(tmp_path)
    good = pick_thumbnail(p, manifest)
    report_path = p.resolve("reports/cover_render_test.json")
    cover_path = p.resolve(good["cover_path"])
    good_cover = cover_path.read_bytes()
    good_report = report_path.read_text(encoding="utf-8")

    assert _gate(p, {}, manifest).status == "skipped"
    assert _gate(p, {"provider": "none", "cover_path": None, "samples": []}, manifest).status == "skipped"
    assert _gate(p, {**good, "provider": "none"}, manifest).status == "failed"  # none with cover data
    assert _gate(p, good, manifest).status == "passed"

    def check(mutate, mutate_report=None):
        cov = copy.deepcopy(good)
        mutate(cov)
        report = copy.deepcopy(cov)
        if mutate_report:
            mutate_report(report)
        report_path.write_text(json.dumps(report), encoding="utf-8")
        cover_path.write_bytes(good_cover)
        return _gate(p, cov, manifest).status

    assert check(lambda c: c.update(provider="other")) == "failed"
    assert check(lambda c: c.update(error="boom")) == "failed"
    assert check(lambda c: c.update(width=160)) == "failed"
    assert check(lambda c: c.update(render_id="other")) == "failed"
    assert check(lambda c: c.update(cover_path="renders/preview/other.jpg")) == "failed"
    assert check(lambda c: c.update(report_path="reports/other.json")) == "failed"
    assert check(lambda c: c.update(samples=[])) == "failed"
    assert check(lambda c: c["samples"][0].update(t_ms=5000)) == "failed"  # breaks ascending order
    assert check(lambda c: c["samples"][1].update(t_ms=c["samples"][0]["t_ms"])) == "failed"
    assert check(lambda c: c["samples"][0].update(sharpness=1.2)) == "failed"
    assert check(lambda c: c["samples"][0].update(exposure=float("nan"))) == "failed"
    assert check(lambda c: c["samples"][0].update(score=float("inf"))) == "failed"
    assert check(lambda c: c["samples"][0].update(score=round(c["samples"][0]["score"] + 0.1, 4))) == "failed"
    assert check(lambda c: c.update(chosen_t_ms=c["samples"][0]["t_ms"])) == "failed"
    assert check(lambda c: c.update(chosen_index=(c["chosen_index"] + 1) % len(c["samples"]))) == "failed"
    assert check(lambda c: c.update(score=round(c["score"] + 0.1, 4))) == "failed"
    assert check(lambda c: c.update(cover_sha256="0" * 64)) == "failed"
    assert check(lambda c: None, lambda r: r.update(score=0.1234)) == "failed"  # cached report differs
    # restore + missing report / file
    report_path.write_text(good_report, encoding="utf-8")
    report_path.unlink()
    assert _gate(p, good, manifest).status == "failed"
    report_path.write_text(good_report, encoding="utf-8")
    cover_path.unlink()
    assert _gate(p, good, manifest).status == "failed"
    cover_path.write_bytes(good_cover)
    # wrong-size cover with an updated hash fails the dimension check
    bad_img = p.resolve("renders/preview/bad.jpg")
    ffmpeg(["-y", "-f", "lavfi", "-i", "color=c=red:s=32x32:d=0.1", "-frames:v", "1", str(bad_img)])
    cover_path.write_bytes(bad_img.read_bytes())
    from cutcraft.core.store import sha256_file
    repaired = {**good, "cover_sha256": sha256_file(cover_path)}
    report_path.write_text(json.dumps(repaired), encoding="utf-8")
    assert _gate(p, repaired, manifest).status == "failed"

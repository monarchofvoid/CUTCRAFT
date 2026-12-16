"""Phase 2 - preview/final parity and range rendering on real FFmpeg renders."""
import re
import subprocess

import pytest

from cutcraft import demo
from cutcraft.core.schemas import Clip, EditPlan
from cutcraft.core.store import Workspace
from cutcraft.media import ingest
from cutcraft.media.ffmpeg import ffmpeg
from cutcraft.render.ffmpeg_renderer import render


def _project(tmp_path, name="parity"):
    src = demo.make_sample(tmp_path / "src", slot_s=2)
    p = Workspace(tmp_path / "ws").create(name)
    a = ingest.ingest_file(p, src, src.name, move=False)
    plan = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=2000)])
    plan.captions.enabled = False  # captions scale with the canvas by design; parity is about the picture
    return p, plan


def _duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return float(r.stdout.strip())


def test_range_render_covers_exactly_the_requested_range(tmp_path, env):
    p, plan = _project(tmp_path, "range")
    man = render(p, plan, "preview", start_ms=500, end_ms=1500)
    assert (man["start_ms"], man["end_ms"], man["expected_ms"], man["full"]) == (500, 1500, 1000, False)
    assert _duration(p.resolve(man["path"])) == pytest.approx(1.0, abs=0.06)
    whole = render(p, plan, "preview")
    assert whole["full"] is True and whole["start_ms"] == 0 and whole["end_ms"] == 2000
    assert _duration(p.resolve(whole["path"])) == pytest.approx(2.0, abs=0.08)


def test_preview_and_final_pictures_match(tmp_path, env):
    p, plan = _project(tmp_path, "parity2")
    prev = p.resolve(render(p, plan, "preview")["path"])
    final = p.resolve(render(p, plan, "final")["path"])
    r = ffmpeg(["-i", str(final), "-i", str(prev), "-filter_complex",
                "[0:v]scale=540:960:flags=bicubic,format=yuv420p[a];[a][1:v]ssim", "-f", "null", "-"])
    ssim = float(re.search(r"All:([0-9.]+)", r.stderr).group(1))
    assert ssim >= 0.95, f"preview/final parity {ssim}"

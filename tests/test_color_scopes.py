"""Cross-cutting color_scopes: luma histogram + vectorscope/hue measurements, cache, tool, gate."""
import json

import numpy as np
import pytest

from cutcraft.agents.colorist import gates as _colour_gates  # noqa: F401  (registers the gates)
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.analysis.pipeline import STAGES, stage_colour
from cutcraft.core.schemas import Scene, ShotColour
from cutcraft.core.store import Workspace
from cutcraft.media import ingest
from cutcraft.media.colour import HUE_BINS, LUMA_BINS, measure_scopes
from cutcraft.media.ffmpeg import ffmpeg
from cutcraft.tools.registry import ToolBelt


def _frames(rgb, n=2):
    return np.full((n, 8, 8, 3), rgb, dtype=np.float32)


def test_scope_golden_values_on_primary_and_neutral_frames():
    grey = measure_scopes(_frames((0.5, 0.5, 0.5)))
    assert len(grey["luma_hist"]) == LUMA_BINS and sum(grey["luma_hist"]) == pytest.approx(1.0, abs=1e-4)
    assert grey["luma_hist"].index(max(grey["luma_hist"])) == 8
    assert grey["chroma_u"] == pytest.approx(0.0, abs=1e-3) and grey["chroma_v"] == pytest.approx(0.0, abs=1e-3)
    assert grey["chroma_radius"] < 1e-3 and grey["chroma_spread"] < 1e-3
    assert grey["hue_hist"] == [0.0] * HUE_BINS  # neutral has no hue
    assert grey["clipped_highlights"] == 0.0 and grey["crushed_shadows"] == 0.0

    red, green, blue = (measure_scopes(_frames(c)) for c in ((1, 0, 0), (0, 1, 0), (0, 0, 1)))
    # BT.709 red: Cr +0.5, Cb -0.115, hue ~103 deg (bin 3); green ~230 deg (bin 7); blue ~355 deg (bin 11)
    assert red["chroma_v"] == pytest.approx(0.5, abs=0.01) and red["chroma_u"] == pytest.approx(-0.115, abs=0.01)
    assert red["hue_hist"].index(max(red["hue_hist"])) == 3
    assert green["hue_hist"].index(max(green["hue_hist"])) == 7
    assert blue["hue_hist"].index(max(blue["hue_hist"])) == 11
    assert red["chroma_radius"] > 0.5 and green["chroma_radius"] > 0.5 and blue["chroma_radius"] > 0.5
    assert red["chroma_spread"] < 1e-3  # a solid colour has no diversity around its mean vector
    for s in (red, green, blue):
        assert sum(s["hue_hist"]) == pytest.approx(1.0, abs=1e-4)

    black, white = measure_scopes(_frames((0, 0, 0))), measure_scopes(_frames((1, 1, 1)))
    assert black["crushed_shadows"] == 1.0 and black["clipped_highlights"] == 0.0
    assert white["clipped_highlights"] == 1.0 and white["crushed_shadows"] == 0.0
    assert white["luma_hist"][-1] == 1.0 and black["luma_hist"][0] == 1.0

    mixed = np.concatenate([np.full((1, 8, 8, 3), (1, 0, 0), np.float32), np.full((1, 8, 8, 3), (0, 0, 1), np.float32)])
    ms = measure_scopes(mixed)
    assert ms["hue_hist"][3] == pytest.approx(0.5, abs=1e-3) and ms["hue_hist"][11] == pytest.approx(0.5, abs=1e-3)
    assert sum(ms["hue_hist"]) == pytest.approx(1.0, abs=1e-4)
    assert ms["chroma_spread"] > 0.3  # two opposite vectors are far from their mean


def _colour_clip(path):
    """Four 1.5 s solid-colour shots (red, green, blue, grey) in one H.264 clip."""
    args = ["-y"]
    for c in ("red", "0x00ff00", "blue", "0x808080"):
        args += ["-f", "lavfi", "-i", f"color=c={c}:s=160x90:r=10:d=1.5"]
    args += ["-filter_complex", "[0:v][1:v][2:v][3:v]concat=n=4:v=1:a=0", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    ffmpeg(args)
    return path


def test_color_scopes_stage_cache_tool_and_manifest(tmp_path, env):
    src = _colour_clip(tmp_path / "scopes.mp4")
    p = Workspace(tmp_path / "ws").create("scopes")
    a = ingest.ingest_file(p, src, src.name, move=False)
    provider, cached = stage_colour(p, a)
    assert cached is False and provider == "rgb_frames" and STAGES["colour"] == "2"
    _provider, shots = p.load_colour(a.asset_id)
    assert len(shots) >= 2
    for s in shots:
        assert len(s.luma_hist) == LUMA_BINS and sum(s.luma_hist) == pytest.approx(1.0, abs=2e-3)
        assert len(s.hue_hist) == HUE_BINS and 0.0 <= sum(s.hue_hist) <= 1.0 + 2e-3
    assert any(s.chroma_radius > 0.3 for s in shots)   # the primary-colour shot carries chroma
    assert any(s.chroma_radius < 0.1 for s in shots)   # the grey shot sits near neutral
    assert stage_colour(p, a)[1] is True

    reg = get_registry()
    m = reg.get("colorist").manifest
    assert "color_scopes" in m.tools and "color_scopes_valid" in {g.name for g in m.gates}
    belt = ToolBelt("colorist", m.tools, p)
    r = belt.call("color_scopes", asset_id=a.asset_id)
    assert r["cached"] is True and r["provider"] == "rgb_frames" and len(r["shots"]) == len(shots)
    assert r["shots"][0]["luma_hist"] == shots[0].luma_hist
    assert {"chroma_u", "chroma_v", "chroma_radius", "chroma_spread", "hue_hist", "clipped_highlights", "crushed_shadows"} <= set(r["shots"][0])


def _scope_shot(shot_id, start, end):
    sc = measure_scopes(_frames((0.5, 0.5, 0.5)))
    return ShotColour(shot_id=shot_id, asset_id="a1", start_ms=start, end_ms=end, **sc)


def _gate(project, scopes):
    out = type("O", (), {"data": {"scopes": scopes}})()
    return GATES["color_scopes_valid"](GateContext(project=project, task={}, plan_before=None, plan_after=None,
                                                   output=out, rules=get_registry().get("colorist").rules,
                                                   assets={}, transcripts={}))


def test_color_scopes_gate_passes_skips_and_catches_seeded_defects(tmp_path):
    p = Workspace(tmp_path / "ws").create("gate")
    shots = [_scope_shot("s0", 0, 2000), _scope_shot("s1", 2000, 4000)]
    scenes = [Scene(scene_id="s0", asset_id="a1", start_ms=0, end_ms=2000).model_dump(),
              Scene(scene_id="s1", asset_id="a1", start_ms=2000, end_ms=4000).model_dump()]
    p.analysis_path("scene_index.json").write_text(json.dumps(scenes), encoding="utf-8")
    path = p.analysis_path("colour_a1.json")
    good = {"provider": "rgb_frames", "shots": [s.model_dump() for s in shots]}
    data = {"a1": {"provider": "rgb_frames", "shots": 2}}

    assert _gate(p, {}).status == "skipped"
    assert _gate(p, {"a1": {"provider": "none", "shots": 0}}).status == "skipped"
    path.write_text(json.dumps(good), encoding="utf-8")
    assert _gate(p, data).status == "passed"

    def check(mutator, run_data=None):
        bad = json.loads(json.dumps(good))
        mutator(bad)
        path.write_text(json.dumps(bad), encoding="utf-8")
        return _gate(p, run_data or data).status

    assert check(lambda r: r.update(provider="none")) == "failed"
    assert check(lambda r: r["shots"].pop()) == "failed"
    assert check(lambda r: r["shots"][0].update(shot_id="sX")) == "failed"
    assert check(lambda r: r["shots"][0].update(start_ms=50)) == "failed"
    assert check(lambda r: r["shots"][0].update(luma_hist=r["shots"][0]["luma_hist"][:-1])) == "failed"
    assert check(lambda r: r["shots"][0]["luma_hist"].__setitem__(0, 0.5)) == "failed"
    assert check(lambda r: r["shots"][0]["luma_hist"].__setitem__(0, float("nan"))) == "failed"
    assert check(lambda r: r["shots"][0]["luma_hist"].__setitem__(0, -0.1)) == "failed"
    assert check(lambda r: r["shots"][0].update(hue_hist=r["shots"][0]["hue_hist"][:-1])) == "failed"
    assert check(lambda r: r["shots"][0].update(hue_hist=[0.5] * HUE_BINS)) == "failed"
    assert check(lambda r: r["shots"][0].update(hue_hist=[0.0, 0.0, float("inf")] + [0.0] * (HUE_BINS - 3))) == "failed"
    assert check(lambda r: r["shots"][0].update(chroma_u=0.9)) == "failed"
    assert check(lambda r: r["shots"][0].update(chroma_v=-0.6)) == "failed"
    assert check(lambda r: r["shots"][0].update(chroma_radius=-1.0)) == "failed"
    assert check(lambda r: r["shots"][0].update(chroma_spread=float("nan"))) == "failed"
    assert check(lambda r: r["shots"][0].update(clipped_highlights=1.2)) == "failed"
    assert check(lambda r: r["shots"][0].update(crushed_shadows=-0.1)) == "failed"
    assert check(lambda r: None, {"a1": {"provider": "rgb_frames", "shots": 1}}) == "failed"  # run data differs
    path.unlink()
    assert _gate(p, data).status == "failed"

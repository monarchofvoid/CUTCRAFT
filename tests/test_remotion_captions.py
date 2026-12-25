"""Plan P5.5: Remotion caption/title overlay.

Unit tests (props shape, availability gating) always run. The full render test
runs only when Node + installed deps + an alpha-capable VP9 decoder exist;
otherwise the ASS path is the behaviour under test (fallback must never break).
"""
import shutil

import pytest

from cutcraft import demo
from cutcraft.config import Settings, set_settings
from cutcraft.core.schemas import CaptionStyle, Clip, EditPlan, Overlay
from cutcraft.core.store import Workspace, atomic_write_json
from cutcraft.media import ingest
from cutcraft.render import remotion as remotion_mod
from cutcraft.render.ffmpeg_renderer import render


def _project(tmp_path):
    src = demo.make_sample(tmp_path / "src")
    p = Workspace(tmp_path / "ws").create("remotion")
    a = ingest.ingest_file(p, src, src.name, move=False)
    tr = src.with_suffix(".transcript.json")
    if tr.exists():
        import json

        d = json.loads(tr.read_text(encoding="utf-8"))
        d["asset_id"] = a.asset_id
        atomic_write_json(p.analysis_path(f"transcript_{a.asset_id}.json"), d)
    return p, p.asset(a.asset_id)


def _plan(p, asset):
    plan = EditPlan(
        project_id=p.id,
        clips=[Clip(id="c1", asset_id=asset.asset_id, src_in_ms=0, src_out_ms=3000)],
        captions=CaptionStyle(enabled=True, size=84),
        overlays=[Overlay(id="o1", kind="title", text="Pricing Mistakes", start_ms=200, end_ms=2500, position="top")],
    )
    return p.commit_plan(plan, "test plan", "user")


def test_build_props_shape(tmp_path):
    set_settings(Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock").ensure())
    p, asset = _project(tmp_path)
    plan = _plan(p, asset)
    props = remotion_mod.build_props(plan, p.transcripts(), 320, 568, 30)
    assert props is not None
    assert props["durationMs"] > 0 and props["fps"] == 30
    assert props["groups"] and props["groups"][0]["words"]
    assert props["overlays"][0]["text"] == "Pricing Mistakes"
    assert props["style"]["sizePx"] > 0


def test_render_overlay_none_when_unavailable(tmp_path, monkeypatch):
    set_settings(Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock").ensure())
    p, asset = _project(tmp_path)
    plan = _plan(p, asset)
    monkeypatch.setattr(remotion_mod, "available", lambda: False)
    assert remotion_mod.render_overlay(p, plan, 30, 320, 568, tmp_path) is None


def test_ass_path_unchanged_by_default(tmp_path):
    set_settings(Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock").ensure())
    p, asset = _project(tmp_path)
    plan = _plan(p, asset)
    man = render(p, plan, "preview")
    assert man["captions"] is True and man["captions_renderer"] == "ass"


@pytest.mark.skipif(not remotion_mod.available(), reason="Remotion deps/Node not installed (see cutcraft/remotion)")
def test_remotion_render_end_to_end(tmp_path):
    set_settings(Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock",
                          captions_renderer="remotion").ensure())
    p, asset = _project(tmp_path)
    plan = _plan(p, asset)
    man = render(p, plan, "preview")
    assert man["captions_renderer"] == "remotion"
    assert (p.root / man["path"]).exists()
    import subprocess

    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0",
                            str(p.resolve(man["path"]))], capture_output=True, text=True)
    assert "video" in probe.stdout and "audio" in probe.stdout

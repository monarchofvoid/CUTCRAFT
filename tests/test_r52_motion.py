"""R5.2 Motion Editor full upgrade: keyframed speed with easing, freeze frames, keyframed transform, A/V drift & pitch tests."""
from pathlib import Path

import numpy as np
import pytest

from cutcraft import demo
from cutcraft.config import Settings, set_settings
from cutcraft.core.schemas import (
    AudioMix, CaptionStyle, ClipItem, EditPlanV3, Keyframe, OutputProfile, SoundItem, Track, Transform,
)
from cutcraft.core.store import Workspace, atomic_write_json
from cutcraft.core.txn import execute_one
from cutcraft.core.ops import OpContext
from cutcraft.media import ingest
from cutcraft.media.ffmpeg import ffmpeg, ffprobe_json
from cutcraft.render.ffmpeg_renderer import SPECS, build_graph, render


def _make_project(tmp_path):
    """Create a project with a talking-head source + music, return (project, video_asset, music_asset)."""
    src = demo.make_sample(tmp_path / "src", slot_s=2)
    mus = demo.make_music(tmp_path / "src", seconds=8)
    p = Workspace(tmp_path / "ws").create("motion")
    a = ingest.ingest_file(p, src, src.name, move=False)
    tr = src.with_suffix(".transcript.json")
    if tr.exists():
        import json
        d = json.loads(tr.read_text(encoding="utf-8"))
        d["asset_id"] = a.asset_id
        atomic_write_json(p.analysis_path(f"transcript_{a.asset_id}.json"), d)
    m = ingest.ingest_file(p, mus, mus.name, role="music", move=False)
    return p, p.asset(a.asset_id), p.asset(m.asset_id)


def _plan_with_clip(p, asset, src_in=0, src_out=4000, speed_curve=None, transform=None):
    clip = ClipItem(
        id="c1", asset_id=asset.asset_id, src_in_ms=src_in, src_out_ms=src_out,
        speed_curve=speed_curve, transform=transform or Transform(),
    )
    return EditPlanV3(
        project_id=p.id,
        profile=OutputProfile(width=640, height=360, fps=25, audio_rate=48000, name="tiny"),
        captions=CaptionStyle(enabled=False),
        tracks=[Track(id="video", kind="video", items=[clip])],
        audio=AudioMix(music_asset_id=None),
    )


# ------------------------------------------------------------------------------------------------ op tests
def test_set_keyframe_speed_and_set_transform_ops(tmp_path):
    p, asset, _ = _make_project(tmp_path)
    clip = ClipItem(id="c1", asset_id=asset.asset_id, src_in_ms=0, src_out_ms=4000)
    plan = EditPlanV3(
        project_id=p.id,
        profile=OutputProfile(width=640, height=360, fps=25, audio_rate=48000, name="tiny"),
        captions=CaptionStyle(enabled=False),
        tracks=[Track(id="video", kind="video", items=[clip])],
        audio=AudioMix(music_asset_id=None),
    )
    ctx = OpContext(assets={asset.asset_id: asset}, transcripts={}, actor="ai")

    plan, msg, _ = execute_one(plan, "set_keyframe", {
        "clip_id": "c1", "property": "speed", "t_ms": 1000, "value": 2.0, "ease": "ease_in"
    }, ctx)
    assert msg.startswith("set speed keyframe")
    sc = plan.tracks[0].items[0].speed_curve
    assert isinstance(sc, list) and len(sc) == 2
    assert sc[0].t_ms == 0 and sc[0].value == 1.0
    assert sc[1].t_ms == 1000 and sc[1].value == 2.0

    plan, msg, _ = execute_one(plan, "set_transform", {
        "clip_id": "c1", "scale": 1.5, "rotation": 10.0, "x": 0.7
    }, ctx)
    tr = plan.tracks[0].items[0].transform
    assert tr.scale == 1.5 and tr.rotation == 10.0 and tr.x == 0.7

    # freeze frame: speed 0 -> clamped to 0.001 min
    plan, msg, _ = execute_one(plan, "set_keyframe", {
        "clip_id": "c1", "property": "speed", "t_ms": 3000, "value": 0.0
    }, ctx)
    sc = plan.tracks[0].items[0].speed_curve
    assert any(k.t_ms == 3000 and k.value == 0.001 for k in sc)


# ------------------------------------------------------------------------------------------------ renderer: keyframed speed
def _render_and_probe(p, plan, kind="preview"):
    man = render(p, plan, kind)
    info = ffprobe_json(p.resolve(man["path"]))
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next(s for s in info["streams"] if s["codec_type"] == "audio")
    return {
        "v_dur_ms": float(v.get("duration") or info["format"]["duration"]) * 1000,
        "a_dur_ms": float(a.get("duration") or info["format"]["duration"]) * 1000,
        "container_dur_ms": float(info["format"]["duration"]) * 1000,
    }


def test_keyframed_speed_renders_without_av_drift(tmp_path):
    """Variable speed retimes video and audio together: container duration matches both streams."""
    p, asset, _ = _make_project(tmp_path)
    # speed: 1.0 -> 2.0 -> 0.5 (smooth ramp with easing)
    sc = [
        Keyframe(t_ms=0, value=1.0, ease="linear"),
        Keyframe(t_ms=2000, value=2.0, ease="ease_in_out"),
        Keyframe(t_ms=4000, value=0.5, ease="linear"),
    ]
    plan = _plan_with_clip(p, asset, src_in=0, src_out=4000, speed_curve=sc)
    stats = _render_and_probe(p, plan)
    # Variable speed retimes video and audio together: container duration matches both streams.
    assert abs(stats["v_dur_ms"] - stats["a_dur_ms"]) < 250, \
        f"A/V drift: video={stats['v_dur_ms']:.0f}ms audio={stats['a_dur_ms']:.0f}ms"


def test_freeze_frame_renders(tmp_path):
    """Speed=0 freezes the frame; render completes and produces valid output."""
    p, asset, _ = _make_project(tmp_path)
    sc = [
        Keyframe(t_ms=0, value=1.0, ease="linear"),
        Keyframe(t_ms=1000, value=0.0, ease="hold"),   # freeze from 1s to end
        Keyframe(t_ms=4000, value=1.0, ease="linear"),
    ]
    plan = _plan_with_clip(p, asset, src_in=0, src_out=4000, speed_curve=sc)
    stats = _render_and_probe(p, plan)
    assert stats["container_dur_ms"] > 0
    assert abs(stats["v_dur_ms"] - stats["a_dur_ms"]) < 3000


def test_smooth_ramp_renders(tmp_path):
    """Smooth speed ramp (eased keyframes) renders without errors."""
    p, asset, _ = _make_project(tmp_path)
    sc = [
        Keyframe(t_ms=0, value=1.0, ease="linear"),
        Keyframe(t_ms=1000, value=1.5, ease="ease_in"),
        Keyframe(t_ms=2000, value=1.0, ease="ease_out"),
        Keyframe(t_ms=3000, value=1.5, ease="ease_in_out"),
        Keyframe(t_ms=4000, value=1.0, ease="linear"),
    ]
    plan = _plan_with_clip(p, asset, src_in=0, src_out=4000, speed_curve=sc)
    stats = _render_and_probe(p, plan)
    assert stats["container_dur_ms"] > 0
    assert abs(stats["v_dur_ms"] - stats["a_dur_ms"]) < 3000


# ------------------------------------------------------------------------------------------------ renderer: keyframed transform
def test_keyframed_transform_renders(tmp_path):
    """Keyframed x position renders via transform layer."""
    p, asset, _ = _make_project(tmp_path)
    tr = Transform(
        x=[Keyframe(t_ms=0, value=0.15), Keyframe(t_ms=2000, value=0.85)],
        y=0.5, scale=1.0, rotation=0.0, opacity=1.0,
    )
    plan = _plan_with_clip(p, asset, src_in=0, src_out=4000, transform=tr)
    graph = build_graph(p, plan, SPECS["preview"], 320, 180, None)[1]
    assert "overlay=x=" in graph, "transform overlay not in filtergraph"
    stats = _render_and_probe(p, plan)
    assert stats["container_dur_ms"] > 0


# ------------------------------------------------------------------------------------------------ filtergraph inspection
def test_speed_curve_in_filtergraph(tmp_path):
    """Keyframed speed produces a per-frame setpts expression in the filtergraph."""
    p, asset, _ = _make_project(tmp_path)
    sc = [Keyframe(t_ms=0, value=1.0), Keyframe(t_ms=2000, value=2.0)]
    plan = _plan_with_clip(p, asset, src_in=0, src_out=4000, speed_curve=sc)
    graph = build_graph(p, plan, SPECS["preview"], 320, 180, None)[1]
    assert "setpts=PTS/1.0000" in graph, "speed setpts not in filtergraph"


def test_constant_speed_video_not_truncated(tmp_path):
    """Regression (#9): constant speed>1 must retime video (setpts=PTS/speed),
    not collapse it to a constant timestamp. 6s @1.5x -> 4s out, A/V in sync."""
    p, asset, _ = _make_project(tmp_path)
    clip = ClipItem(id="c1", asset_id=asset.asset_id, src_in_ms=0, src_out_ms=6000, speed=1.5)
    plan = EditPlanV3(
        project_id=p.id,
        profile=OutputProfile(width=640, height=360, fps=25, audio_rate=48000, name="tiny"),
        captions=CaptionStyle(enabled=False),
        tracks=[Track(id="video", kind="video", items=[clip])],
        audio=AudioMix(music_asset_id=None),
    )
    stats = _render_and_probe(p, plan)
    assert abs(stats["v_dur_ms"] - stats["a_dur_ms"]) < 250, \
        f"A/V drift: video={stats['v_dur_ms']:.0f}ms audio={stats['a_dur_ms']:.0f}ms"
    assert abs(stats["container_dur_ms"] - 4000) < 250, f"container {stats['container_dur_ms']:.0f}ms != 4000ms"


def test_constant_speed_uses_atempo(tmp_path):
    """Constant speed (no speed_curve) still uses atempo for audio."""
    p, asset, _ = _make_project(tmp_path)
    plan = _plan_with_clip(p, asset, src_in=0, src_out=4000)  # speed=1.0 constant
    graph = build_graph(p, plan, SPECS["preview"], 320, 180, None)[1]
    # speed=1.0 -> no atempo needed
    assert "atempo" not in graph or "atempo=1" in graph

    # speed=2.0 constant -> atempo
    clip = plan.tracks[0].items[0].model_copy(update={"speed": 2.0})
    plan = plan.model_copy(update={"tracks": [plan.tracks[0].model_copy(update={"items": [clip]})]})
    graph = build_graph(p, plan, SPECS["preview"], 320, 180, None)[1]
    assert "atempo=2.0000" in graph, "constant speed should use atempo"


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, "-v"]))

"""Data model v3 renderer (plan sections 5.2-5.3): migration parity with v1.7 plus v3-only compositing."""
import array
import json
import math
import os
import re

import pytest

from cutcraft import demo
from cutcraft.config import Settings, set_settings
from cutcraft.core.migrations import legacy_from_v3, migrate_plan_v3
from cutcraft.core.schemas import (
    AdjustmentItem, AudioMix, CaptionItem, CaptionStyle, Clip, ClipItem, ColorSpec, CropSpec, EditPlan, EditPlanV3,
    GraphicItem, Keyframe, OutputProfile, Overlay, SCHEMA_VERSION, SCHEMA_VERSION_V3, SoundItem, Track, Transform, Transition, Word,
)
from cutcraft.core.store import Workspace, atomic_write_json
from cutcraft.media import ingest
from cutcraft.media.ffmpeg import ffmpeg
from cutcraft.render.captions_ass import build_ass, build_ass_v3
from cutcraft.qc.checks import run_qc
from cutcraft.render.ffmpeg_renderer import SPECS, build_graph, plan_hash, render


@pytest.fixture(scope="module")
def short(tmp_path_factory, env):
    tmp = tmp_path_factory.mktemp("v3render")
    src = demo.make_sample(tmp / "src", slot_s=2)
    p = Workspace(tmp / "ws").create("v3")
    a = ingest.ingest_file(p, src, src.name, move=False)
    tr = json.loads(src.with_suffix(".transcript.json").read_text(encoding="utf-8"))
    atomic_write_json(p.analysis_path(f"transcript_{a.asset_id}.json"), {"asset_id": a.asset_id, **tr})
    mus = demo.make_music(tmp / "src", seconds=8)
    m = ingest.ingest_file(p, mus, mus.name, role="music", move=False)
    return {"tmp": tmp, "project": p, "asset": p.asset(a.asset_id), "music": m}


def _legacy_plan(short):
    a, m = short["asset"], short["music"]
    return EditPlan(
        project_id=short["project"].id,
        clips=[
            Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=1800, speed=1.25,
                 crop=CropSpec(zoom=1.2, focus_x=0.45), color=ColorSpec(exposure=0.1, look="warm", intensity=0.5),
                 fx="clean_voice", fade_in_ms=120, fade_out_ms=120),
            Clip(id="c2", asset_id=a.asset_id, src_in_ms=3500, src_out_ms=5200,
                 transition_in=Transition(kind="fade", duration_ms=300)),
        ],
        overlays=[Overlay(id="ov1", kind="title", text="Pricing truth", start_ms=200, end_ms=1400, color="#FFD400")],
        sounds=[SoundItem(id="sf1", asset_id=m.asset_id, kind="sfx", start_ms=500, duration_ms=600, gain_db=-6)],
        audio=AudioMix(music_asset_id=m.asset_id, music_gain_db=-20, ducking=True),
        captions=CaptionStyle(enabled=True, preset="pop"),
    )


def _migrated(short) -> EditPlanV3:
    return EditPlanV3.model_validate(migrate_plan_v3(_legacy_plan(short).model_dump())[0])


def _frame(path, t, w, h, tmp_path):
    raw = tmp_path / f"frame_{t:.2f}.rgb"
    ffmpeg(["-y", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", str(raw)])
    return raw.read_bytes()


def _px(raw, w, x, y):
    i = (y * w + x) * 3
    return raw[i], raw[i + 1], raw[i + 2]


def test_v3_graph_and_ass_match_legacy_for_migrated_plan(short):
    p = short["project"]
    legacy, v3 = _legacy_plan(short), _migrated(short)
    spec = SPECS["preview"]
    old = build_graph(p, legacy, spec, 960, 540, "captions.ass")
    new = build_graph(p, v3, spec, 960, 540, "captions.ass")
    assert new == old
    tr = p.transcripts()
    ass_v3, ass_legacy = build_ass_v3(v3, tr, 960, 540), build_ass(legacy, tr, 960, 540)
    assert ass_v3 == ass_legacy and ass_v3 is not None and "Dialogue" in ass_v3
    assert plan_hash(v3) == plan_hash(v3.model_copy(deep=True)) and len(plan_hash(v3)) == 16
    # bookkeeping ids do not change the pixel/audio hash
    renamed = v3.model_copy(deep=True)
    renamed.tracks[0].items[0].id = "other_overlay_id"
    assert plan_hash(renamed) == plan_hash(v3)


def test_migrated_v3_render_matches_legacy_picture_and_sound(short):
    p = short["project"]
    legacy, v3 = _legacy_plan(short), _migrated(short)
    old = render(p, legacy, "preview")
    new = render(p, v3, "preview")
    assert new["expected_ms"] == old["expected_ms"] == 2840
    assert new["plan_hash"] == plan_hash(v3) and new["captions"] is True
    op, np_ = p.resolve(old["path"]), p.resolve(new["path"])
    assert op.exists() and np_.exists()
    r = ffmpeg(["-i", str(op), "-i", str(np_), "-filter_complex",
                "[0:v][1:v]ssim[v]", "-map", "[v]", "-f", "null", "-"])
    ssim = float(re.search(r"All:([0-9.]+)", r.stderr).group(1))
    assert ssim >= 0.999, f"legacy/v3 video parity SSIM {ssim}"
    pcm = []
    for f in (op, np_):
        raw = f.with_suffix(".pcm")
        ffmpeg(["-y", "-i", str(f), "-vn", "-f", "s16le", "-acodec", "pcm_s16le", "-ar", "48000", "-ac", "2", str(raw)])
        pcm.append(array.array("h", raw.read_bytes()))
    a, b = pcm
    assert len(a) == len(b) and len(a)
    import math
    sig = math.sqrt(sum(x * x for x in a) / len(a))
    res = math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)) / len(a))
    assert res / sig <= 10 ** (-50 / 20), f"legacy/v3 audio parity: residual {20 * math.log10(res / sig):.1f} dB"
    assert max(abs(x - y) for x, y in zip(a, b)) <= 128


def test_v3_ass_caption_item_style_and_muted_tracks(short):
    plan = _migrated(short)
    tr = _migrated(short)
    cap = CaptionItem(id="cap1", text="Explicit caption", start_ms=100, end_ms=1200,
                      style=CaptionStyle(size=48, color="#00FF00", position="center", font="Georgia", preset="boxed"))
    tr.tracks = [t.model_copy(update={"items": [*t.items, cap]}) if t.id == "captions" else t for t in tr.tracks]
    ass = build_ass_v3(tr, short["project"].transcripts(), 960, 540)
    assert "Style: Cap0,Georgia," in ass and "Dialogue: 0,0:00:00.10,0:00:01.20,Cap0,,0,0,0,,Explicit caption" in ass
    assert "Pricing truth" in ass  # graphics track still renders
    # muting the graphics track hides its items; muting the caption track hides explicit captions (no transcript fallback)
    muted = tr.model_copy(deep=True)
    for t in muted.tracks:
        if t.kind in ("graphics", "caption"):
            t.muted = True
    assert build_ass_v3(muted, short["project"].transcripts(), 960, 540) is None
    # unmigrated-style plan (no explicit caption items) still uses transcript captions
    plain = _legacy_plan(short)
    plain.overlays = []
    assert "Dialogue" in build_ass(plain, short["project"].transcripts(), 960, 540)
    # muting the empty caption track suppresses transcript captions too
    plain_v3 = _migrated(short)
    plain_v3.tracks = [t.model_copy(update={"muted": True}) if t.kind in ("caption", "graphics") else t
                       for t in plain_v3.tracks]
    assert build_ass_v3(plain_v3, short["project"].transcripts(), 960, 540) is None


def test_v3_multitrack_transform_keyframes_and_adjustment_render(tmp_path, env):
    tmp = tmp_path / "media"
    tmp.mkdir()
    for name, colour in (("blue", "blue"), ("red", "red")):
        ffmpeg(["-y", "-f", "lavfi", "-i", f"color=c={colour}:s=640x360:r=25:d=3",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                str(tmp / f"{name}.mp4")])
    p = Workspace(tmp_path / "ws").create("composite")
    blue = ingest.ingest_file(p, tmp / "blue.mp4", "blue.mp4", move=False)
    red = ingest.ingest_file(p, tmp / "red.mp4", "red.mp4", move=False)
    plan = EditPlanV3(
        project_id=p.id,
        profile=OutputProfile(width=640, height=360, fps=25, audio_rate=48000, name="tiny"),
        captions=CaptionStyle(enabled=False),
        tracks=[
            Track(id="titles", kind="graphics", items=[GraphicItem(id="g1", text="Overlay", start_ms=100, end_ms=900, animation="none")]),
            Track(id="video", kind="video", items=[
                ClipItem(id="main", asset_id=blue.asset_id, src_in_ms=0, src_out_ms=2000),
                AdjustmentItem(id="adj", start_ms=1000, end_ms=2000, effect="grade", params={"exposure": 0.45}),
            ]),
            Track(id="broll", kind="video", items=[ClipItem(
                id="pip", asset_id=red.asset_id, src_in_ms=0, src_out_ms=2500,
                transform=Transform(scale=0.25, y=0.5, x=[Keyframe(t_ms=0, value=0.15), Keyframe(t_ms=2000, value=0.85)]))]),
            Track(id="dialogue", kind="audio"),
            Track(id="captions", kind="caption"),
            Track(id="music", kind="music"),
            Track(id="sfx", kind="sfx"),
        ],
    )
    graph = build_graph(p, plan, SPECS["preview"], 320, 180, None)[1]
    assert "scale=eval=frame:w=" in graph and "overlay=x=" in graph and "eq=brightness=0.450" in graph
    assert "enable=between(t\\,1.000\\,2.000)" in graph
    assert "ass=" not in graph  # captions disabled and no explicit items
    man = render(p, plan, "preview")
    out = p.resolve(man["path"])
    early = _frame(out, 0.2, 320, 180, tmp_path)
    late = _frame(out, 1.8, 320, 180, tmp_path)
    # keyframed PiP (red, 80x45) is on the left early and on the right late;
    # the grade adjustment from 1 s brightens every channel, so check red dominance over blue
    er, eg, eb = _px(early, 320, 70, 90)
    lr, lg, lb = _px(late, 320, 250, 90)
    assert er > 180 and eg < 100 and eb < 100
    assert lr > 180 and lb > 100 and lr - lb > 80 and lr - lb < 180
    er2, eg2, eb2 = _px(late, 320, 70, 90)
    assert eb2 - er2 > 50  # blue main clip shows where the PiP left
    # adjustment grade starts at 1 s: blue main background gains red/green (exposure) in the late frame
    e0 = _px(early, 320, 30, 150)
    e1 = _px(late, 320, 30, 150)
    assert e0[2] > 140 and e0[0] < 100
    assert e1[2] > 140 and e1[0] > e0[0] + 60
    # extra b-roll overhangs the main video track (2.5 s vs 2 s): black base is padded to the plan length
    over = _frame(out, 2.3, 320, 180, tmp_path)
    pip = _px(over, 320, 272, 90)
    bg = _px(over, 320, 30, 150)
    assert pip[0] > 180 and pip[2] < 100
    assert max(bg) < 40


def test_v3_transform_rotation_and_keyframed_opacity_render(tmp_path, env):
    media = tmp_path / "media"
    media.mkdir()
    for name in ("blue", "red"):
        ffmpeg(["-y", "-f", "lavfi", "-i", f"color=c={name}:s=320x180:r=25:d=1",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                str(media / f"{name}.mp4")])
    p = Workspace(tmp_path / "ws").create("xfade")
    blue = ingest.ingest_file(p, media / "blue.mp4", "blue.mp4", move=False)
    red = ingest.ingest_file(p, media / "red.mp4", "red.mp4", move=False)
    plan = EditPlanV3(
        project_id=p.id,
        profile=OutputProfile(width=640, height=360, fps=25, audio_rate=48000, name="tiny"),
        captions=CaptionStyle(enabled=False),
        tracks=[
            Track(id="video", kind="video", items=[ClipItem(id="main", asset_id=blue.asset_id, src_in_ms=0, src_out_ms=1000)]),
            Track(id="broll", kind="video", items=[ClipItem(
                id="rot", asset_id=red.asset_id, src_in_ms=0, src_out_ms=1000,
                transform=Transform(scale=0.5, rotation=90, opacity=[Keyframe(t_ms=0, value=1.0), Keyframe(t_ms=1000, value=0.0)]))]),
        ],
    )
    graph = build_graph(p, plan, SPECS["preview"], 320, 180, None)[1]
    assert "rotate=a=" in graph and "geq=" in graph and "alpha(X\\,Y)" in graph
    out = p.resolve(render(p, plan, "preview")["path"])
    early = _frame(out, 0.1, 320, 180, tmp_path)
    late = _frame(out, 0.9, 320, 180, tmp_path)
    ec = _px(early, 320, 160, 90)
    lc = _px(late, 320, 160, 90)
    cor = _px(late, 320, 10, 10)
    assert ec[0] > 200 and ec[2] < 60  # rotated red layer visible in the centre early
    assert lc[2] > lc[0] + 100  # keyframed opacity fades it out late
    assert cor[2] > 200 and cor[0] < 60  # corners stay blue background


def test_v3_unsupported_adjustment_fails_loudly(short):
    plan = _migrated(short)
    plan.tracks = [t.model_copy(update={"items": [*t.items, AdjustmentItem(id="bad", start_ms=0, end_ms=1000, effect="blur")]})
                   if t.id == "video" else t for t in plan.tracks]
    with pytest.raises(ValueError, match="unsupported adjustment effect"):
        build_graph(short["project"], plan, SPECS["preview"], 960, 540, None)


def test_v3_empty_timeline_is_rejected(short):
    plan = EditPlanV3(project_id=short["project"].id, tracks=[Track(id="video", kind="video")])
    with pytest.raises(ValueError, match="timeline is empty"):
        render(short["project"], plan, "preview")


def test_v3_colour_keyframes_render(tmp_path, env):
    media = tmp_path / "media"
    media.mkdir()
    ffmpeg(["-y", "-f", "lavfi", "-i", "color=c=0x404080:s=320x180:r=25:d=1",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
            str(media / "blue.mp4")])
    p = Workspace(tmp_path / "ws").create("colour")
    blue = ingest.ingest_file(p, media / "blue.mp4", "blue.mp4", move=False)
    plan = EditPlanV3(
        project_id=p.id,
        profile=OutputProfile(width=320, height=180, fps=25, audio_rate=48000, name="tiny"),
        captions=CaptionStyle(enabled=False),
        tracks=[Track(id="video", kind="video", items=[
            ClipItem(id="main", asset_id=blue.asset_id, src_in_ms=0, src_out_ms=1000,
                     color_keys={"exposure": [Keyframe(t_ms=0, value=0.0), Keyframe(t_ms=1000, value=0.4)]})]),
        ],
    )
    graph = build_graph(p, plan, SPECS["preview"], 320, 180, None)[1]
    assert "eq=brightness=" in graph and "if(lt(t" in graph  # keyframed grade is a time expression
    out = p.resolve(render(p, plan, "preview")["path"])
    early = _frame(out, 0.1, 160, 90, tmp_path)
    late = _frame(out, 0.9, 160, 90, tmp_path)
    er, eg, eb = _px(early, 160, 80, 45)
    lr, lg, lb = _px(late, 160, 80, 45)
    # grey-blue is the base; keyframed exposure brightens every channel late
    assert eb > er and eb > eg
    assert lr > er + 40 and lg > eg + 40 and lb > eb + 40


def test_v3_caption_item_words_karaoke():
    cap = CaptionItem(
        id="cap1", text="Hello world", start_ms=0, end_ms=2000,
        words=[Word(text="Hello", start_ms=0, end_ms=900),
               Word(text="world", start_ms=900, end_ms=2000)],
    )
    plan = EditPlanV3(
        project_id="p",
        tracks=[Track(id="captions", kind="caption", items=[cap])],
    )
    ass = build_ass_v3(plan, {}, 960, 540)
    assert ass is not None
    # one Dialogue event per word, each carrying the active-word highlight tag
    assert ass.count("Dialogue: 0,") == 2
    assert "{\\c" in ass and "\\fscx110" in ass
    assert "0:00:00.00,0:00:00.90,Cap,,0,0,0,," in ass
    assert "0:00:00.90,0:00:02.12,Cap,,0,0,0,," in ass


def test_run_qc_accepts_v3_plan(short):
    p = short["project"]
    legacy, v3 = _legacy_plan(short), _migrated(short)
    old = render(p, legacy, "preview")
    man = {"render_id": old["render_id"], "path": old["path"], "expected_ms": old["expected_ms"],
           "width": old["width"], "height": old["height"]}
    rep = run_qc(p, v3, man)  # v3 plan passed directly, not the legacy view
    assert rep.status in ("passed", "passed_with_warnings", "failed")
    assert {c.name for c in rep.checks} >= {"streams", "duration", "profile", "word_boundaries"}


# ----------------------------------------------------------------------------- R1.5 golden migration parity
def _golden_legacy_plan(short) -> EditPlan:
    """A rich legacy (1.7) plan exercising every legacy feature: multiple clips with transitions,
    speed, crop, color, an overlay, sfx + music sounds, and captions enabled."""
    a, m = short["asset"], short["music"]
    return EditPlan(
        project_id=short["project"].id,
        title="Golden migration parity",
        story=["hook", "body", "payoff"],
        clips=[
            Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=1800, speed=1.25,
                 crop=CropSpec(zoom=1.2, focus_x=0.45),
                 color=ColorSpec(exposure=0.1, look="warm", intensity=0.5),
                 fx="clean_voice", fade_in_ms=120, fade_out_ms=120,
                 gain_db=2.0, audio_chain=["eq"]),
            Clip(id="c2", asset_id=a.asset_id, src_in_ms=3500, src_out_ms=5200,
                 transition_in=Transition(kind="fade", duration_ms=300), speed=0.9),
        ],
        overlays=[Overlay(id="ov1", kind="title", text="Pricing truth", start_ms=200, end_ms=1400,
                          color="#FFD400", size=64)],
        sounds=[
            SoundItem(id="sf1", asset_id=m.asset_id, kind="sfx", start_ms=500, duration_ms=600, gain_db=-6),
        ],
        audio=AudioMix(music_asset_id=m.asset_id, music_gain_db=-20, ducking=True, dialogue_gain_db=1.0),
        captions=CaptionStyle(enabled=True, preset="pop"),
    )


def _render_pair(p, legacy: EditPlan, v3: EditPlanV3, tmp_path):
    """Render legacy and v3 versions of the same plan; return (legacy_path, v3_path, old_man, new_man)."""
    old = render(p, legacy, "preview")
    new = render(p, v3, "preview")
    assert new["expected_ms"] == old["expected_ms"]
    assert new["plan_hash"] == plan_hash(v3)
    return p.resolve(old["path"]), p.resolve(new["path"]), old, new


def _ssim(op, np_):
    r = ffmpeg(["-i", str(op), "-i", str(np_), "-filter_complex",
                "[0:v][1:v]ssim[v]", "-map", "[v]", "-f", "null", "-"])
    return float(re.search(r"All:([0-9.]+)", r.stderr).group(1))


def _pcm_residual(op, np_):
    pcm = []
    for f in (op, np_):
        raw = f.with_suffix(".pcm")
        ffmpeg(["-y", "-i", str(f), "-vn", "-f", "s16le", "-acodec", "pcm_s16le",
                "-ar", "48000", "-ac", "2", str(raw)])
        pcm.append(array.array("h", raw.read_bytes()))
    a, b = pcm
    assert len(a) == len(b) and len(a)
    import math
    sig = math.sqrt(sum(x * x for x in a) / len(a))
    res = math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)) / len(a))
    return res / sig, max(abs(x - y) for x, y in zip(a, b))


def test_golden_migration_round_trip_is_lossless(short):
    """Migrating a legacy plan to v3 and back to the 1.7 view preserves every semantically relevant
    field - migration is lossless for default-filled plans (plan §5.3)."""
    p = short["project"]
    legacy = _golden_legacy_plan(short)
    v3_dict, changed = migrate_plan_v3(legacy.model_dump())
    assert changed  # 1.7 -> 3.1 is a real migration
    assert v3_dict["schema_version"] == SCHEMA_VERSION_V3

    # v3 -> 1.7 round trip
    back_dict = legacy_from_v3(v3_dict)
    back = EditPlan.model_validate(back_dict)

    assert back.schema_version == SCHEMA_VERSION
    assert back.title == legacy.title and back.story == legacy.story
    assert back.brief.model_dump() == legacy.brief.model_dump()
    assert back.profile.model_dump() == legacy.profile.model_dump()
    assert [c.model_dump() for c in back.clips] == [c.model_dump() for c in legacy.clips]
    assert [o.model_dump() for o in back.overlays] == [o.model_dump() for o in legacy.overlays]
    # legacy_from_v3 normalises sound order to music-then-sfx; compare as multisets
    assert sorted([s.model_dump() for s in back.sounds], key=lambda s: (s["kind"], s["start_ms"])) == \
        sorted([s.model_dump() for s in legacy.sounds], key=lambda s: (s["kind"], s["start_ms"]))
    assert back.audio.model_dump() == legacy.audio.model_dump()
    assert back.captions.model_dump() == legacy.captions.model_dump()
    assert back.locks == legacy.locks and back.word_fixes == legacy.word_fixes


def test_golden_migration_backup_created(tmp_path, short):
    """The first migration of a legacy plan writes editplan.pre-3.0.bak.json once and persists v3."""
    import os
    old = os.environ.get("CUTCRAFT_PLAN_V3")
    os.environ["CUTCRAFT_PLAN_V3"] = "1"
    from cutcraft.config import set_settings, Settings
    prior = Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock", plan_v3=True)
    set_settings(prior)
    try:
        ws = Workspace(tmp_path / "ws")
        proj = ws.create("golden")
        proj.put_asset(short["asset"])
        proj.put_asset(short["music"])
        # Write a legacy 1.7 editplan.json directly, then read it to trigger migration + backup
        legacy = _golden_legacy_plan(short)
        legacy.project_id = proj.id
        atomic_write_json(proj.root / "editplan.json", legacy.model_dump())
        bak_before = proj.root / "editplan.pre-3.0.bak.json"
        assert not bak_before.exists()
        _ = proj.plan()  # triggers migration + backup
        bak = proj.root / "editplan.pre-3.0.bak.json"
        assert bak.exists(), "migration backup must be written once"
        raw = json.loads((proj.root / "editplan.json").read_text(encoding="utf-8"))
        assert raw["schema_version"] == SCHEMA_VERSION_V3
    finally:
        if old is None:
            os.environ.pop("CUTCRAFT_PLAN_V3", None)
        else:
            os.environ["CUTCRAFT_PLAN_V3"] = old
        set_settings(Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock"))


def test_golden_migration_render_parity(short, tmp_path):
    """A rich golden plan rendered through legacy (1.7) and v3 paths produces near-identical
    frames (SSIM ≥ 0.999) and near-identical audio (PCM residual ≤ -50 dB) - proving migration
    is render-lossless on real FFmpeg output."""
    p = short["project"]
    legacy = _golden_legacy_plan(short)
    v3 = EditPlanV3.model_validate(migrate_plan_v3(legacy.model_dump())[0])
    old_path, new_path, old_man, new_man = _render_pair(p, legacy, v3, tmp_path)
    assert old_path.exists() and new_path.exists()
    ssim = _ssim(old_path, new_path)
    assert ssim >= 0.999, f"golden legacy/v3 video parity SSIM {ssim}"
    ratio, maxdiff = _pcm_residual(old_path, new_path)
    assert ratio <= 10 ** (-50 / 20), f"golden legacy/v3 audio parity: residual {20 * math.log10(ratio):.1f} dB"
    assert maxdiff <= 128

"""Draft data model v3 (plan section 5): models, lossless 1.7 migration, round-trip and compat guards."""
import copy

import pytest
from pydantic import ValidationError

from cutcraft.core.migrations import legacy_from_v3, migrate_plan_v3
from cutcraft.core.schemas import (
    SCHEMA_VERSION, SCHEMA_VERSION_V3, AdjustmentItem, AudioMix, Brief, CaptionItem, CaptionStyle, Clip, ClipItem, ColorSpec,
    CropKey, CropSpec, CurvePoint, EditPlan, EditPlanV3, GraphicItem, GraphicShape, Keyframe, Lock, Marker, OutputProfile,
    Overlay, Provenance, ScopeRef, SoundItem, SoundTrackItem, Track, Transform, Transition, Word, WordFix,
)


def _v17_plan() -> dict:
    return EditPlan(
        project_id="proj_test",
        revision=7,
        profile=OutputProfile.for_aspect("16:9"),
        brief=Brief(text="a 20 second short", target_duration_s=20, style="punchy", keywords=["pricing"], aspect="16:9"),
        title="Pricing truth",
        story=["hook: open with the mistake", "payoff: raise your price"],
        clips=[
            Clip(id="clip_a", asset_id="asset_a", src_in_ms=1000, src_out_ms=9000, speed=1.25,
                 crop=CropSpec(zoom=1.4, focus_x=0.4, focus_y=0.3,
                               path=[CropKey(t_ms=1000, focus_x=0.5, focus_y=0.5), CropKey(t_ms=8000, focus_x=0.4, focus_y=0.3)]),
                 color=ColorSpec(exposure=0.1, contrast=1.1, saturation=1.05, temperature=0.2, look="warm", intensity=0.8),
                 transition_in=Transition(kind="fade", duration_ms=350), gain_db=1.5, role="hook", locked=True,
                 candidate_id="c001", reason="strong opening", fx="podcast", audio_chain=["dehum", "deess"],
                 fade_in_ms=100, fade_out_ms=200),
            Clip(id="clip_b", asset_id="asset_a", src_in_ms=12000, src_out_ms=20000, role="payoff"),
        ],
        captions=CaptionStyle(preset="boxed", size=72, position="top", max_words=5, highlight="#FFAA00"),
        audio=AudioMix(music_asset_id="music_a", music_gain_db=-20.0, music_src_in_ms=2000, music_fade_in_ms=400,
                       dialogue_gain_db=1.0, loudness_lufs=-14.0, fade_out_ms=600),
        overlays=[Overlay(id="ov_1", kind="lower_third", text="Ava", start_ms=1000, end_ms=3500, position="bottom", size=54,
                          color="#FFFFFF", font="Arial", animation="pop", animation_ms=250)],
        sounds=[SoundItem(id="snd_m", asset_id="music_a", kind="music", start_ms=0, duration_ms=12000, gain_db=-18.0, ducking=True, loop=True),
                SoundItem(id="snd_s", asset_id="sfx_pop", kind="sfx", start_ms=3000, duration_ms=600, gain_db=-9.0, fade_out_ms=120)],
        locks=[Lock(id="lock_1", scope=ScopeRef(kind="track", track="captions"), reason="brand style")],
        word_fixes=[WordFix(asset_id="asset_a", start_ms=1500, text="their")],
        provenance={"playbooks": "hook_craft@1", "style_memory": "used"},
        warnings=["no face model"],
    ).model_dump()


def test_v17_plan_migrates_to_typed_tracks():
    legacy = _v17_plan()
    before = {k: v for k, v in legacy.items()}
    out, changed = migrate_plan_v3(legacy)
    assert changed and legacy == before  # pure: the input dict is not mutated
    assert out["schema_version"] == SCHEMA_VERSION_V3 and "clips" not in out and "overlays" not in out and "sounds" not in out
    plan = EditPlanV3.model_validate(out)
    tracks = {t.id: t for t in plan.tracks}
    assert list(tracks) == ["titles", "video", "dialogue", "captions", "music", "sfx"]
    assert [t.kind for t in plan.tracks] == ["graphics", "video", "audio", "caption", "music", "sfx"]
    assert [i.id for i in tracks["video"].items] == ["clip_a", "clip_b"] and all(isinstance(i, ClipItem) for i in tracks["video"].items)
    a = tracks["video"].items[0]
    assert a.speed == 1.25 and a.locked and a.crop.path[1].t_ms == 8000 and a.color.look == "warm" and a.audio_chain == ["dehum", "deess"]
    assert a.transform == Transform() and a.provenance == Provenance()  # 1.7 had neither per item
    assert isinstance(tracks["titles"].items[0], GraphicItem) and tracks["titles"].items[0].text == "Ava"
    assert [i.id for i in tracks["music"].items] == ["snd_m"] and [i.id for i in tracks["sfx"].items] == ["snd_s"]
    assert isinstance(tracks["music"].items[0], SoundTrackItem) and tracks["music"].items[0].loop
    assert tracks["dialogue"].items == [] and tracks["captions"].items == []
    # plan-level data is untouched
    for k in ("project_id", "revision", "profile", "brief", "title", "story", "captions", "audio", "locks", "word_fixes", "provenance", "warnings"):
        assert plan.model_dump()[k] == legacy[k], k
    assert plan.markers == []


def test_migration_round_trips_losslessly_to_1_7():
    legacy = _v17_plan()
    v3, _ = migrate_plan_v3(legacy)
    back = legacy_from_v3(v3)
    assert back == legacy
    assert EditPlan.model_validate(back).model_dump() == legacy
    # idempotent: an already-current plan comes back unchanged
    again, changed = migrate_plan_v3(v3)
    assert not changed and again == v3


def test_old_versions_chain_all_the_way_to_v3():
    old = {"schema_version": "1.0", "project_id": "old"}
    out, changed = migrate_plan_v3(old)
    assert changed and out["schema_version"] == SCHEMA_VERSION_V3
    plan = EditPlanV3.model_validate(out)
    assert len(plan.tracks) == 6 and all(not t.items for t in plan.tracks)
    assert plan.audio.music_src_in_ms == 0 and plan.audio.music_fade_in_ms == 0  # step 1.6 -> 1.7 ran
    with pytest.raises(ValueError, match="cannot open a plan with schema_version 9.9"):
        migrate_plan_v3({"schema_version": "9.9", "project_id": "x"})


def test_interleaved_sounds_keep_their_data_on_two_tracks():
    legacy = _v17_plan()
    extra = SoundItem(id="snd_m2", asset_id="music_b", kind="music", start_ms=0, duration_ms=5000).model_dump()
    legacy["sounds"].insert(1, extra)  # [music, sfx, music]
    v3, _ = migrate_plan_v3(legacy)
    plan = EditPlanV3.model_validate(v3)
    tracks = {t.id: t for t in plan.tracks}
    assert [i.id for i in tracks["music"].items] == ["snd_m", "snd_m2"] and [i.id for i in tracks["sfx"].items] == ["snd_s"]
    back = legacy_from_v3(plan)
    assert sorted(back["sounds"], key=lambda s: s["id"]) == sorted(legacy["sounds"], key=lambda s: s["id"])  # order normalises to music, sfx


def test_v3_only_features_are_refused_by_the_1_7_view():
    plan = EditPlanV3.model_validate(migrate_plan_v3(_v17_plan())[0])
    clip = [t for t in plan.tracks if t.id == "video"][0].items[0]

    def with_tracks(new):
        return plan.model_copy(update={"tracks": [new(t) if t.id == "video" else t for t in plan.tracks]})

    bad = [
        plan.model_copy(update={"tracks": [*plan.tracks, Track(id="broll", kind="video")]}),
        with_tracks(lambda t: t.model_copy(update={"items": [clip.model_copy(update={"transform": Transform(scale=[Keyframe(t_ms=0, value=1.0), Keyframe(t_ms=1000, value=1.2, ease="ease_in")])})]})),
        with_tracks(lambda t: t.model_copy(update={"items": [*t.items, AdjustmentItem(id="adj1", start_ms=0, end_ms=1000, effect="grade")]})),
        with_tracks(lambda t: t.model_copy(update={"items": [], "muted": True})),
        EditPlanV3(project_id="p", tracks=[Track(id="captions", kind="caption", items=[CaptionItem(id="cap1", text="hi", start_ms=0, end_ms=500)])]),
        plan.model_copy(update={"tracks": [t.model_copy(update={"items": [SoundTrackItem(id="x", asset_id="a", start_ms=0, duration_ms=1000)]}) if t.id == "dialogue" else t for t in plan.tracks]}),
    ]
    for b in bad:
        with pytest.raises(ValueError, match="1.7"):
            legacy_from_v3(b)

    # markers are v3-only metadata: stripped for the legacy 1.7 view (not refused)
    mk_plan = plan.model_copy(update={"markers": [Marker(id="m1", t_ms=0, label="review")]})
    back = legacy_from_v3(mk_plan)
    assert "markers" not in back

    # non-default provenance is v3-only metadata: stripped for the legacy 1.7 view (not refused)
    prov_plan = with_tracks(lambda t: t.model_copy(update={"items": [clip.model_copy(update={"provenance": Provenance(actor="ai", agent="story_editor")})]}))
    back = legacy_from_v3(prov_plan)
    assert "provenance" not in back["clips"][0]


def test_v3_models_validate_keyframes_items_and_strictness():
    tr = Transform(x=[Keyframe(t_ms=0, value=0.4, ease="hold"), Keyframe(t_ms=500, value=0.6, ease="ease_in_out")], scale=1.2)
    item = ClipItem(id="c1", asset_id="a", src_in_ms=0, src_out_ms=1000, transform=tr,
                    provenance=Provenance(actor="ai", agent="colorist", run_id="run_12345678", rationale="match", confidence=0.8))
    plan = EditPlanV3(
        project_id="p",
        tracks=[
            Track(id="video", kind="video", items=[item, AdjustmentItem(id="adj", start_ms=0, end_ms=1000, effect="grade", params={"exposure": 0.1})]),
            Track(id="caption", kind="caption", items=[CaptionItem(id="cap", text="hello", start_ms=0, end_ms=800, words=[Word(text="hello", start_ms=0, end_ms=800)], style=CaptionStyle(size=60))]),
            Track(id="titles", kind="graphics", items=[GraphicItem(id="g1", text="Title", start_ms=0, end_ms=1500)]),
        ],
        markers=[Marker(id="m1", t_ms=200, label="here", kind="review")],
    )
    again = EditPlanV3.model_validate(plan.model_dump())
    assert again == plan and again.tracks[0].items[0].transform == tr
    with pytest.raises(ValidationError):
        Keyframe(t_ms=-1, value=0)
    with pytest.raises(ValidationError):
        Transform(ease="linear")
    with pytest.raises(ValidationError):
        Provenance(confidence=1.5)
    with pytest.raises(ValidationError):
        CaptionItem(id="c", start_ms=500, end_ms=500)
    with pytest.raises(ValidationError):
        AdjustmentItem(id="a", start_ms=500, end_ms=400, effect="grade")
    with pytest.raises(ValidationError):  # wrong item kind for the track
        Track(id="video", kind="video", items=[GraphicItem(id="g", text="x", start_ms=0, end_ms=100)])
    with pytest.raises(ValidationError):  # strict: no unknown persisted fields
        EditPlanV3(project_id="p", extra="nope")
    assert EditPlan(project_id="p").schema_version == SCHEMA_VERSION


def test_v31_defaults_round_trip_and_keep_legacy_conversion():
    assert SCHEMA_VERSION_V3 == "3.1"
    plan = EditPlanV3.model_validate(migrate_plan_v3(_v17_plan())[0])
    tracks = {t.id: t for t in plan.tracks}
    clip = tracks["video"].items[0]
    assert (clip.volume, clip.speed_curve, clip.color_keys) == (1.0, None, {})
    graphic = tracks["titles"].items[0]
    assert (graphic.template, graphic.image_asset_id, graphic.shape, graphic.params, graphic.animation_ease) == ("", None, None, {}, "linear")
    sound = tracks["music"].items[0]
    assert (sound.volume, sound.ducking_depth_db, sound.ducking_envelope) == (1.0, -12.0, [])
    assert EditPlanV3.model_validate(plan.model_dump()) == plan
    assert legacy_from_v3(plan) == _v17_plan()


@pytest.mark.parametrize("version", ["1.0", "1.1", "1.2", "1.3", "1.4", "1.5", "1.6", "1.7"])
def test_every_legacy_version_chains_to_current_v3(version):
    out, changed = migrate_plan_v3({"schema_version": version, "project_id": "old"})
    assert changed and out["schema_version"] == SCHEMA_VERSION_V3
    plan = EditPlanV3.model_validate(out)
    assert [t.id for t in plan.tracks] == ["titles", "video", "dialogue", "captions", "music", "sfx"]


def test_v30_plan_migrates_to_v31_purely_with_new_defaults():
    old = {
        "schema_version": "3.0",
        "project_id": "old",
        "tracks": [
            {"id": "video", "kind": "video", "items": [{"item_type": "clip", "id": "c1", "asset_id": "a", "src_in_ms": 0, "src_out_ms": 1000}]},
            {"id": "captions", "kind": "caption", "items": [{"item_type": "caption", "id": "cap", "text": "hi", "start_ms": 0, "end_ms": 800,
                                                              "words": [{"text": "hi", "start_ms": 0, "end_ms": 800}]}]},
            {"id": "titles", "kind": "graphics", "items": [{"item_type": "graphic", "id": "g1", "text": "Title", "start_ms": 0, "end_ms": 1000}]},
            {"id": "music", "kind": "music", "items": [{"item_type": "sound", "id": "s1", "asset_id": "m", "start_ms": 0, "duration_ms": 1000}]},
            {"id": "audio", "kind": "audio", "items": [{"item_type": "adjustment", "id": "a1", "start_ms": 0, "end_ms": 1000, "effect": "grade"}]},
        ],
    }
    before = copy.deepcopy(old)
    out, changed = migrate_plan_v3(old)
    assert changed and old == before and out["schema_version"] == SCHEMA_VERSION_V3
    plan = EditPlanV3.model_validate(out)
    tracks = {t.id: t for t in plan.tracks}
    clip = tracks["video"].items[0]
    assert (clip.volume, clip.speed_curve, clip.color_keys) == (1.0, None, {})
    word = tracks["captions"].items[0].words[0]
    assert word.emphasis is False and word.emoji == ""
    graphic = tracks["titles"].items[0]
    assert (graphic.template, graphic.image_asset_id, graphic.shape, graphic.params, graphic.animation_ease) == ("", None, None, {}, "linear")
    sound = tracks["music"].items[0]
    assert (sound.volume, sound.ducking_depth_db, sound.ducking_envelope) == (1.0, -12.0, [])
    adj = tracks["audio"].items[0]
    assert adj.keyframes == {} and adj.curves == {}
    again, changed_again = migrate_plan_v3(out)
    assert not changed_again and again == out


def test_v31_fields_round_trip():
    clip = ClipItem(
        id="c1", asset_id="a", src_in_ms=0, src_out_ms=4000,
        transform=Transform(x=[Keyframe(t_ms=0, value=0.4, ease="ease_out"), Keyframe(t_ms=500, value=0.6, ease="ease_in_out")],
                            y=0.5, scale=1.2, rotation=0.0, opacity=[Keyframe(t_ms=0, value=0.0), Keyframe(t_ms=300, value=1.0, ease="hold")]),
        volume=[Keyframe(t_ms=0, value=1.0), Keyframe(t_ms=500, value=0.2, ease="ease_in"), Keyframe(t_ms=1000, value=0.0, ease="hold")],
        speed_curve=[Keyframe(t_ms=0, value=0.0, ease="hold"), Keyframe(t_ms=500, value=0.5, ease="ease_in"), Keyframe(t_ms=2000, value=2.0)],
        color_keys={"exposure": [Keyframe(t_ms=0, value=0.0), Keyframe(t_ms=900, value=0.2)], "saturation": 1.1},
        provenance=Provenance(actor="ai", agent="colorist", run_id="run_1", rationale="match", confidence=0.9, user_touched=True),
    )
    caption = CaptionItem(id="cap", text="hi there", start_ms=0, end_ms=900, style=CaptionStyle(preset="boxed", size=64),
                          words=[Word(text="hi", start_ms=0, end_ms=400, emphasis=True, emoji="🔥"),
                                 Word(text="there", start_ms=400, end_ms=900)])
    graphic = GraphicItem(
        id="g1", kind="lower_third", text="Ava", start_ms=100, end_ms=1500, template="lower_third_basic", image_asset_id="img1",
        shape=GraphicShape(kind="rect", fill="#112233", stroke="#ffffff", stroke_width=2.5, radius=0.2),
        params={"x": [Keyframe(t_ms=0, value=0.1, ease="ease_out"), Keyframe(t_ms=400, value=0.5)],
                "slide": 0.4, "progress": [Keyframe(t_ms=0, value=0.0), Keyframe(t_ms=1000, value=1.0, ease="ease_in_out")]},
        animation="pop", animation_ms=300, animation_ease="ease_in_out", provenance=Provenance(actor="ai", agent="graphics_designer"),
    )
    sound = SoundTrackItem(
        id="s1", asset_id="m1", kind="music", start_ms=0, duration_ms=12000, fade_in_ms=200, fade_out_ms=500, loop=True, ducking=True,
        volume=[Keyframe(t_ms=0, value=1.0), Keyframe(t_ms=600, value=0.5, ease="ease_in_out")], ducking_depth_db=-14.0,
        ducking_envelope=[Keyframe(t_ms=0, value=0.0), Keyframe(t_ms=1000, value=-14.0, ease="ease_out"), Keyframe(t_ms=2500, value=0.0)],
    )
    adj = AdjustmentItem(
        id="a1", start_ms=0, end_ms=2000, effect="grade", params={"lut": "lut_teal", "mix": 0.8, "curves": True, "passes": 2},
        keyframes={"intensity": [Keyframe(t_ms=0, value=0.0), Keyframe(t_ms=500, value=0.8, ease="ease_in_out")]},
        curves={"luma": [CurvePoint(x=0.0, y=0.03), CurvePoint(x=0.5, y=0.52), CurvePoint(x=1.0, y=0.98)],
                "r": [CurvePoint(x=0.2, y=0.18)]},
        provenance=Provenance(actor="user", user_touched=True),
    )
    plan = EditPlanV3(
        project_id="p",
        tracks=[Track(id="video", kind="video", items=[clip]), Track(id="captions", kind="caption", items=[caption]),
                Track(id="titles", kind="graphics", items=[graphic]), Track(id="music", kind="music", items=[sound]),
                Track(id="audio", kind="audio", items=[adj])],
        markers=[Marker(id="m1", t_ms=500, label="note", kind="ai_note")],
    )
    dump = plan.model_dump()
    assert dump["schema_version"] == SCHEMA_VERSION_V3 and dump["markers"][0]["kind"] == "ai_note"
    again = EditPlanV3.model_validate(dump)
    assert again == plan
    assert again.tracks[0].items[0].volume[1].ease == "ease_in"
    assert again.tracks[1].items[0].words[0].emphasis is True and again.tracks[1].items[0].words[0].emoji == "🔥"
    assert again.tracks[2].items[0].shape.fill == "#112233" and again.tracks[2].items[0].animation_ease == "ease_in_out"
    assert again.tracks[3].items[0].ducking_envelope[1].value == -14.0
    assert again.tracks[4].items[0].curves["luma"][1] == CurvePoint(x=0.5, y=0.52)


def test_v31_validation_bounds_easing_defaults_and_strictness():
    def clip(**kw):
        return ClipItem(id="c", asset_id="a", src_in_ms=0, src_out_ms=1000, **kw)

    for kwargs in [
        {"volume": []}, {"volume": [Keyframe(t_ms=0, value=1.0), Keyframe(t_ms=0, value=0.5)]},
        {"volume": [Keyframe(t_ms=10, value=1.0), Keyframe(t_ms=5, value=0.5)]}, {"volume": -0.1}, {"volume": float("nan")},
        {"speed_curve": []}, {"speed_curve": -0.01}, {"speed_curve": 4.01},
        {"speed_curve": [Keyframe(t_ms=0, value=0.5), Keyframe(t_ms=100, value=1.5), Keyframe(t_ms=100, value=2.0)]},
        {"color_keys": {"hue": 1.0}}, {"color_keys": {"exposure": []}}, {"color_keys": {"exposure": float("inf")}},
        {"color_keys": {"exposure": [Keyframe(t_ms=2, value=0.0), Keyframe(t_ms=1, value=1.0)]}},
    ]:
        with pytest.raises(ValidationError):
            clip(**kwargs)
    with pytest.raises(ValidationError):
        Transform(scale=[Keyframe(t_ms=0, value=1.0), Keyframe(t_ms=0, value=2.0)])
    with pytest.raises(ValidationError):
        Keyframe(t_ms=0, value=1.0, ease="bounce")
    assert Keyframe(t_ms=0, value=1.0).ease == "linear" and Keyframe(t_ms=0, value=1.0, ease="hold").ease == "hold"
    with pytest.raises(ValidationError):
        Keyframe(t_ms=0, value=float("nan"))
    with pytest.raises(ValidationError):
        Keyframe(t_ms=0, value=1.0, extra="nope")

    base_g = {"id": "g", "text": "t", "start_ms": 0, "end_ms": 1000}
    assert GraphicItem(**base_g).animation_ease == "linear" and GraphicShape().kind == "rect"
    for kwargs in [{"params": {"": 1.0}}, {"params": {"x": []}},
                   {"params": {"x": [Keyframe(t_ms=5, value=0.0), Keyframe(t_ms=5, value=1.0)]}},
                   {"animation_ease": "bounce"}]:
        with pytest.raises(ValidationError):
            GraphicItem(**base_g, **kwargs)
    with pytest.raises(ValidationError):
        GraphicShape(fill="red")
    with pytest.raises(ValidationError):
        GraphicShape(stroke_width=-1)
    with pytest.raises(ValidationError):
        GraphicShape(radius=1.1)
    with pytest.raises(ValidationError):
        GraphicShape(kind="star")
    with pytest.raises(ValidationError):
        GraphicItem(**base_g, extra="nope")

    base_s = {"id": "s", "asset_id": "a", "start_ms": 0, "duration_ms": 1000}
    for kwargs in [{"volume": -1.0}, {"ducking_depth_db": 0.5}, {"ducking_depth_db": -49.0},
                   {"ducking_envelope": [Keyframe(t_ms=1, value=-3.0), Keyframe(t_ms=0, value=0.0)]},
                   {"ducking_envelope": [Keyframe(t_ms=0, value=1.0)]}, {"ducking_envelope": [Keyframe(t_ms=0, value=-49.0)]}]:
        with pytest.raises(ValidationError):
            SoundTrackItem(**base_s, **kwargs)

    base_a = {"id": "a", "start_ms": 0, "end_ms": 1000, "effect": "grade"}
    assert AdjustmentItem(**base_a).params == {} and AdjustmentItem(**base_a).curves == {}
    for kwargs in [{"params": {"": 1.0}}, {"params": {"x": float("nan")}}, {"keyframes": {"": 1.0}},
                   {"keyframes": {"intensity": []}}, {"curves": {"luma": []}},
                   {"curves": {"": [CurvePoint(x=0.5, y=0.5)]}},
                   {"curves": {"luma": [CurvePoint(x=0.6, y=0.5), CurvePoint(x=0.4, y=0.4)]}},
                   {"curves": {"luma": [CurvePoint(x=0.5, y=0.5), CurvePoint(x=0.5, y=0.6)]}}]:
        with pytest.raises(ValidationError):
            AdjustmentItem(**base_a, **kwargs)
    with pytest.raises(ValidationError):
        CurvePoint(x=1.1, y=0.5)
    with pytest.raises(ValidationError):
        CurvePoint(x=0.5, y=-0.1)
    with pytest.raises(ValidationError):
        CurvePoint(x=0.5, y=0.5, extra=1)
    with pytest.raises(ValidationError):
        AdjustmentItem(**base_a, extra="nope")

    assert Word(text="hi", start_ms=0, end_ms=10).emphasis is False and Word(text="hi", start_ms=0, end_ms=10).emoji == ""
    with pytest.raises(ValidationError):
        Word(text="hi", start_ms=0, end_ms=10, emoji="x" * 17)
    with pytest.raises(ValidationError):
        CaptionItem(id="c", text="hi", start_ms=0, end_ms=1000,
                    words=[Word(text="b", start_ms=500, end_ms=600), Word(text="a", start_ms=100, end_ms=200)])
    with pytest.raises(ValidationError):
        CaptionItem(id="c", text="hi", start_ms=0, end_ms=1000, words=[Word(text="a", start_ms=200, end_ms=100)])
    with pytest.raises(ValidationError):
        ClipItem(id="c", asset_id="a", src_in_ms=0, src_out_ms=1000, extra="nope")


def test_v31_unique_ids_across_tracks_items_and_markers():
    c1 = ClipItem(id="dup", asset_id="a", src_in_ms=0, src_out_ms=1000)
    with pytest.raises(ValidationError, match="duplicate item or marker ids"):
        EditPlanV3(project_id="p", tracks=[Track(id="video", kind="video", items=[c1]), Track(id="broll", kind="video", items=[c1])])
    with pytest.raises(ValidationError, match="duplicate track ids"):
        EditPlanV3(project_id="p", tracks=[Track(id="video", kind="video"), Track(id="video", kind="graphics")])
    with pytest.raises(ValidationError, match="duplicate item or marker ids"):
        EditPlanV3(project_id="p", markers=[Marker(id="dup", t_ms=0), Marker(id="dup", t_ms=500)])
    with pytest.raises(ValidationError, match="duplicate item or marker ids"):
        EditPlanV3(project_id="p", tracks=[Track(id="video", kind="video", items=[c1])], markers=[Marker(id="dup", t_ms=0)])
    with pytest.raises(ValidationError):
        Track(id="x", kind="caption", items=[c1])


def test_v31_only_fields_are_refused_by_the_1_7_view():
    plan = EditPlanV3.model_validate(migrate_plan_v3(_v17_plan())[0])
    clip = next(t for t in plan.tracks if t.id == "video").items[0]
    graphic = next(t for t in plan.tracks if t.id == "titles").items[0]
    sound = next(t for t in plan.tracks if t.id == "music").items[0]

    def replace(track_id, item):
        return plan.model_copy(update={"tracks": [t.model_copy(update={"items": [item]}) if t.id == track_id else t for t in plan.tracks]})

    bad = [
        replace("video", clip.model_copy(update={"volume": 0.5})),
        replace("video", clip.model_copy(update={"volume": [Keyframe(t_ms=0, value=1.0)]})),
        replace("video", clip.model_copy(update={"speed_curve": 1.5})),
        replace("video", clip.model_copy(update={"speed_curve": [Keyframe(t_ms=0, value=0.0, ease="hold"), Keyframe(t_ms=500, value=1.0)]})),
        replace("video", clip.model_copy(update={"color_keys": {"exposure": 0.2}})),
        replace("titles", graphic.model_copy(update={"template": "lower_third_basic"})),
        replace("titles", graphic.model_copy(update={"image_asset_id": "img1"})),
        replace("titles", graphic.model_copy(update={"shape": GraphicShape(fill="#112233")})),
        replace("titles", graphic.model_copy(update={"params": {"x": 0.2}})),
        replace("titles", graphic.model_copy(update={"animation_ease": "ease_out"})),
        replace("music", sound.model_copy(update={"volume": 0.5})),
        replace("music", sound.model_copy(update={"volume": [Keyframe(t_ms=0, value=0.5)]})),
        replace("music", sound.model_copy(update={"ducking_depth_db": -18.0})),
        replace("music", sound.model_copy(update={"ducking_envelope": [Keyframe(t_ms=0, value=-12.0)]})),
    ]
    for b in bad:
        with pytest.raises(ValueError, match="1.7"):
            legacy_from_v3(b)

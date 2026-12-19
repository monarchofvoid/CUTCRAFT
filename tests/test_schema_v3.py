"""Draft data model v3 (plan section 5): models, lossless 1.7 migration, round-trip and compat guards."""
import pytest
from pydantic import ValidationError

from cutcraft.core.migrations import legacy_from_v3, migrate_plan_v3
from cutcraft.core.schemas import (
    SCHEMA_VERSION, SCHEMA_VERSION_V3, AdjustmentItem, AudioMix, Brief, CaptionItem, CaptionStyle, Clip, ClipItem, ColorSpec,
    CropKey, CropSpec, EditPlan, EditPlanV3, GraphicItem, Keyframe, Lock, Marker, OutputProfile, Overlay, Provenance, ScopeRef,
    SoundItem, SoundTrackItem, Track, Transform, Transition, Word, WordFix,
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
    # idempotent: an already-3.0 plan comes back unchanged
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
        plan.model_copy(update={"markers": [Marker(id="m1", t_ms=0, label="review")]}),
        plan.model_copy(update={"tracks": [*plan.tracks, Track(id="broll", kind="video")]}),
        with_tracks(lambda t: t.model_copy(update={"items": [clip.model_copy(update={"provenance": Provenance(actor="ai", agent="story_editor")})]})),
        with_tracks(lambda t: t.model_copy(update={"items": [clip.model_copy(update={"transform": Transform(scale=[Keyframe(t_ms=0, value=1.0), Keyframe(t_ms=1000, value=1.2, ease="ease_in")])})]})),
        with_tracks(lambda t: t.model_copy(update={"items": [*t.items, AdjustmentItem(id="adj1", start_ms=0, end_ms=1000, effect="grade")]})),
        with_tracks(lambda t: t.model_copy(update={"items": [], "muted": True})),
        EditPlanV3(project_id="p", tracks=[Track(id="captions", kind="caption", items=[CaptionItem(id="cap1", text="hi", start_ms=0, end_ms=500)])]),
        plan.model_copy(update={"tracks": [t.model_copy(update={"items": [SoundTrackItem(id="x", asset_id="a", start_ms=0, duration_ms=1000)]}) if t.id == "dialogue" else t for t in plan.tracks]}),
    ]
    for b in bad:
        with pytest.raises(ValueError, match="1.7"):
            legacy_from_v3(b)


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

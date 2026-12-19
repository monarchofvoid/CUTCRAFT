"""Data model v3 placement + keyframe evaluation (plan section 5.2 'Time' / 'Keyframes')."""
import pytest
from pydantic import ValidationError

from cutcraft.core.migrations import migrate_plan_v3
from cutcraft.core.schemas import (
    AdjustmentItem, CaptionItem, Clip, ClipItem, CropKey, CropSpec, EditPlan, EditPlanV3, GraphicItem, Keyframe, Marker,
    Overlay, SoundItem, SoundTrackItem, Track, Transform, Transition,
)
from cutcraft.core.timebase import layout, layout_v3, plan_duration_ms, prop_value


def _legacy() -> EditPlan:
    return EditPlan(
        project_id="p",
        clips=[
            Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=10000, speed=2.0,
                 crop=CropSpec(path=[CropKey(t_ms=0, focus_x=0.4, focus_y=0.4), CropKey(t_ms=9000, focus_x=0.6, focus_y=0.6)])),
            Clip(id="c2", asset_id="a", src_in_ms=12000, src_out_ms=26000, transition_in=Transition(kind="fade", duration_ms=600)),
            Clip(id="c3", asset_id="a", src_in_ms=30000, src_out_ms=31000, transition_in=Transition(kind="wipeleft", duration_ms=1500)),
        ],
        overlays=[Overlay(id="ov1", text="Title", start_ms=1000, end_ms=3000)],
        sounds=[
            SoundItem(id="mu1", asset_id="m", kind="music", start_ms=500, duration_ms=4000, loop=True),
            SoundItem(id="sf1", asset_id="s", kind="sfx", start_ms=2500, duration_ms=600),
        ],
    )


def _v3() -> EditPlanV3:
    return EditPlanV3.model_validate(migrate_plan_v3(_legacy().model_dump())[0])


def test_migrated_layout_matches_legacy_on_the_video_track():
    legacy, v3 = _legacy(), _v3()
    old = layout(legacy)
    new = [p for p in layout_v3(v3) if p.track_id == "video"]
    assert [(p.item.id, p.tl_start_ms, p.tl_end_ms, p.overlap_ms) for p in new] == [
        (p.clip.id, p.tl_start_ms, p.tl_end_ms, p.overlap_ms) for p in old
    ]
    assert [(p.track_id, p.index) for p in layout_v3(v3)] == [
        ("titles", 0), ("video", 0), ("video", 1), ("video", 2), ("music", 0), ("sfx", 0)
    ]
    assert plan_duration_ms(v3) == plan_duration_ms(legacy) == old[-1].tl_end_ms
    for p in new:
        assert isinstance(p.item, ClipItem) and p.length_ms == p.tl_end_ms - p.tl_start_ms
        assert p.track_kind == "video"


def test_explicit_items_keep_their_timeline_times_and_drive_timeline_length():
    plan = EditPlanV3(
        project_id="p",
        tracks=[
            Track(id="video", kind="video", items=[
                ClipItem(id="c1", asset_id="a", src_in_ms=0, src_out_ms=4000),
                AdjustmentItem(id="adj", start_ms=1000, end_ms=3000, effect="grade"),
                ClipItem(id="c2", asset_id="a", src_in_ms=5000, src_out_ms=9000, transition_in=Transition(kind="fade", duration_ms=400)),
            ]),
            Track(id="captions", kind="caption", items=[CaptionItem(id="cap", text="hi", start_ms=0, end_ms=900)]),
            Track(id="dialogue", kind="audio", items=[AdjustmentItem(id="dadj", start_ms=0, end_ms=7000, effect="gate")]),
            Track(id="music", kind="music", items=[SoundTrackItem(id="m1", asset_id="m", start_ms=500, duration_ms=9000)]),
            Track(id="sfx", kind="sfx", items=[]),
            Track(id="titles", kind="graphics", items=[GraphicItem(id="g1", text="Title", start_ms=100, end_ms=1200)]),
        ],
        markers=[Marker(id="mk", t_ms=5000, label="review")],
    )
    by_id = {p.item.id: p for p in layout_v3(plan)}
    # adjustment on the video track does not move the ripple cursor
    assert (by_id["c1"].tl_start_ms, by_id["c1"].tl_end_ms) == (0, 4000)
    assert (by_id["c2"].tl_start_ms, by_id["c2"].tl_end_ms, by_id["c2"].overlap_ms) == (3600, 7600, 400)
    assert (by_id["adj"].tl_start_ms, by_id["adj"].tl_end_ms) == (1000, 3000)
    assert (by_id["cap"].tl_start_ms, by_id["cap"].tl_end_ms, by_id["cap"].track_kind) == (0, 900, "caption")
    assert (by_id["g1"].tl_start_ms, by_id["g1"].tl_end_ms, by_id["g1"].track_kind) == (100, 1200, "graphics")
    assert (by_id["dadj"].tl_start_ms, by_id["dadj"].tl_end_ms) == (0, 7000)
    # the sound overhangs the video track, so it defines the v3 timeline length
    assert (by_id["m1"].tl_start_ms, by_id["m1"].tl_end_ms) == (500, 9500)
    assert plan_duration_ms(plan) == 9500 and plan_duration_ms(EditPlan(project_id="empty")) == 0
    assert plan_duration_ms(EditPlanV3(project_id="empty")) == 0


def test_prop_value_constants_and_eased_keyframes():
    keys = [
        Keyframe(t_ms=0, value=0.0, ease="linear"),
        Keyframe(t_ms=1000, value=10.0, ease="ease_in"),
        Keyframe(t_ms=2000, value=20.0, ease="ease_out"),
        Keyframe(t_ms=3000, value=30.0, ease="ease_in_out"),
        Keyframe(t_ms=4000, value=40.0, ease="hold"),
        Keyframe(t_ms=5000, value=50.0),
    ]
    assert prop_value(1.25, 9999) == 1.25
    assert prop_value(keys, -10) == 0.0 and prop_value(keys, 10000) == 50.0
    assert prop_value(keys, 0) == 0.0 and prop_value(keys, 5000) == 50.0
    assert prop_value(keys, 500) == pytest.approx(5.0)  # linear
    assert prop_value(keys, 1500) == pytest.approx(10.0 + 10.0 * 0.25)  # ease_in r^2
    assert prop_value(keys, 2500) == pytest.approx(20.0 + 10.0 * 0.75)  # ease_out 1-(1-r)^2 at r=0.5
    assert prop_value(keys, 3500) == pytest.approx(30.0 + 10.0 * 0.5)  # ease_in_out smoothstep at r=0.5
    assert prop_value(keys, 4500) == 40.0  # hold
    assert prop_value([Keyframe(t_ms=200, value=7.0)], 0) == 7.0 and prop_value([Keyframe(t_ms=200, value=7.0)], 500) == 7.0


def test_transform_rejects_empty_or_unsorted_keyframes():
    Transform_opacity = Transform(opacity=[Keyframe(t_ms=0, value=0.0), Keyframe(t_ms=500, value=1.0)])
    assert Transform_opacity.opacity[1].value == 1.0
    for bad in ([], [Keyframe(t_ms=500, value=0.0), Keyframe(t_ms=0, value=1.0)], [Keyframe(t_ms=100, value=0.0), Keyframe(t_ms=100, value=1.0)]):
        with pytest.raises(ValidationError):
            Transform(scale=bad)

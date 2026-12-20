"""Track-aware v3 ops and locks (plan section 5.2 'Ops' / 'Locks')."""
import pydantic
import pytest

from cutcraft.core.ops import OpContext, OpError
from cutcraft.core.ops_v3 import V3_REGISTRY, catalog_v3, execute_v3
from cutcraft.core.schemas import ClipItem, EditPlanV3, Keyframe, Lock, MediaAsset, ScopeRef
from cutcraft.core.timebase import layout_v3, plan_duration_ms, prop_value


def _asset(aid, dur, role="footage"):
    return MediaAsset(asset_id=aid, original_filename=aid, relative_path=aid, sha256="0", role=role, duration_ms=dur, width=1280, height=720, has_audio=True)


def _ctx(actor="user"):
    return OpContext(assets={"a": _asset("a", 60_000), "m": _asset("m", 30_000, "music"), "s": _asset("s", 5_000, "sfx")}, actor=actor)


def _plan():
    return EditPlanV3.model_validate({
        "project_id": "p",
        "brief": {"text": "short", "target_duration_s": 9},
        "tracks": [
            {"id": "video", "kind": "video", "items": [
                {"item_type": "clip", "id": "c1", "asset_id": "a", "src_in_ms": 0, "src_out_ms": 5000},
                {"item_type": "clip", "id": "c2", "asset_id": "a", "src_in_ms": 8000, "src_out_ms": 12000},
            ]},
            {"id": "titles", "kind": "graphics", "items": []},
            {"id": "captions", "kind": "caption", "items": []},
            {"id": "music", "kind": "music", "items": []},
            {"id": "sfx", "kind": "sfx", "items": []},
            {"id": "dialogue", "kind": "audio", "items": []},
        ],
    })


def _clip(plan, cid):
    return next(it for t in plan.tracks for it in t.items if it.id == cid)


def _apply(plan, name, params, actor="user"):
    return execute_v3(plan, name, params, _ctx(actor))[0]


def test_registry_exposes_the_planned_track_ops():
    names = {t["tool"] for t in catalog_v3()}
    assert names == {
        "add_track", "move_item", "ripple_delete", "roll_edit", "slip_clip", "slide_clip", "set_keyframe",
        "set_transform", "add_graphic", "add_caption_item", "add_marker", "remove_marker", "add_lock", "remove_lock",
    }
    assert set(V3_REGISTRY) == names
    with pytest.raises(OpError, match="unknown tool"):
        execute_v3(_plan(), "nope", {}, _ctx())
    with pytest.raises(OpError, match="bad parameters"):
        execute_v3(_plan(), "add_track", {"id": "x"}, _ctx())


def test_add_track_and_move_item_across_and_within_tracks():
    p = _apply(_plan(), "add_track", {"id": "broll", "kind": "video", "at": 1})
    assert [t.id for t in p.tracks][1] == "broll"
    p = _apply(p, "add_track", {"id": "titles2", "kind": "graphics"})
    with pytest.raises(OpError, match="already exists"):
        _apply(p, "add_track", {"id": "video", "kind": "video"})
    with pytest.raises(OpError, match="must start"):
        _apply(p, "add_track", {"id": "9 bad", "kind": "sfx"})
    p = _apply(p, "move_item", {"item_id": "c2", "to_track": "broll"})
    assert [i.id for i in next(t for t in p.tracks if t.id == "video").items] == ["c1"]
    assert [i.id for i in next(t for t in p.tracks if t.id == "broll").items] == ["c2"]
    with pytest.raises(OpError, match="cannot go on"):
        _apply(p, "move_item", {"item_id": "c1", "to_track": "sfx"})
    p = _apply(p, "move_item", {"item_id": "c1", "to_track": "broll", "to_index": 0})
    assert [i.id for i in next(t for t in p.tracks if t.id == "broll").items] == ["c1", "c2"]


def test_ripple_delete_closes_the_gap_on_clips_and_explicit_tracks():
    p = _apply(_plan(), "ripple_delete", {"item_id": "c1"})
    assert plan_duration_ms(p) == 4000
    pl = {x.item.id: x for x in layout_v3(p)}
    assert (pl["c2"].tl_start_ms, pl["c2"].tl_end_ms) == (0, 4000)
    p = _apply(p, "add_caption_item", {"text": "one", "start_ms": 0, "end_ms": 1000})
    p = _apply(p, "add_caption_item", {"text": "two", "start_ms": 1200, "end_ms": 2000})
    p = _apply(p, "add_caption_item", {"text": "before", "start_ms": 500, "end_ms": 1200})
    cap_first = next(i.id for i in next(t for t in p.tracks if t.id == "captions").items if i.text == "one")
    p = _apply(p, "ripple_delete", {"item_id": cap_first})
    caps = {i.text: (i.start_ms, i.end_ms) for i in next(t for t in p.tracks if t.id == "captions").items}
    assert caps["two"] == (200, 1000)
    assert caps["before"] == (500, 1200)
    with pytest.raises(OpError, match="no item"):
        _apply(p, "ripple_delete", {"item_id": "missing"})


def test_roll_slip_and_slide_on_the_video_track():
    base = _plan()
    rolled = _apply(base, "roll_edit", {"clip_id": "c1", "delta_ms": 500})
    assert (_clip(rolled, "c1").src_out_ms, _clip(rolled, "c2").src_in_ms) == (5500, 8500)
    assert plan_duration_ms(rolled) == plan_duration_ms(base) == 9000
    rolled_back = _apply(rolled, "roll_edit", {"clip_id": "c1", "delta_ms": -1000})
    assert (_clip(rolled_back, "c1").src_out_ms, _clip(rolled_back, "c2").src_in_ms) == (4500, 7500)
    with pytest.raises(OpError):
        _apply(base, "roll_edit", {"clip_id": "c2", "delta_ms": 100})
    with pytest.raises(OpError):
        _apply(base, "roll_edit", {"clip_id": "c1", "delta_ms": 50_000})
    with pytest.raises(OpError):
        _apply(base, "roll_edit", {"clip_id": "c1", "delta_ms": 0})

    slipped = _apply(base, "slip_clip", {"clip_id": "c1", "delta_ms": 1000})
    assert (_clip(slipped, "c1").src_in_ms, _clip(slipped, "c1").src_out_ms) == (1000, 6000)
    assert plan_duration_ms(slipped) == 9000
    first = next(x for x in layout_v3(slipped) if x.item.id == "c1")
    assert (first.tl_start_ms, first.tl_end_ms) == (0, 5000)
    with pytest.raises(OpError, match="leave the source"):
        _apply(base, "slip_clip", {"clip_id": "c1", "delta_ms": -1})
    with pytest.raises(OpError, match="leave the source"):
        _apply(base, "slip_clip", {"clip_id": "c1", "delta_ms": 55_500})

    p3 = _plan()
    p3 = p3.model_copy(update={"tracks": [
        t.model_copy(update={"items": [*t.items, ClipItem(id="c3", asset_id="a", src_in_ms=20000, src_out_ms=25000)]})
        if t.id == "video" else t for t in p3.tracks
    ]})
    slid = _apply(p3, "slide_clip", {"clip_id": "c2", "delta_ms": 300})
    assert (_clip(slid, "c1").src_out_ms, _clip(slid, "c3").src_in_ms) == (5300, 20300)
    assert plan_duration_ms(slid) == 14_000
    assert next(x for x in layout_v3(slid) if x.item.id == "c2").tl_start_ms == 5300
    with pytest.raises(OpError, match="both sides"):
        _apply(base, "slide_clip", {"clip_id": "c1", "delta_ms": 100})
    with pytest.raises(OpError, match="both sides"):
        _apply(p3, "slide_clip", {"clip_id": "c3", "delta_ms": 100})


def test_keyframes_and_transform_ops():
    p = _apply(_plan(), "set_keyframe", {"clip_id": "c1", "property": "scale", "t_ms": 1000, "value": 1.2, "ease": "ease_in"})
    tr = _clip(p, "c1").transform
    assert [(k.t_ms, k.value, k.ease) for k in tr.scale] == [(0, 1.0, "linear"), (1000, 1.2, "ease_in")]
    assert prop_value(tr.scale, 500) == pytest.approx(1.1)  # ease on a key shapes the segment after it
    p2 = _apply(p, "set_keyframe", {"clip_id": "c1", "property": "scale", "t_ms": 2000, "value": 1.6})
    assert prop_value(_clip(p2, "c1").transform.scale, 1500) == pytest.approx(1.2 + 0.4 * 0.25)
    p = _apply(p, "set_keyframe", {"clip_id": "c1", "property": "scale", "t_ms": 1000, "value": 1.5})
    assert [(k.t_ms, k.value) for k in _clip(p, "c1").transform.scale] == [(0, 1.0), (1000, 1.5)]
    p = _apply(p, "set_keyframe", {"clip_id": "c1", "property": "scale", "t_ms": 1000, "value": None})
    assert [(k.t_ms, k.value) for k in _clip(p, "c1").transform.scale] == [(0, 1.0)]
    with pytest.raises(OpError, match="no keyframes"):
        _apply(p, "set_keyframe", {"clip_id": "c1", "property": "x", "t_ms": 0, "value": None})
    p = _apply(p, "set_keyframe", {"clip_id": "c1", "property": "x", "t_ms": 500, "value": 0.8})
    assert [(k.t_ms, k.value) for k in _clip(p, "c1").transform.x] == [(0, 0.5), (500, 0.8)]
    p = _apply(p, "set_transform", {"clip_id": "c1", "x": 0.25, "opacity": [Keyframe(t_ms=0, value=0.0), Keyframe(t_ms=500, value=1.0)]})
    assert _clip(p, "c1").transform.x == 0.25 and len(_clip(p, "c1").transform.opacity) == 2
    assert prop_value(_clip(p, "c1").transform.scale, 100) == 1.0
    with pytest.raises(OpError, match="nothing to set"):
        _apply(p, "set_transform", {"clip_id": "c1"})
    with pytest.raises(OpError, match="no item"):
        _apply(p, "set_keyframe", {"clip_id": "nope", "property": "x", "t_ms": 0, "value": 1})


def test_graphic_caption_and_marker_ops():
    p = _apply(_plan(), "add_graphic", {"text": "Hello", "start_ms": 1000, "duration_ms": 2000})
    g = next(i for t in p.tracks if t.id == "titles" for i in t.items)
    assert (g.item_type, g.kind, g.text, g.end_ms, g.position) == ("graphic", "title", "Hello", 3000, "top")
    p = _apply(p, "add_graphic", {"text": "Ava", "kind": "lower_third", "start_ms": 500, "duration_ms": 1500})
    titles = next(t for t in p.tracks if t.id == "titles").items
    assert [x.text for x in titles] == ["Ava", "Hello"]
    with pytest.raises(OpError, match="not a graphics track"):
        _apply(p, "add_graphic", {"text": "x", "start_ms": 0, "duration_ms": 500, "track_id": "video"})

    cap = _apply(p, "add_caption_item", {"text": "hi there", "start_ms": 0, "end_ms": 800, "style": {"size": 60}})
    c = next(i for t in cap.tracks if t.id == "captions" for i in t.items)
    assert (c.item_type, c.text, c.style.size) == ("caption", "hi there", 60)
    with pytest.raises(OpError, match="after start"):
        _apply(p, "add_caption_item", {"text": "x", "start_ms": 800, "end_ms": 800})
    with pytest.raises(OpError, match="not a caption track"):
        _apply(p, "add_caption_item", {"text": "x", "start_ms": 0, "end_ms": 800, "track_id": "titles"})

    m = _apply(p, "add_marker", {"t_ms": 500, "label": "here", "kind": "review"})
    assert [(x.kind, x.t_ms, x.label) for x in m.markers] == [("review", 500, "here")]


def test_validation_refuses_unknown_assets_and_bad_edits():
    bad = _plan()
    bad.tracks[0] = bad.tracks[0].model_copy(update={"items": [ClipItem(id="c1", asset_id="ghost", src_in_ms=0, src_out_ms=4000)]})
    with pytest.raises(OpError, match="unknown asset"):
        execute_v3(bad, "set_transform", {"clip_id": "c1", "x": 0.2}, _ctx())
    with pytest.raises(OpError, match="invalid plan"):
        _apply(_plan(), "roll_edit", {"clip_id": "c1", "delta_ms": 50_000})
    with pytest.raises(pydantic.ValidationError, match="duplicate item"):
        EditPlanV3(project_id="p", tracks=[{"id": "video", "kind": "video", "items": [
            {"item_type": "clip", "id": "same", "asset_id": "a", "src_in_ms": 0, "src_out_ms": 500},
            {"item_type": "clip", "id": "same", "asset_id": "a", "src_in_ms": 1000, "src_out_ms": 1500},
        ]}])


def test_locks_block_ai_but_never_the_user():
    p = _apply(_plan(), "add_graphic", {"text": "Title", "start_ms": 0, "duration_ms": 1000})
    gid = next(t for t in p.tracks if t.id == "titles").items[0].id
    p = _apply(p, "add_track", {"id": "titles2", "kind": "graphics"})

    native = p.model_copy(update={"tracks": [
        t.model_copy(update={"items": [i.model_copy(update={"locked": True}) if i.id == "c1" else i for i in t.items]})
        if t.id == "video" else t for t in p.tracks
    ]})
    with pytest.raises(OpError, match="locked clip"):
        _apply(native, "set_transform", {"clip_id": "c1", "x": 0.2}, actor="ai")
    assert _apply(native, "set_transform", {"clip_id": "c1", "x": 0.2}, actor="user") is not None

    range_lock = p.model_copy(update={"locks": [Lock(id="l4", scope=ScopeRef(kind="time_range", start_ms=0, end_ms=1000), reason="range")]})
    with pytest.raises(OpError, match="locked range"):
        _apply(range_lock, "set_transform", {"clip_id": "c1", "x": 0.2}, actor="ai")
    assert _apply(range_lock, "set_transform", {"clip_id": "c1", "x": 0.2}, actor="user") is not None

    locked = p.model_copy(update={"locks": [
        Lock(id="l1", scope=ScopeRef(kind="clip", clip_ids=["c2"]), reason="keep"),
        Lock(id="l2", scope=ScopeRef(kind="track", track="video"), reason="video"),
        Lock(id="l3", scope=ScopeRef(kind="element", element_type="overlay", element_id=gid), reason="title"),
    ]})
    for name, params in [
        ("slip_clip", {"clip_id": "c2", "delta_ms": 100}),
        ("roll_edit", {"clip_id": "c1", "delta_ms": 100}),
        ("ripple_delete", {"item_id": "c1"}),
        ("move_item", {"item_id": gid, "to_track": "titles2"}),
        ("set_transform", {"clip_id": "c2", "scale": 1.1}),
    ]:
        with pytest.raises(OpError, match="locked"):
            _apply(locked, name, params, actor="ai")
        assert _apply(locked, name, params, actor="user") is not None

    whole = p.model_copy(update={"locks": [Lock(id="l0", scope=ScopeRef(kind="whole"), reason="all")]})
    with pytest.raises(OpError, match="whole project is locked"):
        _apply(whole, "add_marker", {"t_ms": 10}, actor="ai")
    assert _apply(whole, "add_marker", {"t_ms": 10}, actor="user").markers[0].t_ms == 10

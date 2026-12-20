"""R1.2: unified op dispatch + lock scopes on v3 plans (API, tools, agents, undo/redo, provenance)."""
from __future__ import annotations

from fastapi.testclient import TestClient

import pytest

from cutcraft.api.app import create_app
from cutcraft.config import Settings, get_settings, set_settings
from cutcraft.core import ops
from cutcraft.core.ops import OpContext, OpError
from cutcraft.core.ops_v3 import V3_REGISTRY, catalog_v3, execute_v3
from cutcraft.core.schemas import (
    AdjustmentItem, CaptionItem, ClipItem, EditPlanV3, GraphicItem, Lock, Marker, MediaAsset, ScopeRef, SoundTrackItem,
    Track,
)
from cutcraft.core.store import Workspace
from cutcraft.core.txn import BatchError, LockViolation, ToolBeltViolation, execute_batch, execute_one


def _asset(aid, dur, role="footage"):
    return MediaAsset(asset_id=aid, original_filename=aid, relative_path=aid, sha256="0", role=role, duration_ms=dur,
                      width=1280, height=720, has_audio=True)


def _ctx(actor="user", agent_id=None, run_id=None):
    return OpContext(assets={"a": _asset("a", 60_000), "m": _asset("m", 30_000, "music")},
                     actor=actor, agent_id=agent_id, run_id=run_id)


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
            {"id": "broll", "kind": "video", "items": []},  # extra track
            {"id": "captions", "kind": "caption", "items": []},
            {"id": "music", "kind": "music", "items": []},
            {"id": "sfx", "kind": "sfx", "items": []},
            {"id": "dialogue", "kind": "audio", "items": []},
        ],
    })


def _clean_plan():
    """A v3 plan with only the six canonical tracks and no markers - fully 1.7-representable, so the legacy bridge works."""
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


def _v3_project(tmp_path):
    p = Workspace(tmp_path / "ws").create("r12")
    p.put_asset(_asset("a", 60_000))
    p.put_asset(_asset("m", 30_000, "music"))
    v3 = _plan()
    p.commit_plan(v3, "draft", "user")
    return p


def test_v3_registry_and_catalog_include_locks():
    assert "add_lock" in V3_REGISTRY and "remove_lock" in V3_REGISTRY
    names = {t["tool"] for t in catalog_v3()}
    assert {"add_lock", "remove_lock"} <= names


def test_execute_one_routes_v3_op_natively_and_legacy_op_via_bridge():
    p = _plan()
    # v3 op native on a v3 plan
    out = execute_one(p, "add_marker", {"t_ms": 500, "label": "beat", "kind": "beat"}, _ctx())
    assert len(out[0].markers) == 1 and out[0].markers[0].label == "beat"
    # legacy op bridged onto a v3 plan (set_speed on clip c1) - clean plan, fully 1.7-representable
    out = execute_one(_clean_plan(), "set_speed", {"clip_id": "c1", "speed": 1.5}, _ctx())
    c1 = next(it for t in out[0].tracks if t.id == "video" for it in t.items if it.id == "c1")
    assert c1.speed == 1.5
    # unknown op rejected
    try:
        execute_one(_clean_plan(), "nope_op", {}, _ctx())
        raise AssertionError("expected OpError")
    except OpError as e:
        assert "unknown tool" in str(e)


def test_add_lock_remove_lock_on_v3_plan():
    p = _plan()
    out = execute_one(p, "add_lock", {"scope": {"kind": "clip", "clip_ids": ["c1"]}, "reason": "keep"}, _ctx("user"))
    assert len(out[0].locks) == 1 and out[0].locks[0].scope.kind == "clip"
    out = execute_one(out[0], "remove_lock", {"lock_id": out[0].locks[0].id}, _ctx("user"))
    assert out[0].locks == []


def test_execute_batch_runs_v3_ops_and_enforces_tool_belt():
    p = _plan()
    batch = [{"tool": "add_marker", "params": {"t_ms": 100, "label": "a", "kind": "beat"}},
             {"tool": "set_keyframe", "params": {"clip_id": "c1", "property": "scale", "t_ms": 1000, "value": 1.2}}]
    res = execute_batch(p, batch, _ctx("ai", agent_id="agent1", run_id="run1"),
                        allowed_ops={"add_marker", "set_keyframe"})
    assert len(res.applied) == 2 and len(res.plan.markers) == 1
    # disallowed op rejected atomically (plan untouched)
    bad = [{"tool": "add_track", "params": {"id": "x", "kind": "video"}}]
    try:
        execute_batch(p, bad, _ctx("ai"), allowed_ops={"set_speed"})
        raise AssertionError("expected ToolBeltViolation")
    except ToolBeltViolation:
        pass


def test_lock_matrix_blocks_ai_not_user_v3():
    base = _plan()
    base = execute_one(base, "add_graphic", {"text": "Title", "start_ms": 0, "duration_ms": 1000},
                       _ctx("ai", agent_id="ag", run_id="rn"))[0]  # AI-added: user_touched=False
    gid = next(it for t in base.tracks if t.id == "titles" for it in t.items).id
    locked = base.model_copy(update={"locks": [
        Lock(id="l1", scope=ScopeRef(kind="clip", clip_ids=["c2"]), reason="keep clip"),
        Lock(id="l2", scope=ScopeRef(kind="track", track="broll"), reason="extra track"),
        Lock(id="l3", scope=ScopeRef(kind="element", element_type="overlay", element_id=gid), reason="title"),
        Lock(id="l4", scope=ScopeRef(kind="element", element_type="adjustment", element_id="adj"), reason="adj"),
        Lock(id="l5", scope=ScopeRef(kind="time_range", start_ms=0, end_ms=2000), reason="range"),
    ]})

    # clip lock: c2 is clip-locked
    try:
        execute_v3(locked, "set_transform", {"clip_id": "c2", "scale": 1.1}, _ctx("ai"))
        raise AssertionError("expected clip-lock violation")
    except OpError as e:
        assert "locked clip" in str(e)
    execute_v3(locked, "set_transform", {"clip_id": "c2", "scale": 1.1}, _ctx("user"))  # user override

    # time range lock: c1 is placed 0-5000, overlapping the locked 0-2000 range
    try:
        execute_v3(locked, "set_transform", {"clip_id": "c1", "x": 0.2}, _ctx("ai"))
        raise AssertionError("expected range-lock violation")
    except OpError as e:
        assert "locked range" in str(e)
    execute_v3(locked, "set_transform", {"clip_id": "c1", "x": 0.2}, _ctx("user"))

    # element lock: graphic gid is locked; moving it to another graphics track changes its track
    titles2 = execute_v3(locked, "add_track", {"id": "titles2", "kind": "graphics"}, _ctx("ai"))[0]
    try:
        execute_v3(titles2, "move_item", {"item_id": gid, "to_track": "titles2"}, _ctx("ai"))
        raise AssertionError("expected element-lock violation")
    except OpError as e:
        assert "locked overlay" in str(e)
    execute_v3(titles2, "move_item", {"item_id": gid, "to_track": "titles2"}, _ctx("user"))


def test_whole_lock_blocks_ai_not_user():
    base = _plan()
    whole = base.model_copy(update={"locks": [Lock(id="l0", scope=ScopeRef(kind="whole"), reason="all")]})
    try:
        execute_v3(whole, "add_marker", {"t_ms": 10, "label": "x"}, _ctx("ai"))
        raise AssertionError("expected whole-lock violation")
    except OpError as e:
        assert "whole project is locked" in str(e)
    assert execute_v3(whole, "add_marker", {"t_ms": 10, "label": "x"}, _ctx("user"))[0].markers[0].t_ms == 10


def test_provenance_user_touched_and_ai_marks():
    p = _plan()
    # human op: user_touched set on changed item
    out, _, _ = execute_v3(p, "set_transform", {"clip_id": "c1", "x": 0.25}, _ctx("user"))
    c1 = next(it for t in out.tracks if t.id == "video" for it in t.items if it.id == "c1")
    assert c1.provenance.user_touched is True and c1.provenance.actor == "user"
    # AI op: actor ai + agent/run recorded
    out2, _, _ = execute_v3(out, "set_transform", {"clip_id": "c2", "scale": 1.1}, _ctx("ai", agent_id="ag", run_id="rn"))
    c2 = next(it for t in out2.tracks if t.id == "video" for it in t.items if it.id == "c2")
    assert c2.provenance.actor == "ai" and c2.provenance.agent == "ag" and c2.provenance.run_id == "rn"
    # c1 unchanged by AI op keeps user_touched True
    c1b = next(it for t in out2.tracks if t.id == "video" for it in t.items if it.id == "c1")
    assert c1b.provenance.user_touched is True


def test_undo_redo_atomic_on_v3(tmp_path, monkeypatch):
    old = get_settings()
    set_settings(Settings(home=old.home, plan_v3=True))
    try:
        p = Workspace(tmp_path / "ws").create("r12 undo")
        p.put_asset(_asset("a", 60_000))
        p.commit_plan(_clean_plan(), "draft", "user")
        rev_before = p.current_revision()
        new, _, _ = execute_one(p.plan_v3(), "set_speed", {"clip_id": "c1", "speed": 1.5}, _ctx("user"))
        committed = p.commit_plan(new, "speed", "user", {"tool": "set_speed"})
        assert committed.revision == rev_before + 1
        p.undo()
        v3 = p.plan_v3()
        c1 = next(it for t in v3.tracks if t.id == "video" for it in t.items if it.id == "c1")
        assert c1.speed == 1.0  # undone
        assert p.redo() is not None
        v3 = p.plan_v3()
        c1 = next(it for t in v3.tracks if t.id == "video" for it in t.items if it.id == "c1")
        assert c1.speed == 1.5  # redone
    finally:
        set_settings(old)


def test_deterministic_split_ids_via_bridge():
    p = _clean_plan()
    a = execute_one(p, "split_clip", {"clip_id": "c1", "at_src_ms": 2500}, _ctx("user"))[0]
    b = execute_one(_clean_plan(), "split_clip", {"clip_id": "c1", "at_src_ms": 2500}, _ctx("user"))[0]
    piece_a = [it.id for t in a.tracks for it in t.items if it.id.startswith("clip_") and it.id != "c1"]
    piece_b = [it.id for t in b.tracks for it in t.items if it.id.startswith("clip_") and it.id != "c1"]
    assert piece_a == piece_b  # deterministic id across replays


def test_api_apply_op_and_lock_on_v3_project(tmp_path):
    old = get_settings()
    set_settings(Settings(home=tmp_path / "ws", plan_v3=True, asr_provider="mock", llm_provider="mock"))
    try:
        p = Workspace(tmp_path / "ws").create("r12 api")
        p.put_asset(_asset("a", 60_000))
        p.put_asset(_asset("m", 30_000, "music"))
        p.commit_plan(_clean_plan(), "draft", "user")  # clean, 1.7-representable v3 plan
        c = TestClient(create_app(get_settings()), base_url="http://127.0.0.1")
        pid = p.id
        # v3 op through the API
        r = c.post(f"/api/projects/{pid}/ops", json={"tool": "add_marker", "params": {"t_ms": 300, "label": "api beat",
                                                                                      "kind": "beat"}})
        assert r.status_code == 200, r.text
        plan = c.get(f"/api/projects/{pid}/plan").json()["plan"]
        assert any(m["label"] == "api beat" for m in plan["markers"])
        # another v3 op (keyframe) through the API
        r = c.post(f"/api/projects/{pid}/ops", json={"tool": "set_keyframe", "params": {"clip_id": "c1",
                                                                                        "property": "scale",
                                                                                        "t_ms": 1000, "value": 1.2}})
        assert r.status_code == 200, r.text
        # lock via API
        r = c.post(f"/api/projects/{pid}/locks", json={"scope": {"kind": "clip", "clip_ids": ["c1"]},
                                                       "reason": "keep"})
        assert r.status_code == 200, r.text
        # remove lock
        lid = [l["id"] for l in c.get(f"/api/projects/{pid}/plan").json()["plan"]["locks"]][0]
        r = c.delete(f"/api/projects/{pid}/locks/{lid}")
        assert r.status_code == 200, r.text
    finally:
        set_settings(old)


def test_remove_marker_op():
    p = _plan()
    p = execute_v3(p, "add_marker", {"t_ms": 500, "label": "beat", "kind": "beat"}, _ctx("user"))[0]
    mid = p.markers[0].id
    assert len(p.markers) == 1
    p = execute_v3(p, "remove_marker", {"marker_id": mid}, _ctx("user"))[0]
    assert p.markers == []
    with pytest.raises(OpError, match="no marker"):
        execute_v3(p, "remove_marker", {"marker_id": mid}, _ctx("user"))


def test_provenance_user_touched_on_human_op():
    p = _plan()
    out, _, _ = execute_v3(p, "set_transform", {"clip_id": "c1", "x": 0.25}, _ctx("user"))
    c1 = next(it for t in out.tracks if t.id == "video" for it in t.items if it.id == "c1")
    assert c1.provenance.user_touched is True
    assert c1.provenance.actor == "user"


def test_provenance_ai_marks_agent_and_run():
    p = _plan()
    out2, _, _ = execute_v3(p, "set_transform", {"clip_id": "c2", "scale": 1.1},
                            _ctx("ai", agent_id="ag", run_id="rn"))
    c2 = next(it for t in out2.tracks if t.id == "video" for it in t.items if it.id == "c2")
    assert c2.provenance.actor == "ai"
    assert c2.provenance.agent == "ag"
    assert c2.provenance.run_id == "rn"


def test_soft_lock_blocks_ai_not_user():
    """AI cannot modify an item the user has touched (user_touched provenance = soft lock)."""
    p = _plan()
    # human touches c1 -> user_touched=True
    p = execute_v3(p, "set_transform", {"clip_id": "c1", "x": 0.25}, _ctx("user"))[0]
    c1 = next(it for t in p.tracks if t.id == "video" for it in t.items if it.id == "c1")
    assert c1.provenance.user_touched is True

    # AI modifying c1 is blocked by soft lock
    try:
        execute_v3(p, "set_transform", {"clip_id": "c1", "scale": 1.1}, _ctx("ai", agent_id="ag", run_id="rn"))
        raise AssertionError("expected soft-lock violation")
    except OpError as e:
        assert "soft-locked" in str(e)

    # AI modifying c2 (untouched) is fine
    out = execute_v3(p, "set_transform", {"clip_id": "c2", "scale": 1.1}, _ctx("ai", agent_id="ag", run_id="rn"))[0]
    c2 = next(it for t in out.tracks if t.id == "video" for it in t.items if it.id == "c2")
    assert c2.provenance.actor == "ai"
    assert c2.provenance.user_touched is False  # AI changes don't set user_touched

    # user can still modify c1 (soft lock doesn't block humans)
    out = execute_v3(p, "set_transform", {"clip_id": "c1", "y": 0.5}, _ctx("user"))[0]
    c1b = next(it for t in out.tracks if t.id == "video" for it in t.items if it.id == "c1")
    assert c1b.provenance.user_touched is True


def test_provenance_propagation_split_move_speed():
    """Provenance/user_touched propagates across split, move and speed ops."""
    p = _clean_plan()
    # human set_speed on c1 -> c1.user_touched=True, c2 untouched
    p = execute_one(p, "set_speed", {"clip_id": "c1", "speed": 1.5}, _ctx("user"))[0]
    c1 = next(it for t in p.tracks if t.id == "video" for it in t.items if it.id == "c1")
    c2 = next(it for t in p.tracks if t.id == "video" for it in t.items if it.id == "c2")
    assert c1.provenance.user_touched is True
    assert c2.provenance.user_touched is False

    # AI speed on c1 (user-touched) is blocked by soft lock
    try:
        execute_one(p, "set_speed", {"clip_id": "c1", "speed": 2.0}, _ctx("ai"))
        raise AssertionError("expected soft-lock violation on c1")
    except OpError as e:
        assert "soft-locked" in str(e)

    # AI speed on untouched c2 succeeds
    out = execute_one(p, "set_speed", {"clip_id": "c2", "speed": 0.5}, _ctx("ai"))[0]
    c2b = next(it for t in out.tracks if t.id == "video" for it in t.items if it.id == "c2")
    assert c2b.provenance.actor == "ai"
    assert c2b.provenance.user_touched is False

    # human splits c1 -> both split pieces and c2 (reordered) are user_touched
    p = execute_one(p, "split_clip", {"clip_id": "c1", "at_src_ms": 2500}, _ctx("user"))[0]
    video_items = [it for t in p.tracks if t.id == "video" for it in t.items]
    assert len(video_items) == 3  # c1a, c1b, c2 (reordered by split)
    for it in video_items:
        assert it.provenance.user_touched is True


def test_undo_redo_preserves_provenance_and_markers(tmp_path):
    """Provenance and markers survive save/undo/migration (v3 is the default)."""
    old = get_settings()
    set_settings(Settings(home=tmp_path / "ws", plan_v3=True))
    try:
        p = Workspace(tmp_path / "ws").create("r16 prov")
        p.put_asset(_asset("a", 60_000))
        p.commit_plan(_clean_plan(), "draft", "user")

        # add a marker + touch a clip
        p_v3 = p.plan_v3()
        p_v3 = execute_v3(p_v3, "add_marker", {"t_ms": 500, "label": "review"}, _ctx("user"))[0]
        p_v3 = execute_v3(p_v3, "set_transform", {"clip_id": "c1", "x": 0.25}, _ctx("user"))[0]
        p.commit_plan(p_v3, "marker + touch", "user")

        rev = p.current_revision()
        assert rev == 2
        v3 = p.plan_v3()
        assert len(v3.markers) == 1 and v3.markers[0].label == "review"
        c1 = next(it for t in v3.tracks if t.id == "video" for it in t.items if it.id == "c1")
        assert c1.provenance.user_touched is True

        # undo restores previous state (marker gone, provenance reset)
        p.undo()
        v3 = p.plan_v3()
        assert len(v3.markers) == 0
        c1 = next(it for t in v3.tracks if t.id == "video" for it in t.items if it.id == "c1")
        assert c1.provenance.user_touched is False

        # redo brings it back
        p.redo()
        v3 = p.plan_v3()
        assert len(v3.markers) == 1
        c1 = next(it for t in v3.tracks if t.id == "video" for it in t.items if it.id == "c1")
        assert c1.provenance.user_touched is True
    finally:
        set_settings(old)


def test_marker_api_endpoints(tmp_path):
    old = get_settings()
    set_settings(Settings(home=tmp_path / "ws", plan_v3=True, asr_provider="mock", llm_provider="mock"))
    try:
        p = Workspace(tmp_path / "ws").create("r16 markers")
        p.put_asset(_asset("a", 60_000))
        p.commit_plan(_clean_plan(), "draft", "user")
        c = TestClient(create_app(get_settings()), base_url="http://127.0.0.1")
        pid = p.id

        # list markers (empty)
        r = c.get(f"/api/projects/{pid}/markers")
        assert r.status_code == 200 and r.json()["markers"] == []

        # add marker
        r = c.post(f"/api/projects/{pid}/markers", json={"t_ms": 500, "label": "review", "kind": "review"})
        assert r.status_code == 200, r.text
        plan = c.get(f"/api/projects/{pid}/plan").json()["plan"]
        assert any(m["label"] == "review" and m["kind"] == "review" for m in plan["markers"])
        mid = [m["id"] for m in plan["markers"] if m["label"] == "review"][0]

        # list markers (one)
        r = c.get(f"/api/projects/{pid}/markers")
        assert len(r.json()["markers"]) == 1

        # remove marker
        r = c.delete(f"/api/projects/{pid}/markers/{mid}")
        assert r.status_code == 200, r.text
        plan = c.get(f"/api/projects/{pid}/plan").json()["plan"]
        assert plan["markers"] == []
    finally:
        set_settings(old)

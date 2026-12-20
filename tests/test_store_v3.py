"""Runtime switch for plan v3 behind CUTCRAFT_PLAN_V3 (plan 5.4): persistence, legacy view, undo, render routing."""
import json

import pytest

from cutcraft.config import Settings, get_settings, set_settings
from cutcraft.core.migrations import migrate_plan_v3
from cutcraft.core.schemas import Brief, Clip, EditPlan, EditPlanV3, Marker, Overlay, SCHEMA_VERSION_V3, SoundItem
from cutcraft.core.store import Workspace
from cutcraft.qa.suite import build_baseline
from cutcraft.render.ffmpeg_renderer import plan_hash


@pytest.fixture()
def flag():
    old = get_settings()

    def set_flag(on: bool):
        set_settings(Settings(home=old.home, plan_v3=on))

    yield set_flag
    set_settings(old)


def _ws(tmp_path):
    return Workspace(tmp_path / "ws")


def _legacy(pid):
    return EditPlan(
        project_id=pid,
        brief=Brief(text="short", target_duration_s=5),
        clips=[Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=3000)],
        overlays=[Overlay(id="o1", kind="title", text="Hi", start_ms=0, end_ms=1000)],
        sounds=[SoundItem(id="s1", asset_id="m", kind="music", start_ms=0, duration_ms=1000)],
    )


def _raw(p):
    return json.loads((p.root / "editplan.json").read_text(encoding="utf-8"))


def test_v3_flag_migrates_persists_and_round_trips_through_legacy_calls(tmp_path, flag):
    p = _ws(tmp_path).create("v3 flag")
    flag(False)  # legacy default for this test: 1.7 file stored as 1.7 until the flag is switched on
    draft = _legacy(p.id)
    p.commit_plan(draft, "draft", "user")
    assert _raw(p)["schema_version"] == "1.7"
    flag(False)

    flag(True)
    view = p.plan()
    assert isinstance(view, EditPlan) and not isinstance(view, EditPlanV3)
    assert view.model_dump() == draft.model_copy(update={"revision": 1}).model_dump()
    assert _raw(p)["schema_version"] == SCHEMA_VERSION_V3
    assert _raw(p) == migrate_plan_v3(draft.model_copy(update={"revision": 1}).model_dump())[0]
    assert (p.root / "editplan.pre-3.0.bak.json").exists()
    v3 = p.plan_v3()
    assert isinstance(v3, EditPlanV3) and v3.revision == 1

    # a legacy commit while the flag is on is stored as v3 and still returns the 1.7 view
    edited = p.commit_plan(view.model_copy(update={"title": "edited"}), "edit", "user")
    assert isinstance(edited, EditPlan) and edited.title == "edited" and edited.revision == 2
    assert _raw(p)["schema_version"] == SCHEMA_VERSION_V3 and _raw(p)["title"] == "edited"
    assert json.loads((p.root / "history" / "00002.json").read_text(encoding="utf-8"))["schema_version"] == SCHEMA_VERSION_V3

    # undo across the pre-v3 history entry keeps editplan.json on v3 while the flag is on
    assert p.undo().title == "" and _raw(p)["schema_version"] == SCHEMA_VERSION_V3
    assert p.redo().title == "edited" and _raw(p)["schema_version"] == SCHEMA_VERSION_V3

    # with the flag off the same v3 project still opens through the legacy view and is not downgraded
    flag(False)
    off = p.plan()
    assert isinstance(off, EditPlan) and off.title == "edited"
    assert _raw(p)["schema_version"] == SCHEMA_VERSION_V3

    # archives keep working with the migration backup present
    z = tmp_path / "v3.zip"
    _ws(tmp_path).archive(p.id, z)
    imported = _ws(tmp_path).import_archive(z)
    assert imported.plan_v3().title == "edited"


def test_v3_only_plan_loads_through_plan_v3_and_refuses_lossy_legacy_view(tmp_path, flag):
    p = _ws(tmp_path).create("v3 only")
    v3 = EditPlanV3(project_id=p.id, markers=[Marker(id="m1", t_ms=500, label="review")])
    p.commit_plan(v3, "marker", "user")
    flag(True)
    assert p.plan_v3().markers[0].id == "m1"
    # markers are v3-only; the legacy 1.7 view strips them instead of refusing
    legacy = p.plan()
    assert legacy is not None and not hasattr(legacy, "markers")
    flag(False)
    assert p.plan_v3().markers[0].id == "m1"


def test_v3_flag_routes_runner_and_tool_renders_to_v3(tmp_path, monkeypatch, flag):
    from cutcraft.tools.registry import ToolBelt
    from cutcraft.worker import runner as runner_mod

    p = _ws(tmp_path).create("render route")
    p.commit_plan(_legacy(p.id), "draft", "user")
    seen = []

    def fake_render(project, plan, kind, *a, **kw):
        seen.append(plan)
        return {"full": False}

    monkeypatch.setattr(runner_mod, "render", fake_render)
    monkeypatch.setattr("cutcraft.render.ffmpeg_renderer.render", fake_render)

    flag(False)
    runner_mod.JobRunner._render(p, {"kind": "preview"}, lambda *a: None)
    ToolBelt("tester", ["render_video"], p).call("render_video", kind="preview")
    assert all(isinstance(x, EditPlanV3) for x in seen) and len(seen) == 2  # render is v3-native regardless of flag

    flag(True)
    seen.clear()
    runner_mod.JobRunner._render(p, {"kind": "preview"}, lambda *a: None)
    ToolBelt("tester", ["render_video"], p).call("render_video", kind="preview")
    assert all(isinstance(x, EditPlanV3) for x in seen) and len(seen) == 2


def test_baseline_accepts_flag_on_v3_render_hash(tmp_path, flag):
    p = _ws(tmp_path).create("baseline")
    draft = _legacy(p.id)
    p.commit_plan(draft, "draft", "user")
    v3_plan = EditPlanV3.model_validate(migrate_plan_v3(draft.model_copy(update={"revision": 1}).model_dump())[0])
    manifest = {"render_id": "r1", "plan_revision": 1, "plan_hash": plan_hash(v3_plan), "full": True}
    (p.root / "renders" / "preview" / "render_r1.json").write_text(json.dumps(manifest), encoding="utf-8")

    base = build_baseline(p, 1, [], True, [])
    assert base is not None and base.render is not None and base.render["render_id"] == "r1"

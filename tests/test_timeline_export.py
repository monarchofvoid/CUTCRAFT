"""Cross-cutting timeline export: EDL/FCPXML/OTIO round-trip, tool, renderer manifest and gate."""
import copy
import json

import pytest

from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.core.ops import OpError, ToolBeltViolation
from cutcraft.core.schemas import Clip, EditPlan, OutputProfile, Transition
from cutcraft.core.store import Workspace, atomic_write_json, sha256_file
from cutcraft.media import ingest
from cutcraft.media.ffmpeg import ffmpeg
from cutcraft.render.timeline_export import (
    FORMATS, OMITTED, PROVIDER, build_edl, export_timeline, frames_for_ms, parse_edl, parse_fcpxml,
    parse_otio, parse_timecode, timecode, timeline_segments,
)
from cutcraft.tools.registry import ToolBelt


def _setup(tmp_path):
    src = tmp_path / "src.mp4"
    ffmpeg(["-y", "-f", "lavfi", "-i", "color=c=red:s=160x90:r=30:d=4",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)])
    p = Workspace(tmp_path / "ws").create("export")
    a = ingest.ingest_file(p, src, "src.mp4", move=False)
    plan = EditPlan(
        project_id=p.id, title="Test <Cut> & Title",
        profile=OutputProfile(width=320, height=180, fps=30, name="test_180"),
        clips=[
            Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=1000, role="hook"),
            Clip(id="c2", asset_id=a.asset_id, src_in_ms=1000, src_out_ms=2000, speed=1.5,
                 transition_in=Transition(kind="fade", duration_ms=300)),
            Clip(id="c3", asset_id=a.asset_id, src_in_ms=2000, src_out_ms=3200, role="payoff"),
        ],
    )
    plan = p.commit_plan(plan, "seed", "user")
    rid = "render_tl"
    manifest = {"render_id": rid, "kind": "preview", "plan_revision": plan.revision,
                "path": f"renders/preview/{rid}.mp4", "width": 160, "height": 90, "expected_ms": 2867,
                "full": True, "created": 1.0}
    atomic_write_json(p.resolve(f"renders/preview/{rid}.json"), manifest)
    return p, plan, manifest


def test_timeline_export_golden_roundtrip_and_tool(tmp_path):
    p, plan, manifest = _setup(tmp_path)
    assert timecode(90, 30) == "00:00:03:00" and parse_timecode("00:00:03:00", 30) == 90
    assert parse_timecode(timecode(123456, 30), 30) == 123456
    with pytest.raises(ValueError):
        parse_timecode("00:00:00:30", 30)
    with pytest.raises(ValueError):
        parse_timecode("nope", 30)

    segs, trans = timeline_segments(plan)
    assert [(s["clip_id"], s["tl_start_ms"], s["tl_end_ms"]) for s in segs] == [
        ("c1", 0, 1000), ("c2", 1000, 1667), ("c3", 1667, 2867)]
    assert segs[1]["source_ms"] == 1000 and segs[1]["speed"] == 1.5
    assert trans == [{"clip_id": "c2", "kind": "fade", "duration_ms": 300}]

    reg = get_registry()
    m = reg.get("renderer").manifest
    assert "export_timeline" in m.tools and "timeline_export_valid" in {g.name for g in m.gates}
    assert m.version == "0.4.0" and m.skill_version == 4
    belt = ToolBelt("renderer", m.tools, p)
    r = belt.call("export_timeline", render_id="render_tl")
    assert r["provider"] == PROVIDER and r["error"] == ""
    assert r["render_id"] == "render_tl" and r["project_id"] == p.id and r["plan_revision"] == plan.revision
    assert (r["fps"], r["width"], r["height"]) == (30, 320, 180)
    assert r["duration_ms"] == 2867 and r["segments"] == segs and r["transitions_flattened"] == trans
    assert r["omitted"] == OMITTED and r["report_path"] == "reports/timeline_render_tl.json"
    assert sorted(r["formats"]) == sorted(FORMATS)
    for fmt in FORMATS:
        f = r["formats"][fmt]
        assert f["path"] == f"renders/preview/render_tl.{fmt}"
        assert f["sha256"] == sha256_file(p.resolve(f["path"]))
    assert json.loads(p.resolve(r["report_path"]).read_text(encoding="utf-8")) == r
    assert export_timeline(p, manifest) == r  # deterministic and idempotent

    edl_path = p.resolve(r["formats"]["edl"]["path"])
    edl = parse_edl(edl_path.read_text(encoding="utf-8"), 30)
    assert edl == [
        {"event": 1, "code": "C", "src_in": 0, "src_out": 30, "rec_in": 0, "rec_out": 30},
        {"event": 2, "code": "C", "src_in": 30, "src_out": 60, "rec_in": 30, "rec_out": 50},
        {"event": 3, "code": "C", "src_in": 60, "src_out": 96, "rec_in": 50, "rec_out": 86},
    ]
    assert frames_for_ms(1667, 30) == 50 and frames_for_ms(2867, 30) == 86
    assert "* FROM CLIP NAME: c2" in edl_path.read_text(encoding="utf-8")

    fcp = parse_fcpxml(p.resolve(r["formats"]["fcpxml"]["path"]).read_text(encoding="utf-8"))
    assert fcp["duration_ms"] == 2867 and len(fcp["clips"]) == 3
    assert [(c["offset_ms"], c["start_ms"], c["duration_ms"], c["source_ms"]) for c in fcp["clips"]] == [
        (0, 0, 1000, None), (1000, 1000, 667, 1000), (1667, 2000, 1200, None)]
    fcptext = p.resolve(r["formats"]["fcpxml"]["path"]).read_text(encoding="utf-8")
    assert "Test &lt;Cut&gt; &amp; Title" in fcptext and 'frameDuration="1/30s"' in fcptext

    otio_doc = json.loads(p.resolve(r["formats"]["otio"]["path"]).read_text(encoding="utf-8"))
    assert otio_doc["OTIO_SCHEMA"] == "Timeline.1"
    assert otio_doc["metadata"]["cutcraft"] == {"project_id": p.id, "revision": plan.revision, "fps": 30, "duration_ms": 2867}
    otio = parse_otio(otio_doc)
    assert [(o["clip_id"], o["start_ms"], o["duration_ms"], o["speed"], o["tl_start_ms"], o["tl_end_ms"]) for o in otio] == [
        ("c1", 0, 1000, 1.0, 0, 1000), ("c2", 1000, 1000, 1.5, 1000, 1667), ("c3", 2000, 1200, 1.0, 1667, 2867)]

    with pytest.raises(OpError):
        belt.call("export_timeline", render_id="unknown")
    with pytest.raises(ToolBeltViolation):
        ToolBelt("story_editor", ["plan_story"], p).call("export_timeline", render_id="render_tl")


def test_timeline_export_degrades_honestly_on_missing_or_bad_plans(tmp_path):
    p = Workspace(tmp_path / "ws").create("empty")
    rid = "render_e"
    manifest = {"render_id": rid, "kind": "preview", "path": f"renders/preview/{rid}.mp4", "created": 1.0, "expected_ms": 0}
    atomic_write_json(p.resolve(f"renders/preview/{rid}.json"), manifest)
    r = export_timeline(p, manifest)
    assert r["provider"] == "none" and "no edit plan" in r["error"]
    assert r["segments"] == [] and r["duration_ms"] == 0
    assert not any(p.resolve(f["path"]).exists() for f in r["formats"].values())
    assert json.loads(p.resolve(r["report_path"]).read_text(encoding="utf-8")) == r

    plan = p.commit_plan(EditPlan(project_id=p.id, clips=[]), "empty", "user")
    r = export_timeline(p, manifest)
    assert r["provider"] == "none" and "timeline is empty" in r["error"]
    assert not any(p.resolve(f["path"]).exists() for f in r["formats"].values())

    bad = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id="missing_asset", src_in_ms=0, src_out_ms=1000)])
    plan = p.commit_plan(bad, "bad", "user")
    r = export_timeline(p, manifest)
    assert r["provider"] == "none" and "unknown asset missing_asset" in r["error"]
    assert r["segments"] == [] and not any(p.resolve(f["path"]).exists() for f in r["formats"].values())


def _gate(project, exp, manifest, plan):
    out = type("O", (), {"data": {"manifest": manifest, "timeline_export": exp}})()
    return GATES["timeline_export_valid"](GateContext(project=project, task={}, plan_before=plan, plan_after=plan,
                                                      output=out, rules={}, assets={}, transcripts={}))


def test_timeline_export_gate_skips_passes_and_catches_seeded_defects(tmp_path):
    p, plan, manifest = _setup(tmp_path)

    def fresh():
        return export_timeline(p, manifest)

    def saved(exp):
        atomic_write_json(p.resolve(exp["report_path"]), exp)
        return exp

    assert _gate(p, None, manifest, plan).status == "skipped"
    assert _gate(p, {}, manifest, plan).status == "skipped"
    none_exp = {**fresh(), "provider": "none", "segments": [], "duration_ms": 0, "error": "no plan"}
    saved(none_exp)
    assert _gate(p, none_exp, manifest, plan).status == "skipped"
    assert saved({**none_exp, "error": ""}) and _gate(p, {**none_exp, "error": ""}, manifest, plan).status == "failed"
    segs_back = copy.deepcopy(fresh())
    assert _gate(p, saved({**segs_back, "provider": "none", "error": "boom"}), manifest, plan).status == "failed"
    good = fresh()
    assert _gate(p, good, manifest, plan).status == "passed"

    def check(mutate, *, mutate_report=True):
        e = copy.deepcopy(fresh())
        mutate(e)
        if mutate_report:
            saved(e)
        return _gate(p, e, manifest, plan).status

    assert check(lambda e: e.update(provider="other")) == "failed"
    assert check(lambda e: e.update(error="boom")) == "failed"
    assert check(lambda e: e.update(render_id="other")) == "failed"
    assert check(lambda e: e.update(plan_revision=99)) == "failed"
    assert check(lambda e: e.update(project_id="other")) == "failed"
    assert check(lambda e: e.update(fps=25)) == "failed"
    assert check(lambda e: e.update(width=640)) == "failed"
    assert check(lambda e: e.update(height=360)) == "failed"
    assert check(lambda e: e.update(duration_ms=9999)) == "failed"
    assert check(lambda e: e["segments"][1].update(tl_end_ms=1500)) == "failed"
    assert check(lambda e: e["segments"][0].update(src_out_ms=999)) == "failed"
    assert check(lambda e: e["transitions_flattened"][0].update(duration_ms=200)) == "failed"
    assert check(lambda e: e["transitions_flattened"].clear()) == "failed"
    assert check(lambda e: e["omitted"].remove("captions")) == "failed"
    assert check(lambda e: e["formats"]["edl"].update(path="renders/preview/other.edl")) == "failed"
    assert check(lambda e: e["formats"]["edl"].update(sha256="0" * 64)) == "failed"
    e = fresh()
    atomic_write_json(p.resolve(e["report_path"]), {**e, "duration_ms": 0})  # cached report differs from run data
    assert _gate(p, e, manifest, plan).status == "failed"

    # malformed/unparseable formats with matching hashes and report
    def tamper(fmt, edit):
        e = fresh()
        path = p.resolve(e["formats"][fmt]["path"])
        path.write_text(edit(path.read_text(encoding="utf-8")), encoding="utf-8")
        e["formats"][fmt]["sha256"] = sha256_file(path)
        saved(e)
        return _gate(p, e, manifest, plan).status

    def bad_edl(text):
        return text.replace("00:00:00:00 00:00:01:00 00:00:00:00 00:00:01:00", "00:00:00:01 00:00:01:00 00:00:00:00 00:00:01:00", 1)

    assert tamper("edl", bad_edl) == "failed"
    assert tamper("edl", lambda t: t.replace("001", "abc", 1) + "\n") == "failed"  # event dropped by parser
    assert tamper("fcpxml", lambda t: t.replace('offset="0s"', 'offset="1s"', 1)) == "failed"
    assert tamper("fcpxml", lambda t: t.replace("</fcpxml>", "</broken>", 1)) == "failed"
    assert tamper("otio", lambda t: t.replace('"time_scalar": 1.5', '"time_scalar": 1.0', 1)) == "failed"
    assert tamper("otio", lambda t: t.replace('"OTIO_SCHEMA": "Timeline.1"', '"OTIO_SCHEMA": "Other.1"', 1)) == "failed"

    # hard-coded literal checks on the helpers
    assert build_edl  # imported
    with pytest.raises(ValueError):
        parse_otio({})
    with pytest.raises(ValueError):
        parse_fcpxml("<not-fcpxml/>")

    # missing files / report
    e = fresh()
    p.resolve(e["formats"]["otio"]["path"]).unlink()
    assert _gate(p, e, manifest, plan).status == "failed"
    fresh()
    e = fresh()
    p.resolve("reports/timeline_render_tl.json").unlink()
    assert _gate(p, e, manifest, plan).status == "failed"
    # plan revision stale relative to the render manifest
    fresh()
    e = fresh()
    assert _gate(p, e, {**manifest, "plan_revision": 0}, plan).status == "failed"

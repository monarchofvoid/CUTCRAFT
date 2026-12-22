"""Phase 3 graphics: brand-kit titles/lower thirds, zone-aware placement, gates and an ASS render."""
import threading
import time

import pytest

from cutcraft import demo
from cutcraft.agents.base import AgentContext
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.graphics_designer import gates as _graphics_gates  # noqa: F401  (registers the gates)
from cutcraft.agents.graphics_designer.impl import GraphicsDesigner
from cutcraft.agents.registry import get_registry
from cutcraft.core.migrations import migrate_plan
from cutcraft.core.ops import OpContext, OpError, execute
from cutcraft.core.schemas import BrandKit, Clip, EditPlan, FaceBox, FaceTrack, MediaAsset, Overlay, ShotColour, SCHEMA_VERSION
from cutcraft.core.store import Workspace
from cutcraft.intent.revision import classify
from cutcraft.media import ingest
from cutcraft.media.colour import contrast_ratio, hex_rgb
from cutcraft.orchestrator.impact import agents_for
from cutcraft.render.captions_ass import build_ass
from cutcraft.render.ffmpeg_renderer import render
from cutcraft.tools.registry import ToolBelt

RULES = get_registry().get("graphics_designer").rules
BRAND = BrandKit(name="CutCraft", font="Arial", primary="#FFFFFF", secondary="#FFD400", title_size=96, lower_third_size=60)


def _asset():
    return MediaAsset(asset_id="a", relative_path="x.mp4", original_filename="x.mp4", sha256="0" * 64, width=1280, height=720, duration_ms=4000, has_audio=False)


def _plan():
    return EditPlan(project_id="p", clips=[Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=4000)])


class GraphicsProject:
    """Minimal project: brand kit, subject boxes at one height, measured shot colour."""

    def __init__(self, face_y=None, rgb=(0.2, 0.2, 0.2)):
        self.kit = BRAND
        self.boxes = [] if face_y is None else [FaceTrack(track_id="t", asset_id="a", boxes=[FaceBox(t_ms=400, x=0.5, y=face_y, w=0.2, h=0.2)])]
        self.shots = [ShotColour(shot_id="s", asset_id="a", start_ms=0, end_ms=4000, r=rgb[0], g=rgb[1], b=rgb[2],
                                 luma=0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2], saturation=0.2)]

    def brand(self):
        return self.kit

    def load_faces(self, asset_id):
        return ("yunet" if self.boxes else "none"), self.boxes

    def load_colour(self, asset_id):
        return "rgb_frames", self.shots


def _ctx(plan, project, toolbelt=None, task=None):
    return AgentContext(project=project, run_id="r", task=task or {}, plan=plan, blackboard={}, toolbelt=toolbelt, rules=RULES, skill="",
                        settings=None, provider=None, attempt=1, feedback=[], use_fallback=False, cancel=threading.Event(),
                        deadline=time.time() + 30, emit=lambda *_a: None)


def _apply(plan, out):
    ctx = OpContext(assets={"a": _asset()}, transcripts={}, actor="ai")
    for op in out.ops:
        plan, _msg, _w = execute(plan, op["tool"], op["params"], ctx)
    return plan


def _gate(name, before, after, project):
    return GATES[name](GateContext(project=project, task={}, plan_before=before, plan_after=after, output=None, rules=RULES))


def _directive(text="5 pricing mistakes", kind="title", **params):
    return {"objective": {"directives": [{"change_type": "graphics.text", "params": {"text": text, "kind": kind, **params}}]}}


# ------------------------------------------------------------------------------------------------ schema + ops
def test_schema_1_4_overlays_migrate_to_1_5_with_defaults():
    d = _plan().model_dump()
    d["schema_version"] = "1.4"
    d["overlays"] = [{"id": "ov1", "kind": "lower_third", "text": "hello", "start_ms": 0, "end_ms": 2000}]
    out, changed = migrate_plan(d)
    assert changed and out["schema_version"] == SCHEMA_VERSION
    o = EditPlan.model_validate(out).overlays[0]
    assert (o.position, o.size, o.color, o.font, o.animation) == ("bottom", 0, None, None, "fade")


def test_add_and_update_overlay_carry_style_and_bounds():
    plan = _plan()
    ctx = OpContext(assets={"a": _asset()}, transcripts={}, actor="ai")
    plan, _msg, _w = execute(plan, "add_overlay", {"text": "hello", "kind": "lower_third", "start_ms": 100, "duration_ms": 1500,
                                                   "size": 60, "color": "#FFD400", "font": "Arial", "animation": "pop"}, ctx)
    o = plan.overlays[0]
    assert (o.position, o.size, o.color, o.font, o.animation) == ("bottom", 60, "#FFD400", "Arial", "pop")
    plan, _msg, _w = execute(plan, "update_overlay", {"overlay_id": o.id, "size": 72, "position": "center"}, ctx)
    assert plan.overlays[0].size == 72 and plan.overlays[0].position == "center"
    with pytest.raises(OpError):
        execute(plan, "update_overlay", {"overlay_id": o.id, "color": "yellow"}, ctx)


# ------------------------------------------------------------------------------------------------ agent + gates
def test_agent_places_a_branded_lower_third_and_every_gate_passes():
    project, plan = GraphicsProject(face_y=0.45), _plan()
    belt = ToolBelt("graphics_designer", ["get_brand"], project)
    out = GraphicsDesigner().run(_ctx(plan, project, belt, task=_directive("Pricing without fear", "lower_third")))
    assert out.ops and out.ops[0]["tool"] == "add_overlay"
    graded = _apply(plan, out)
    o = graded.overlays[0]
    assert o.font == BRAND.font and o.size == BRAND.lower_third_size
    assert o.position == "bottom"  # caption zone is bottom: the lower third's zone sits above it
    assert o.end_ms - o.start_ms >= RULES["min_dwell_ms"]
    for name in ("text_size_legible", "min_dwell_ms", "no_collision", "contrast_ok", "brand_conformance"):
        result = _gate(name, plan, graded, project)
        assert result.status in ("passed", "skipped"), (name, result)


def test_agent_keeps_a_title_clear_of_a_high_face_and_top_captions():
    project, plan = GraphicsProject(face_y=0.30), _plan()
    plan.captions.position = "top"
    out = GraphicsDesigner().run(_ctx(plan, project, task=_directive()))
    graded = _apply(plan, out)
    assert graded.overlays and graded.overlays[0].position != "top"
    assert _gate("no_collision", plan, graded, project).status == "passed"


def test_agent_falls_back_to_the_project_title_and_skips_without_any_text():
    project, plan = GraphicsProject(), _plan()
    plan.title = "My first short"
    out = GraphicsDesigner().run(_ctx(plan, project, task={"objective": {"directives": [{"change_type": "graphics.text", "params": {}}]}}))
    assert _apply(plan, out).overlays[0].text == "My first short"
    out = GraphicsDesigner().run(_ctx(_plan(), project, task={"objective": {"directives": [{"change_type": "graphics.text", "params": {}}]}}))
    assert out.ops == [] and out.warnings


def test_gates_flag_a_collision_small_text_short_dwell_and_off_brand_style():
    project, plan = GraphicsProject(face_y=0.45), _plan()
    after = plan.model_copy(update={"overlays": [
        Overlay(id="ov1", kind="title", text="hello", start_ms=300, end_ms=600, position="center", size=24, font="Comic Sans", color="#123456")]})
    assert _gate("no_collision", plan, after, project).status == "failed"  # over the subject
    assert _gate("min_dwell_ms", plan, after, project).status == "failed"
    assert _gate("text_size_legible", plan, after, project).status == "failed"
    assert _gate("brand_conformance", plan, after, project).status == "failed"

    plan.captions.position = "center"
    clear = plan.model_copy(update={"overlays": [Overlay(id="ov1", kind="title", text="hello", start_ms=300, end_ms=2000, position="center", size=96)]})
    assert _gate("no_collision", plan, clear, GraphicsProject()).status == "failed"  # center captions own the center zone


def test_contrast_gate_sees_a_white_title_on_a_bright_shot():
    project = GraphicsProject(rgb=(0.95, 0.95, 0.95))
    plan = _plan()
    after = plan.model_copy(update={"overlays": [Overlay(id="ov1", kind="title", text="hello", start_ms=300, end_ms=2000, position="top", size=96, color="#FFFFFF")]})
    assert contrast_ratio(hex_rgb("#FFFFFF"), (0.95, 0.95, 0.95)) < RULES["contrast_min"]
    assert _gate("contrast_ok", plan, after, project).status == "failed"
    dark = plan.model_copy(update={"overlays": [Overlay(id="ov1", kind="title", text="hello", start_ms=300, end_ms=2000, position="top", size=96, color="#FFFFFF")]})
    assert _gate("contrast_ok", plan, dark, GraphicsProject(rgb=(0.1, 0.1, 0.1))).status == "passed"


# ------------------------------------------------------------------------------------------------ intent + scheduling
def test_revision_parses_titles_lower_thirds_and_still_reports_logos_as_unsupported():
    d, _u = classify("add a title card saying '5 pricing mistakes' at the start")
    assert [x.change_type for x in d] == ["graphics.text"]
    assert d[0].params["text"] == "5 pricing mistakes" and d[0].params["at"] == "start"
    d, _u = classify("put a lower third at the bottom with my name")
    assert d[0].params["kind"] == "lower_third" and d[0].params["position"] == "bottom"
    d, u = classify("add my logo")
    assert d == [] and {x.kind for x in u} == {"graphics_extra"}


def test_graphics_is_scheduled_ahead_of_the_renderer():
    assert agents_for(["graphics.text"]) == ["graphics_designer", "renderer", "qa"]


# ------------------------------------------------------------------------------------------------ render
def test_overlay_is_written_into_the_ass_file_with_its_style():
    plan = _plan()
    plan.captions.enabled = False
    plan.overlays = [Overlay(id="ov1", kind="title", text="Hello world", start_ms=300, end_ms=2000, position="top", size=96,
                             color="#FFD400", font="Arial", animation="pop", animation_ms=300)]
    ass = build_ass(plan, {}, 540, 960)
    assert ass and "\\pos(270,96)" in ass and "\\fs48" in ass and "\\c&H0000D4FF" in ass and "\\fscx80" in ass


def test_a_plan_with_an_overlay_renders(tmp_path):
    src = demo.make_sample(tmp_path / "src", slot_s=1, name="short.mp4")
    p = Workspace(tmp_path / "ws").create("graphics")
    a = ingest.ingest_file(p, src, src.name, move=False)
    plan = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=2000)])
    plan.captions.enabled = False
    plan.overlays = [Overlay(id="ov1", kind="lower_third", text="CutCraft", start_ms=300, end_ms=1800, position="bottom", size=60)]
    m = render(p, plan, "preview")
    assert p.resolve(m["path"]).exists() and m["expected_ms"] == 2000

def test_qa_graphics_check_flags_a_collision_and_passes_a_clear_overlay():
    from cutcraft.qa.requirements import CHECKS, CheckContext

    def qa(pos):
        plan = _plan().model_copy(update={"overlays": [Overlay(id="ov1", kind="title", text="Hello", start_ms=300, end_ms=1200, position=pos)]})
        return CHECKS["graphics_safe_zones"](CheckContext(project=GraphicsProject(face_y=0.45), plan=plan, manifest={}, qc={}, probe={}, transcripts={}), {})

    assert qa("center").status == "failed"   # over the subject
    assert qa("top").status == "passed"


# ------------------------------------------------------------------------------------------------ R5.3 template system
def test_all_template_kinds_have_defaults():
    from cutcraft.agents.graphics_designer.impl import TEMPLATES
    for kind in ("title", "lower_third", "callout", "progress_bar", "logo", "sticker", "end_card"):
        assert kind in TEMPLATES, f"missing template {kind}"
        t = TEMPLATES[kind]
        assert "kind" in t and "size" in t and "position" in t and "duration_ms" in t and "animation" in t


def test_agent_places_template_graphics_at_brand_defaults():
    project, plan = GraphicsProject(face_y=0.45), _plan()
    belt = ToolBelt("graphics_designer", ["get_brand"], project)
    task = {"objective": {"directives": [{"change_type": "graphics.text",
                                          "params": {"text": "Pricing without fear", "kind": "callout"}}]}}
    out = GraphicsDesigner().run(_ctx(plan, project, belt, task=task))
    assert out.ops and out.ops[0]["tool"] == "add_overlay"
    assert out.ops[0]["params"]["kind"] == "callout"
    assert out.ops[0]["params"]["size"] == 64  # template default
    graded = _apply(plan, out)
    o = graded.overlays[0]
    assert o.kind == "callout"
    assert o.font == BRAND.font
    for name in ("text_size_legible", "min_dwell_ms", "no_collision", "contrast_ok", "brand_conformance",
                 "safe_zones_all_aspects"):
        result = _gate(name, plan, graded, project)
        assert result.status in ("passed", "skipped"), (name, result)


def test_safe_zones_all_aspects_gate_flags_collision_and_passes_clear():
    from cutcraft.agents.graphics_designer.gates import safe_zones_all_aspects
    from cutcraft.agents.gates import GateContext

    project = GraphicsProject(face_y=0.45)

    # center caption zone at all aspect ratios overlaps center overlays
    plan = _plan()
    plan.captions.position = "center"
    after = plan.model_copy(update={"overlays": [Overlay(id="ov1", kind="title", text="Hello",
                                                        start_ms=300, end_ms=2000, position="center", size=96)]})
    ctx = GateContext(project=project, task={}, plan_before=_plan(), plan_after=after, output=None, rules=RULES)
    assert safe_zones_all_aspects(ctx).status == "failed"

    # top overlays are clear at all aspect ratios
    plan2 = _plan()
    plan2.captions.position = "bottom"
    after2 = plan2.model_copy(update={"overlays": [Overlay(id="ov1", kind="title", text="Hello",
                                                          start_ms=300, end_ms=2000, position="top", size=96)]})
    ctx2 = GateContext(project=project, task={}, plan_before=plan2, plan_after=after2, output=None, rules=RULES)
    assert safe_zones_all_aspects(ctx2).status == "passed"


def test_template_contrast_at_3_aspect_ratios():
    from cutcraft.agents.graphics_designer.gates import contrast_ok
    from cutcraft.agents.gates import GateContext

    # bright text on bright shot fails at all aspect ratios
    plan = _plan()
    after = plan.model_copy(update={"overlays": [Overlay(id="ov1", kind="title", text="Hello",
                                                        start_ms=300, end_ms=2000, position="top", size=96,
                                                        color="#FFFFFF")]})
    ctx = GateContext(project=GraphicsProject(rgb=(0.95, 0.95, 0.95)), task={}, plan_before=_plan(),
                      plan_after=after, output=None, rules=RULES)
    assert contrast_ok(ctx).status == "failed"

    # bright text on dark shot passes at all aspect ratios
    plan2 = _plan()
    after2 = plan2.model_copy(update={"overlays": [Overlay(id="ov1", kind="title", text="Hello",
                                                          start_ms=300, end_ms=2000, position="top", size=96,
                                                          color="#FFFFFF")]})
    ctx2 = GateContext(project=GraphicsProject(rgb=(0.1, 0.1, 0.1)), task={}, plan_before=plan2,
                       plan_after=after2, output=None, rules=RULES)
    assert contrast_ok(ctx2).status == "passed"

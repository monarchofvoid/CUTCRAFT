"""Phase 3 colour: measurement -> conservative correction + look -> gates -> a graded render."""
import threading
import time

import pytest

from cutcraft import demo
from cutcraft.agents.base import AgentContext
from cutcraft.agents.colorist import gates as _colour_gates  # noqa: F401  (registers the gates)
from cutcraft.agents.colorist.impl import Colorist, auto_correct
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.core.migrations import migrate_plan
from cutcraft.core.ops import OpContext, OpError, execute
from cutcraft.core.schemas import Clip, ColorSpec, EditPlan, ShotColour, SCHEMA_VERSION
from cutcraft.core.store import Workspace
from cutcraft.media import ingest
from cutcraft.media.colour import apply_rgb, delta_e, effective
from cutcraft.orchestrator.impact import agents_for
from cutcraft.orchestrator.master import load_template
from cutcraft.render.ffmpeg_renderer import SPECS, build_graph, render
from cutcraft.tools.registry import ToolBelt

RULES = get_registry().get("colorist").rules


def _plan(asset_id="a", color=None, src_out=4000):
    return EditPlan(project_id="p", clips=[Clip(id="c1", asset_id=asset_id, src_in_ms=0, src_out_ms=src_out, color=color or ColorSpec())])


def _asset(asset_id="a"):
    from cutcraft.core.schemas import MediaAsset
    return MediaAsset(asset_id=asset_id, relative_path="x.mp4", original_filename="x.mp4", sha256="0" * 64, width=1280, height=720, duration_ms=4000, has_audio=False)


def _ctx(plan, project, toolbelt=None, task=None, rules=RULES):
    return AgentContext(project=project, run_id="r", task=task or {}, plan=plan, blackboard={}, toolbelt=toolbelt, rules=rules, skill="",
                        settings=None, provider=None, attempt=1, feedback=[], use_fallback=False, cancel=threading.Event(),
                        deadline=time.time() + 60, emit=lambda *_a: None)


def _gate(name, before, after, project, rules=RULES):
    return GATES[name](GateContext(project=project, task={}, plan_before=before, plan_after=after, output=None, rules=rules))


class ColourProject:
    """Minimal project: only what the colour model and the gates read."""

    def __init__(self, shots):
        self.shots = shots

    def load_colour(self, asset_id):
        return "rgb_frames", self.shots


def _shot(asset_id, start, end, rgb, skin=None):
    return ShotColour(shot_id=f"s{start}", asset_id=asset_id, start_ms=start, end_ms=end, r=rgb[0], g=rgb[1], b=rgb[2],
                      luma=0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2], saturation=0.3,
                      skin_r=None if skin is None else skin[0], skin_g=None if skin is None else skin[1], skin_b=None if skin is None else skin[2])


# ------------------------------------------------------------------------------------------------ model + op
def test_schema_1_3_plan_migrates_with_a_default_grade():
    d = EditPlan(project_id="p", clips=[Clip(id="c", asset_id="a", src_in_ms=0, src_out_ms=3000)]).model_dump()
    d["schema_version"] = "1.3"
    d["clips"][0].pop("color")
    out, changed = migrate_plan(d)
    assert changed and out["schema_version"] == SCHEMA_VERSION
    assert EditPlan.model_validate(out).clips[0].color == ColorSpec()


def test_set_color_updates_only_the_given_fields_and_bounds_the_rest():
    plan = _plan()
    ctx = OpContext(assets={"a": _asset()}, transcripts={}, actor="ai")
    graded, _msg, _w = execute(plan, "set_color", {"clip_id": "c1", "temperature": 0.2, "look": "warm"}, ctx)
    assert graded.clips[0].color.temperature == 0.2 and graded.clips[0].color.look == "warm"
    assert graded.clips[0].color.exposure == 0.0 and graded.clips[0].color.contrast == 1.0
    with pytest.raises(OpError):
        execute(plan, "set_color", {"clip_id": "c1", "temperature": 9.0}, ctx)
    with pytest.raises(OpError):
        execute(plan, "set_color", {"clip_id": "c1", "look": "sepia"}, ctx)


# ------------------------------------------------------------------------------------------------ model maths
def test_auto_correct_lifts_a_dark_blue_cast_and_leaves_a_neutral_shot():
    upd = auto_correct((0.30, 0.34, 0.55), 0.35, 0.20, RULES)
    assert upd["exposure"] > 0 and upd["temperature"] > 0  # lift it, and warm the blue cast back toward neutral
    assert effective(ColorSpec(**upd))[0] <= RULES["max_brightness_step"] + 1e-9
    assert auto_correct((0.50, 0.50, 0.50), 0.50, 0.30, RULES) == {}


def test_a_warm_look_moves_red_up_and_blue_down_and_delta_e_sees_it():
    cool = (0.50, 0.50, 0.50)
    warm = apply_rgb(cool, ColorSpec(look="warm", intensity=1.0))
    assert warm[0] > cool[0] and warm[2] < cool[2]
    assert delta_e(cool, cool) == 0.0
    assert delta_e(cool, warm) > 2.0


# ------------------------------------------------------------------------------------------------ agent + gates
def test_agent_applies_the_requested_look_and_the_gates_pass(env):
    project, asset = env["project"], env["asset"]
    plan = _plan(asset.asset_id, src_out=asset.duration_ms)
    belt = ToolBelt("colorist", ["measure_colour", "get_colour", "color_scopes"], project)
    task = {"objective": {"directives": [{"change_type": "color.look", "params": {"look": "warm"}}]}}
    out = Colorist().run(_ctx(plan, project, belt, task=task))
    assert out.ops and all(op["tool"] == "set_color" for op in out.ops)

    ctx = OpContext(assets={asset.asset_id: asset}, transcripts={}, actor="ai")
    graded = plan
    for op in out.ops:
        graded, _msg, _w = execute(graded, op["tool"], op["params"], ctx)
    assert graded.clips[0].color.look == "warm"
    assert graded.clips[0].color.intensity == RULES["look_intensity"]

    for name in ("color_scopes_valid", "shots_matched", "skin_tone_in_range", "exposure_in_range", "product_color_preserved", "legal_range_ok"):
        result = _gate(name, plan, graded, project)
        assert result.status in ("passed", "skipped"), (name, result)


def test_agent_applies_a_lut_directive_and_the_gate_passes(env, tmp_path):
    project, asset = env["project"], env["asset"]
    # write a small invert LUT into the project's assets
    lut_path = project.root / "assets/luts/invert.cube"
    lut_path.parent.mkdir(parents=True, exist_ok=True)
    size = 2
    vals = [[1.0 - r / (size - 1), 1.0 - g / (size - 1), 1.0 - b / (size - 1)]
            for r in range(size) for g in range(size) for b in range(size)]
    lines = [f"LUT_3D_SIZE {size}"] + [" ".join(f"{x:.6f}" for x in v) for v in vals]
    lut_path.write_text("\n".join(lines), encoding="utf-8")

    plan = _plan(asset.asset_id, src_out=asset.duration_ms)
    belt = ToolBelt("colorist", ["measure_colour", "get_colour", "color_scopes"], project)
    task = {"objective": {"directives": [{"change_type": "color.correct",
                                          "params": {"lut": str(lut_path.relative_to(project.root)),
                                                     "lut_intensity": 0.5}}]}}
    out = Colorist().run(_ctx(plan, project, belt, task=task))
    assert out.ops and all(op["tool"] == "set_color" for op in out.ops)
    assert out.ops[0]["params"].get("lut") == str(lut_path.relative_to(project.root))
    assert out.ops[0]["params"].get("lut_intensity") == 0.5

    ctx = OpContext(assets={asset.asset_id: asset}, transcripts={}, actor="ai")
    graded = plan
    for op in out.ops:
        graded, _msg, _w = execute(graded, op["tool"], op["params"], ctx)
    assert graded.clips[0].color.lut == str(lut_path.relative_to(project.root))
    assert graded.clips[0].color.lut_intensity == 0.5

    result = _gate("legal_range_ok", plan, graded, project)
    assert result.status in ("passed", "skipped"), (result.status, result.detail)


def test_gates_flag_a_crushed_exposure_and_unnatural_skin():
    shots = [_shot("a", 0, 2000, (0.05, 0.05, 0.05)), _shot("a", 2000, 4000, (0.30, 0.50, 0.80), skin=(0.30, 0.50, 0.80))]
    plan = _plan()
    plan.clips = [Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=2000), Clip(id="c2", asset_id="a", src_in_ms=2000, src_out_ms=4000)]
    project = ColourProject(shots)
    assert _gate("exposure_in_range", plan, plan, project).status == "failed"
    assert _gate("skin_tone_in_range", plan, plan, project).status == "failed"


def test_effective_grade_stays_inside_the_legal_band_even_for_the_strongest_look():
    b, c, s, t = effective(ColorSpec(exposure=-0.5, contrast=1.8, saturation=2.0, look="moody", intensity=1.0))
    assert -0.3 <= b <= 0.3 and 0.5 <= c <= 1.8 and 0.0 <= s <= 2.0 and -1.0 <= t <= 1.0
    assert _gate("legal_range_ok", _plan(), _plan(), ColourProject([])).status == "passed"


# ------------------------------------------------------------------------------------------------ scheduling + render
def test_colour_changes_are_scheduled_and_the_template_grades():
    assert agents_for(["color.look"]) == ["colorist", "renderer", "qa"]
    assert agents_for(["color.correct", "color.match"]) == ["colorist", "renderer", "qa"]
    assert "colorist" in [t["agent"] for t in load_template("shorts_talking_head")["tasks"]]


def test_a_graded_render_really_moves_the_luma(tmp_path, env):
    from cutcraft.media.ffmpeg import ffmpeg

    src = tmp_path / "grey.mp4"
    ffmpeg(["-y", "-f", "lavfi", "-i", "color=0x808080:s=640x720:r=30:d=2", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)])
    p = Workspace(tmp_path / "ws").create("colour")
    a = ingest.ingest_file(p, src, src.name, move=False)
    plan = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=2000,
                                                color=ColorSpec(exposure=0.2, look="clean", intensity=0.5))])
    plan.captions.enabled = False
    graph = build_graph(p, plan, SPECS["preview"], 540, 960, None)[1]
    assert "eq=" in graph
    out = p.resolve(render(p, plan, "preview")["path"])
    r = ffmpeg(["-ss", "1", "-i", str(out), "-frames:v", "1", "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG", "-f", "null", "-"])
    luma = float(r.stderr.rsplit("YAVG=", 1)[1].split()[0])
    assert luma > 150  # grey (~128) with +0.2 brightness is clearly brighter

def test_product_colour_gate_checks_a_declared_reference():
    plan = _plan(color=ColorSpec())
    strong = _plan(color=ColorSpec(temperature=1.0, saturation=2.0))
    task = {"objective": {"directives": [{"change_type": "color.look", "params": {"product_rgb": [0.8, 0.2, 0.15]}}]}}

    def gate(after, t):
        return GATES["product_color_preserved"](GateContext(project=ColourProject([]), task=t, plan_before=plan,
                                                            plan_after=after, output=None, rules=RULES))

    assert gate(plan, {}).status == "skipped"      # no reference given
    assert gate(plan, task).status == "passed"     # an ungraded clip keeps the swatch
    assert gate(strong, task).status == "failed"   # a heavy grade moves it past the tolerance


def test_regression_rights_cover_the_new_change_types():
    from cutcraft.qa.regression import rights_for

    assert rights_for({"color.look"}) == {"clips"}
    assert rights_for({"motion.ramp"}) == {"clips"}
    assert rights_for({"graphics.text"}) == {"overlays"}
    assert rights_for({"audio.cleanup"}) == {"clips"}
    assert rights_for({"audio.sfx", "audio.beat_sync"}) == {"sounds", "audio"}
    assert rights_for({"audio.music"}) == {"audio"}
    assert rights_for({"audio.loudness_correct"}) == {"audio"}


def test_qa_checks_measure_shot_match_and_exposure_band():
    from cutcraft.qa.requirements import CHECKS, CheckContext

    project = ColourProject([_shot("a", 0, 4000, (0.6, 0.4, 0.3))])
    graded = ColorSpec(temperature=1.0, saturation=2.0)
    plan = EditPlan(project_id="p", clips=[Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=2000),
                                           Clip(id="c2", asset_id="a", src_in_ms=2000, src_out_ms=4000, color=graded)])
    c = CheckContext(project=project, plan=plan, manifest={}, qc={}, probe={}, transcripts={})
    assert CHECKS["colour_shot_match"](c, {}).status == "failed"   # wildly different grades on adjacent shots
    assert CHECKS["colour_in_range"](c, {}).status == "passed"
    plain = plan.model_copy(update={"clips": [plan.clips[0], plan.clips[1].model_copy(update={"color": ColorSpec()})]})
    assert CHECKS["colour_shot_match"](CheckContext(project=project, plan=plain, manifest={}, qc={}, probe={}, transcripts={}), {}).status == "passed"
    dark = ColourProject([_shot("a", 0, 4000, (0.3, 0.2, 0.15))])
    crushed = plan.model_copy(update={"clips": [Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=4000, color=ColorSpec(exposure=-0.3))]})
    assert CHECKS["colour_in_range"](CheckContext(project=dark, plan=crushed, manifest={}, qc={}, probe={}, transcripts={}), {}).status == "failed"

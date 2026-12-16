"""Phase 3 motion: speed changes and stepped speed ramps through the op registry, with measured timing."""
import threading
import time

import pytest

from cutcraft import demo
from cutcraft.agents.base import AgentContext
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.motion_editor import gates as _motion_gates  # noqa: F401  (registers the gates)
from cutcraft.agents.motion_editor.impl import MotionEditor
from cutcraft.agents.registry import get_registry
from cutcraft.core.ops import OpContext, OpError, execute
from cutcraft.core.schemas import Clip, EditPlan, MediaAsset
from cutcraft.core.store import Workspace
from cutcraft.core.timebase import clip_length_ms, plan_duration_ms
from cutcraft.intent.revision import classify
from cutcraft.media import ingest
from cutcraft.orchestrator.impact import agents_for
from cutcraft.orchestrator.master import load_template
from cutcraft.render.ffmpeg_renderer import render

RULES = get_registry().get("motion_editor").rules


def _asset(duration=4000):
    return MediaAsset(asset_id="a", relative_path="x.mp4", original_filename="x.mp4", sha256="0" * 64, width=1280, height=720, duration_ms=duration, has_audio=False)


def _plan(src_out=4000):
    return EditPlan(project_id="p", clips=[Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=src_out)])


def _ctx(plan, task=None, rules=RULES):
    return AgentContext(project=None, run_id="r", task=task or {}, plan=plan, blackboard={}, toolbelt=None, rules=rules, skill="", settings=None,
                        provider=None, attempt=1, feedback=[], use_fallback=False, cancel=threading.Event(), deadline=time.time() + 30,
                        emit=lambda *_a: None)


def _apply(plan, out):
    ctx = OpContext(assets={"a": _asset()}, transcripts={}, actor="ai")
    for op in out.ops:
        plan, _msg, _w = execute(plan, op["tool"], op["params"], ctx)
    return plan


def _gate(name, before, after, rules=RULES):
    return GATES[name](GateContext(project=None, task={}, plan_before=before, plan_after=after, output=None, rules=rules))


# ------------------------------------------------------------------------------------------------ op
def test_speed_ramp_splits_the_clip_and_keeps_the_timeline_consistent():
    plan = _plan(4000)
    ramped, _msg, _w = execute(plan, "set_speed_ramp", {"clip_id": "c1", "at_src_ms": 2000, "speed_a": 1.0, "speed_b": 0.5}, OpContext(assets={"a": _asset()}, transcripts={}, actor="ai"))
    assert len(ramped.clips) == 2
    first, second = ramped.clips
    assert (first.src_in_ms, first.src_out_ms, first.speed) == (0, 2000, 1.0)
    assert (second.src_in_ms, second.src_out_ms, second.speed) == (2000, 4000, 0.5)
    assert clip_length_ms(first) == 2000 and clip_length_ms(second) == 4000
    assert plan_duration_ms(ramped) == 6000


def test_speed_ramp_rejects_a_point_too_close_to_an_edge():
    with pytest.raises(OpError):
        execute(_plan(4000), "set_speed_ramp", {"clip_id": "c1", "at_src_ms": 100, "speed_a": 1.0, "speed_b": 0.5}, OpContext(assets={"a": _asset()}, transcripts={}, actor="ai"))


# ------------------------------------------------------------------------------------------------ agent + gates
def test_agent_ramps_the_scoped_clip_and_the_gates_pass():
    plan = _plan(4000)
    task = {"objective": {"directives": [{"change_type": "motion.ramp", "params": {"action": "slow"}}]}}
    out = MotionEditor().run(_ctx(plan, task=task))
    graded = _apply(plan, out)
    assert len(graded.clips) == 2 and graded.clips[1].speed == RULES["slow_factor"]
    for name in ("speed_within_limits", "ramp_bounded", "transition_budget"):
        result = _gate(name, plan, graded)
        assert result.status in ("passed", "skipped"), (name, result)


def test_agent_refuses_a_ramp_that_would_make_a_tiny_segment():
    tiny = _plan(500)  # 250 ms halves at 1x -> the slow half would be 125 ms at 2x
    out = MotionEditor().run(_ctx(tiny, task={"objective": {"directives": [{"change_type": "motion.ramp", "params": {"speed_b": 2.0}}]}}))
    assert out.ops == [] and out.warnings


def test_speed_change_is_applied_and_bounded():
    plan = _plan(4000)
    out = MotionEditor().run(_ctx(plan, task={"objective": {"directives": [{"change_type": "motion.speed", "params": {"action": "fast"}}]}}))
    graded = _apply(plan, out)
    assert graded.clips[0].speed == RULES["fast_factor"]
    assert _gate("speed_within_limits", plan, graded).status == "passed"


# ------------------------------------------------------------------------------------------------ intent + scheduling
def test_revision_parses_speed_words():
    d, _u = classify("slow motion on this part")
    assert {x.change_type for x in d} == {"motion.speed"} and d[0].params["action"] == "slow"
    d, _u = classify("add a speed ramp here")
    assert {x.change_type for x in d} == {"motion.ramp"}
    d, _u = classify("speed up the pacing")
    assert {x.change_type for x in d} == {"timing.tighten"}


def test_motion_changes_are_scheduled_and_in_the_template():
    assert agents_for(["motion.ramp"]) == ["motion_editor", "captioner", "mixer", "renderer", "qa"]
    assert agents_for(["motion.speed"]) == ["motion_editor", "captioner", "mixer", "renderer", "qa"]
    assert "motion_editor" in [t["agent"] for t in load_template("shorts_talking_head")["tasks"]]


# ------------------------------------------------------------------------------------------------ render
def test_a_ramped_clip_renders_and_the_timeline_duration_matches(tmp_path):
    src = demo.make_sample(tmp_path / "src", slot_s=1, name="short.mp4")
    p = Workspace(tmp_path / "ws").create("motion")
    a = ingest.ingest_file(p, src, src.name, move=False)
    plan = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=2000)])
    plan.captions.enabled = False
    ctx = OpContext(assets={a.asset_id: a}, transcripts={}, actor="ai")
    plan, _msg, _w = execute(plan, "set_speed_ramp", {"clip_id": "c1", "at_src_ms": 1000, "speed_a": 1.0, "speed_b": 0.5}, ctx)
    m = render(p, plan, "preview")
    assert p.resolve(m["path"]).exists() and m["expected_ms"] == 3000

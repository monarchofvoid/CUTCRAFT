"""Brain-managed runs: create intent may carry model finishing directives, the Master unions a validated model schedule
over the deterministic one, and a reasoning agent's model choice is validated before it touches the plan."""
import threading
import time

from cutcraft.agents.base import AgentContext
from cutcraft.agents.colorist.impl import Colorist
from cutcraft.agents.registry import get_registry
from cutcraft.brain.providers.base import DirectiveProposal, RevisionProposal, RunProposal
from cutcraft.brain.providers.mock import MockProvider
from cutcraft.core.schemas import Clip, ColorSpec, EditPlan
from cutcraft.intent.interpreter import interpret_create
from cutcraft.intent.models import Directive
from cutcraft.orchestrator.master import _model_schedule, build_revise_run, build_run
from cutcraft.tools.registry import ToolBelt


class _IntentModel:
    name = "fake:intent"

    def interpret_revision(self, text, plan_summary, changes):
        return RevisionProposal(directives=[DirectiveProposal(change_type="color.look", params={"look": "luxury"}, why="expensive feel")],
                                note="reads as a luxury look")


class _Scheduler:
    name = "fake:scheduler"

    def __init__(self, agents, boom=False):
        self.agents, self.boom = agents, boom

    def plan_run(self, text, summary, agents, canonical):
        if self.boom:
            raise RuntimeError("model down")
        return RunProposal(agents=self.agents, note="the request needs sound design")


def _plan_on(asset_id, duration_ms):
    plan = EditPlan(project_id="p", clips=[Clip(id="c1", asset_id=asset_id, src_in_ms=0, src_out_ms=min(4000, duration_ms))])
    return plan


def test_create_intent_takes_model_finishing_directives():
    spec = interpret_create("a short about pricing mistakes", provider=_IntentModel())
    assert [d.change_type for d in spec.directives] == ["color.look"] and spec.source == "llm+rules"


def test_model_schedule_drops_unknown_agents():
    got = _model_schedule(_Scheduler(["colorist", "bogus_agent"]), "x", {}, get_registry())
    assert got == ({"colorist"}, "the request needs sound design")
    assert _model_schedule(MockProvider(), "x", {}, get_registry()) is None
    assert _model_schedule(_Scheduler(["colorist"], boom=True), "x", {}, get_registry()) is None


def test_revise_run_unions_the_model_schedule_over_the_table(env):
    p, asset = env["project"], env["asset"]
    p.commit_plan(_plan_on(asset.asset_id, asset.duration_ms), "t", "user", {})
    dirs = [Directive(change_type="captions.style", params={"size_step": 1})]
    run, _meta = build_revise_run(p, get_registry(), env["settings"], dirs, provider=_Scheduler(["graphics_designer", "bogus_agent"]))
    assert [t.agent for t in run.tasks] == ["graphics_designer", "captioner", "renderer", "qa"]
    assert "(model) scheduling" in run.notes_for_ui


def test_revise_run_without_a_model_keeps_the_table(env):
    p, asset = env["project"], env["asset"]
    p.commit_plan(_plan_on(asset.asset_id, asset.duration_ms), "t", "user", {})
    dirs = [Directive(change_type="captions.style", params={"size_step": 1})]
    run, _meta = build_revise_run(p, get_registry(), env["settings"], dirs, provider=MockProvider())
    assert [t.agent for t in run.tasks] == ["captioner", "renderer", "qa"]


def test_revise_run_orders_sound_design_before_captions(env):
    """sound_designer is a timing editor, so captions (R8) must follow it - a combined request must still validate."""
    p, asset = env["project"], env["asset"]
    p.commit_plan(_plan_on(asset.asset_id, asset.duration_ms), "t", "user", {})
    dirs = [Directive(change_type="captions.style", params={"size_step": 1}), Directive(change_type="audio.sfx", params={})]
    run, _meta = build_revise_run(p, get_registry(), env["settings"], dirs)
    agents = [t.agent for t in run.tasks]
    assert agents == ["sound_designer", "captioner", "renderer", "qa"]


def test_create_run_can_drop_optionals_and_add_sound_design(env):
    run = build_run(env["project"], get_registry(), env["settings"], brief="punchy short", provider=_Scheduler(["sound_designer"]))
    agents = [t.agent for t in run.tasks]
    assert "colorist" not in agents and "motion_editor" not in agents and "dialogue_engineer" not in agents
    assert agents.index("sound_designer") < agents.index("mixer") < agents.index("renderer") < agents.index("qa")
    captioner = next(t for t in run.tasks if t.agent == "captioner")
    assert "t06g" in captioner.depends_on  # captions time after the sound pass (single-writer + R8)


class _Chatty:
    name = "fake:chat"

    def __init__(self, reply):
        self.reply, self.seen = reply, None

    def chat_json(self, system, user):
        self.seen = (system, user)
        return self.reply


def _ctx(plan, project, belt, provider=None, task=None, use_fallback=False):
    return AgentContext(project=project, run_id="r", task=task or {}, plan=plan, blackboard={}, toolbelt=belt,
                        rules=get_registry().get("colorist").rules, skill="be conservative with skin", settings=None,
                        provider=provider, attempt=1, feedback=[], use_fallback=use_fallback,
                        cancel=threading.Event(), deadline=time.time() + 60, emit=lambda *_a: None)


def _grade(env, provider=None, task=None, use_fallback=False):
    p, asset = env["project"], env["asset"]
    plan = _plan_on(asset.asset_id, asset.duration_ms)
    plan.clips[0].color = ColorSpec()
    belt = ToolBelt("colorist", ["measure_colour", "get_colour", "color_scopes"], p)
    return Colorist().run(_ctx(plan, p, belt, provider, task, use_fallback))


def test_colorist_reasoning_chooses_a_look_from_the_brief(env):
    chatty = _Chatty({"look": "luxury", "intensity": 0.5, "note": "premium feel"})
    out = _grade(env, provider=chatty)
    assert chatty.seen and "be conservative with skin" in chatty.seen[0]
    assert any(op["params"].get("look") == "luxury" and op["params"]["intensity"] == 0.5 for op in out.ops)
    assert out.data["model_note"].startswith("model chose look 'luxury'")


def test_colorist_reasoning_is_off_on_fallback_and_directives_still_win(env):
    chatty = _Chatty({"look": "luxury"})
    out = _grade(env, provider=chatty, use_fallback=True)
    assert chatty.seen is None and not any(op["params"].get("look") == "luxury" for op in out.ops)

    chatty = _Chatty({"look": "luxury"})
    out = _grade(env, provider=chatty, task={"agent": "colorist", "objective": {"directives": [{"change_type": "color.look", "params": {"look": "warm"}}]}})
    assert chatty.seen is None and all(op["params"].get("look") in (None, "warm") for op in out.ops)


def test_colorist_reasoning_rejects_an_unknown_look(env):
    out = _grade(env, provider=_Chatty({"look": "sepia", "intensity": 0.9}))
    assert not any(op["params"].get("look") == "sepia" for op in out.ops)

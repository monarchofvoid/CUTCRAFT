"""Bounded tool-using loop (plan 3.3): the model may inspect with its own read tools, every step is budgeted and recorded, and
any failure falls back to the agent's deterministic path. Ops still commit through the engine, never the loop."""
import threading
import time

from cutcraft.agents.base import AgentContext
from cutcraft.agents.colorist.impl import Colorist
from cutcraft.agents.loop import MAX_STEPS, tool_catalog, tool_choice
from cutcraft.agents.registry import get_registry
from cutcraft.core.ops import ToolBeltViolation
from cutcraft.core.schemas import Brief, Clip, EditPlan
from cutcraft.tools.registry import ToolBelt


class Script:
    """A provider that answers from a list of scripted replies (the last one repeats)."""
    name = "fake:script"

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def chat_json(self, system, user):
        self.seen.append((system, user))
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


class Forever:
    name = "fake:forever"

    def __init__(self):
        self.calls, self.seen = 0, []

    def chat_json(self, system, user):
        self.calls += 1
        self.seen.append((system, user))
        return {"tool": "get_colour", "params": {"asset_id": f"a{self.calls}"}}


class Boom:
    name = "fake:boom"

    def chat_json(self, system, user):
        raise RuntimeError("model down")


class Belt:
    def __init__(self, allowed, results=None):
        self.allowed, self.results, self.calls = set(allowed), results or {}, []

    def call(self, name, **params):
        if name not in self.allowed:
            raise ToolBeltViolation(f"agent 'x' may not use tool '{name}'")
        self.calls.append((name, params))
        return self.results.get(name, {"ok": True})


def _ctx(belt, provider, *, use_fallback=False, project=None, plan=None):
    return AgentContext(project=project, run_id="r", task={"agent": "colorist", "timeout_s": 60}, plan=plan or EditPlan(project_id="p"),
                        blackboard={}, toolbelt=belt, rules={}, skill="skill: be conservative", settings=None, provider=provider,
                        attempt=1, feedback=[], use_fallback=use_fallback, cancel=threading.Event(), deadline=time.time() + 60,
                        emit=lambda *_a: None)


def test_a_direct_answer_costs_one_call_and_records_the_playbook():
    p, notes = Script({"look": "luxury"}), []
    out = tool_choice(_ctx(Belt(["get_colour"]), p), {"brief": "warm"}, "Pick a look.", notes)
    assert out == {"look": "luxury"} and len(p.seen) == 1
    system = p.seen[0][0]
    assert "SKILL PACK:" in system and "be conservative" in system
    assert "TOOLS you may call" in system and "- get_colour" in system and "asset_id*" in system
    assert notes[0].startswith("playbook: colour@")


def test_a_read_tool_runs_and_its_result_is_fed_back():
    belt = Belt(["get_colour"], {"get_colour": {"shots": [{"luma": 0.42}]}})
    p = Script({"tool": "get_colour", "params": {"asset_id": "a1"}}, {"look": "warm"})
    notes = []
    out = tool_choice(_ctx(belt, p), {"brief": "warm"}, "Pick a look.", notes)
    assert out == {"look": "warm"} and belt.calls == [("get_colour", {"asset_id": "a1"})]
    assert "tool_results" in p.seen[1][1] and "0.42" in p.seen[1][1]        # the measurement reached the model
    assert any(n.startswith("tool get_colour(") for n in notes)             # ... and the run record


def test_a_tool_outside_the_belt_is_refused_and_the_error_is_feedback():
    belt = Belt(["get_colour"])
    p = Script({"tool": "render_video", "params": {"kind": "final"}}, {"look": "clean"})
    out = tool_choice(_ctx(belt, p), {}, "Pick a look.")
    assert out == {"look": "clean"} and belt.calls == []
    assert "may not use tool 'render_video'" in p.seen[1][1]


def test_bad_parameters_are_returned_as_feedback_not_a_crash():
    belt = Belt(["get_colour"])
    p = Script({"tool": "get_colour", "params": "a1"}, {"look": "warm"})
    out = tool_choice(_ctx(belt, p), {}, "Pick a look.")
    assert out == {"look": "warm"} and belt.calls == [] and "params must be a JSON object" in p.seen[1][1]


def test_the_budget_is_bounded_and_exhaustion_falls_back():
    p, notes = Forever(), []
    assert tool_choice(_ctx(Belt(["get_colour"]), p), {}, "Pick a look.", notes, max_steps=3) == {}
    assert p.calls == 4                          # 3 inspections + the final "answer now" call
    assert any("stopped after 3 step(s)" in n for n in notes)


def test_the_last_call_answers_with_what_was_measured():
    p = Script({"tool": "get_colour", "params": {"asset_id": "a1"}}, {"tool": "get_colour", "params": {"asset_id": "a2"}}, {"look": "moody"})
    out = tool_choice(_ctx(Belt(["get_colour"]), p), {}, "Pick a look.", max_steps=2)
    assert out == {"look": "moody"} and len(p.seen) == 3 and "BUDGET EXHAUSTED" in p.seen[2][0]


def test_the_step_cap_cannot_be_raised_past_twelve():
    p = Script({"look": "none"})
    tool_choice(_ctx(Belt([]), p), {}, "Pick a look.", max_steps=999)
    assert "at most 12 tool calls" in p.seen[0][0] and MAX_STEPS == 8


def test_a_repeated_identical_call_stops_the_loop():
    p = Script({"tool": "get_colour", "params": {"asset_id": "a1"}}, {"tool": "get_colour", "params": {"asset_id": "a1"}})
    notes = []
    assert tool_choice(_ctx(Belt(["get_colour"]), p), {}, "Pick a look.", notes) == {}
    assert any("repeated" in n for n in notes)


def test_every_failure_uses_the_deterministic_path():
    ok = Script({"look": "warm"})
    answers = []
    for provider, fb in ((ok, True), (None, False), (Script("not json"), False), (Boom(), False)):
        answers.append(tool_choice(_ctx(Belt(["get_colour"]), provider, use_fallback=fb), {}, "Pick a look."))
    assert answers == [{}, {}, {}, {}]
    assert ok.seen == []    # nothing was called on the fallback attempt


def test_the_catalog_lists_only_the_agents_own_tools_and_survives_no_belt():
    import types
    assert tool_catalog(types.SimpleNamespace(toolbelt=None)).startswith("- (no tools")
    belt = Belt(["get_colour", "invented_tool"])
    text = tool_catalog(types.SimpleNamespace(toolbelt=belt))
    assert "get_colour" in text and "invented_tool" not in text


def test_no_tools_mode_answers_once_without_a_tool_section():
    p = Script({"look": "neutral"})
    out = tool_choice(_ctx(Belt(["get_colour"]), p), {}, "Pick a look.", max_steps=0)
    assert out == {"look": "neutral"} and len(p.seen) == 1
    assert "TOOLS you may call" not in p.seen[0][0] and '"tool"' not in p.seen[0][0]


def test_the_colorist_asks_for_one_answer_because_it_already_has_the_measurements(env):
    """The colour agent's state carries every in-scope clip's measured colour, so it must not spend steps inspecting."""
    p, asset = env["project"], env["asset"]
    plan = EditPlan(project_id=p.id, brief=Brief(text="a launch film for a design studio"),
                    clips=[Clip(id="c1", asset_id=asset.asset_id, src_in_ms=0, src_out_ms=min(4000, asset.duration_ms))])
    belt = ToolBelt("colorist", ["measure_colour", "get_colour", "color_scopes"], p)
    p2 = Script({"look": "luxury", "intensity": 0.4, "note": "premium"})
    ctx = _ctx(belt, p2, project=p, plan=plan)
    ctx.rules = get_registry().get("colorist").rules
    out = Colorist().run(ctx)
    assert len(p2.seen) == 1 and "TOOLS you may call" not in p2.seen[0][0]
    assert '"asset_id": "' + asset.asset_id + '"' in p2.seen[0][1]     # the model is given real asset ids, not clip ids
    assert any(op["params"].get("look") == "luxury" for op in out.ops)
    assert any(n.startswith("playbook: colour@") for n in out.decision_notes)


def test_the_loop_is_given_the_users_style_memory(monkeypatch):
    from cutcraft.agents import loop as L
    from cutcraft.learning import StyleProfile

    monkeypatch.setattr(L, "profile_for", lambda _p: StyleProfile(ai_revisions=4, human_edits=2, corrections={"set_color": 2}))
    p = Script({"look": "warm"})
    assert tool_choice(_ctx(Belt([]), p, project=object()), {}, "Pick a look.", max_steps=0) == {"look": "warm"}
    assert "STYLE MEMORY" in p.seen[0][0] and "set_color x2" in p.seen[0][0]


def test_a_broken_profile_never_fails_the_edit(monkeypatch):
    from cutcraft.agents import loop as L

    monkeypatch.setattr(L, "profile_for", lambda _p: (_ for _ in ()).throw(RuntimeError("bad profile")))
    p = Script({"look": "clean"})
    assert tool_choice(_ctx(Belt([]), p, project=object()), {}, "Pick a look.") == {"look": "clean"}
    assert "STYLE MEMORY" not in p.seen[0][0]

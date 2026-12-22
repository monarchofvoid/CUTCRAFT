"""Edit Treatment (plan 3.1, Plan): the saved plan the Master schedules from and the story model executes."""
from fastapi.testclient import TestClient

from cutcraft.agents.registry import get_registry
from cutcraft.api.app import create_app
from cutcraft.brain.planner import plan_story
from cutcraft.brain.providers.mock import MockProvider
from cutcraft.brain.treatment import build_treatment, treatment_for
from cutcraft.config import Settings, set_settings
from cutcraft.core.schemas import Treatment, TreatmentBeat
from cutcraft.orchestrator.master import build_run


def test_the_treatment_turns_the_brief_and_the_measurements_into_a_plan(env):
    p = env["project"]
    t = build_treatment(p, "a punchy 30 second short about pricing mistakes, with titles")
    assert t.target_s == 30 and t.style == "punchy" and t.request.startswith("a punchy")
    assert [b.role for b in t.structure] == ["hook", "setup", "body", "payoff", "close"]
    ids = {c.candidate_id for c in p.load_candidates()}
    assert t.structure[0].candidate_ids and set(t.structure[0].candidate_ids) <= ids
    assert t.pacing["hook"] == "fast" and t.pacing["body"] == "hold"
    assert t.coverage["shots"] and t.coverage["angles"] == "one camera"
    assert t.direction["captions"].startswith("on") and t.direction["graphics"].startswith("titles")
    assert t.agents == ["graphics_designer"]
    assert t.risks  # the fixture source is silence-heavy and its music bed has no measurable pulse


def test_a_calm_brief_plans_holding_pacing_and_no_specialists(env):
    t = build_treatment(env["project"], "a calm 20 second short, no music")
    assert t.target_s == 20 and t.pacing["hook"] == "hold" and t.direction["sound"].startswith("no music")
    assert t.agents == [] and t.direction["colour"].startswith("soft")


def test_plan_story_saves_the_treatment_and_the_story_model_reads_it(env):
    p = env["project"]
    seen = {}

    class Recorder:
        name = "recorder"

        def select_story(self, brief, cands, budget):
            seen.update(brief)
            return MockProvider().select_story(brief, cands, budget)

    sp = plan_story(p, "a 30 second short about pricing", Recorder())
    saved = p.load_treatment()
    assert saved is not None and saved.request == "a 30 second short about pricing"
    assert seen["treatment"]["structure"][0]["role"] == "hook" and seen["treatment"]["request"] == saved.request
    assert "built" in sp.provenance["treatment"] or "reused" in sp.provenance["treatment"]
    sp2 = plan_story(p, "a 30 second short about pricing", MockProvider())
    assert "reused" in sp2.provenance["treatment"]


def test_a_treatment_written_for_another_request_is_not_reused(env):
    t = build_treatment(env["project"], "an earlier request")
    env["project"].save_treatment(t.model_copy(update={"request": "an earlier request", "agents": ["sound_designer"]}))
    again, reused = treatment_for(env["project"], "a different request")
    assert not reused and again.request == "a different request" and again.agents == []


def test_the_master_schedules_the_specialists_the_treatment_asked_for(env):
    p = env["project"]
    plain = build_run(p, get_registry(), env["settings"], brief="a calm 20 second short", provider=MockProvider())
    assert "graphics_designer" not in [t.agent for t in plain.tasks]
    titled = build_run(p, get_registry(), env["settings"], brief="a 20 second short with titles and lower thirds", provider=MockProvider())
    agents = [t.agent for t in titled.tasks]
    assert agents.index("graphics_designer") < agents.index("captioner")
    assert "treatment:" in titled.notes_for_ui


def test_the_treatment_can_be_read_and_edited_over_the_api(tmp_path):
    s = Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock")
    set_settings(s)
    c = TestClient(create_app(s), base_url="http://127.0.0.1")
    pid = c.post("/api/projects", json={"name": "t"}).json()["id"]
    assert c.get(f"/api/projects/{pid}/treatment").json() is None
    body = Treatment(project_id="someone-else", request="hand edited", target_s=20,
                     structure=[TreatmentBeat(role="hook", goal="cold open")])
    r = c.put(f"/api/projects/{pid}/treatment", json=body.model_dump())
    assert r.status_code == 200 and r.json()["project_id"] == pid
    assert c.get(f"/api/projects/{pid}/treatment").json()["structure"][0]["goal"] == "cold open"

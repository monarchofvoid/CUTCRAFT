"""Learning flywheel (plan 3.8): a per-workspace style memory measured from committed revisions, handed to the story model
and the reasoning loop, and served over the API. No model opinions and no fine-tuning - see docs/STATUS.md."""
from fastapi.testclient import TestClient

from cutcraft.api.app import create_app
from cutcraft.brain.planner import plan_story
from cutcraft.brain.providers.mock import MockProvider
from cutcraft.config import Settings, set_settings
from cutcraft.core.schemas import Brief, CaptionStyle, Clip, ColorSpec, EditPlan
from cutcraft.core.store import Workspace
from cutcraft.learning import MAX_NOTES, build, load, notes, refresh


def _clip(look: str = "none") -> Clip:
    return Clip(id="c1", asset_id="asset_a", src_in_ms=0, src_out_ms=1000, color=ColorSpec(look=look))


def test_an_empty_workspace_has_no_style_memory(tmp_path):
    ws = Workspace(tmp_path / "ws")
    prof = build(ws)
    assert prof.projects == 0 and prof.ai_revisions == 0 and notes(prof) == ""
    assert load(ws) is None


def test_the_profile_measures_ai_revisions_human_corrections_and_feedback(tmp_path):
    ws = Workspace(tmp_path / "ws")
    p = ws.create("learning")
    draft = EditPlan(project_id=p.id, brief=Brief(target_duration_s=25))
    colored = draft.model_copy(update={"clips": [_clip("luxury")]})
    p.commit_plan(draft, "AI first draft", "ai", {"brief": "a 25 second short"})
    p.commit_plan(colored, "Colour", "user", {"tool": "set_color", "params": {"look": "luxury"}})
    p.commit_plan(colored, "AI: bigger captions", "ai", {"feedback": "make captions bigger", "applied": True})
    p.commit_plan(colored, "Reverted: the change touched more than you asked", "ai", {"reason": "too broad"})
    p.commit_plan(colored.model_copy(update={"captions": CaptionStyle(preset="minimal")}), "Captions", "user",
                  {"tool": "set_caption_style", "params": {"preset": "minimal"}})

    prof = build(ws)
    assert prof.projects == 1 and prof.revisions == 5
    assert prof.ai_revisions == 3 and prof.human_edits == 2 and prof.reverts == 1
    assert prof.corrections == {"set_color": 1, "set_caption_style": 1}
    assert prof.captions == {"minimal": 1} and prof.looks == {"luxury": 1} and prof.music == {"without": 1}
    assert prof.targets_s == [25] and prof.feedback == ["make captions bigger"]
    text = notes(prof)
    assert text.startswith("STYLE MEMORY") and "set_color x1" in text and "minimal x1" in text
    assert "make captions bigger" in text and "25s" in text and len(text) <= MAX_NOTES


def test_refresh_saves_the_profile_and_a_broken_file_is_ignored(tmp_path):
    ws = Workspace(tmp_path / "ws")
    p = ws.create("p")
    p.commit_plan(EditPlan(project_id=p.id), "AI first draft", "ai", {})
    prof = refresh(ws)
    assert (ws.home / "profile.json").exists() and load(ws) == prof
    (ws.home / "profile.json").write_text("{not json", encoding="utf-8")
    assert load(ws) is None


def test_the_story_model_reads_the_style_memory(env):
    p = env["ws"].duplicate(env["project"].id)  # do not disturb the shared fixture project
    p.commit_plan(EditPlan(project_id=p.id), "AI first draft", "ai", {})
    p.commit_plan(EditPlan(project_id=p.id, clips=[_clip("warm")]), "Colour", "user",
                  {"tool": "set_color", "params": {"look": "warm"}})
    seen = {}

    class Recorder:
        name = "recorder"

        def select_story(self, brief, cands, budget):
            seen.update(brief)
            return MockProvider().select_story(brief, cands, budget)

    sp = plan_story(p, "a 30 second short about pricing", Recorder())
    memory = seen["style_memory"]
    assert memory.startswith("STYLE MEMORY") and "recurring corrections" in memory
    assert "set_color x" in memory and "warm x" in memory  # the copy inherits the fixture's history, so no exact counts
    assert sp.provenance["style_memory"] == "used"


def test_the_style_memory_is_served_over_the_api(tmp_path):
    s = Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock")
    set_settings(s)
    c = TestClient(create_app(s), base_url="http://127.0.0.1")
    assert c.get("/api/profile").json()["notes"] == ""
    pid = c.post("/api/projects", json={"name": "x"}).json()["id"]
    p = Workspace(s.home).open(pid)
    p.commit_plan(EditPlan(project_id=pid), "AI first draft", "ai", {})
    p.commit_plan(EditPlan(project_id=pid), "Tighter", "user", {"tool": "tighten_clips", "params": {}})
    body = c.get("/api/profile").json()
    assert body["ai_revisions"] == 1 and body["human_edits"] == 1
    assert body["notes"].startswith("STYLE MEMORY") and (s.home / "profile.json").exists()

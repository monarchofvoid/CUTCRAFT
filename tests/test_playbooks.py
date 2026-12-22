"""Editorial playbooks (plan 3.2): versioned files selected per agent, capped hard, and read by the two model consumers."""
import types

from cutcraft.agents.loop import tool_choice
from cutcraft.brain.planner import plan_story
from cutcraft.brain.playbooks import MAX_CHARS, for_agent
from cutcraft.brain.providers.mock import MockProvider


def test_each_agent_gets_only_its_own_playbooks_in_a_stable_order():
    story = for_agent("story_editor")
    ref_ids = [r.split("@")[0] for r in story.refs]
    assert all(r in {"b_roll", "general_principles", "hook_craft", "meaning_preservation", "story_structure"} for r in ref_ids)
    assert len(ref_ids) >= 2
    # No other agent's playbooks should appear
    assert not any(r in {"colour", "framer", "motion_editor", "transcriber", "sound_designer", "graphics_designer", "mixer", "captioner", "dialogue_engineer", "intake", "audio_analyst", "visual_analyst", "renderer", "qa"} for r in ref_ids)
    assert all(r.split("@")[1].isdigit() for r in story.refs)
    assert "PLAYBOOK hook_craft v" in story.text and "IF " in story.text and "ANTI-PATTERNS:" in story.text
    colour = for_agent("colorist")
    assert [r.split("@")[0] for r in colour.refs] == ["colour"]
    assert "skin" in colour.text.lower()
    assert for_agent("renderer").refs == ["platform_specs@1", "thumbnail_selection@1"]
    assert for_agent("renderer").text.startswith("PLAYBOOK platform_specs v")
    assert for_agent("story_editor").text == story.text  # same process, same bytes


def test_the_slice_is_capped_even_when_a_single_playbook_is_longer():
    assert len(for_agent("story_editor").text) <= MAX_CHARS
    tiny = for_agent("story_editor", max_chars=40)
    assert len(tiny.text) == 40 and tiny.refs


def test_the_story_model_reads_the_playbook_and_provenance_names_the_version(env):
    seen = {}

    class Recorder:
        name = "recorder"

        def select_story(self, brief, cands, budget):
            seen.update(brief)
            return MockProvider().select_story(brief, cands, budget)

    sp = plan_story(env["project"], "a 30 second short about pricing", Recorder())
    assert "PLAYBOOK hook_craft v" in seen["playbook"]
    assert sp.provenance["playbooks"].startswith("b_roll@1")


def test_a_reasoning_agent_gets_its_playbook_and_records_the_version():
    seen, notes = {}, []

    class Rec:
        name = "rec"

        def chat_json(self, system, user):
            seen["system"] = system
            return {"look": "neutral"}

    ctx = types.SimpleNamespace(use_fallback=False, provider=Rec(), task={"agent": "colorist"}, skill="skill", rules={"looks": ["warm"]},
                                toolbelt=None, check_cancel=lambda: None, progress=lambda *_a: None)
    assert tool_choice(ctx, {"brief": "warm"}, "Pick a look.", notes=notes) == {"look": "neutral"}
    assert "PLAYBOOK colour v" in seen["system"] and "SKILL PACK:" in seen["system"]
    assert notes and notes[0].startswith("playbook: colour@")

"""Media Brief (plan 3.1, Perceive): the measured outline of the footage the story model reads before it picks beats."""
from cutcraft.brain.media_brief import MAX_CHARS, build_media_brief
from cutcraft.brain.planner import plan_story
from cutcraft.brain.providers.mock import MockProvider


def _sec(at: str) -> int:
    m, s = at.split(":")
    return int(m) * 60 + int(s)


def test_brief_describes_what_analysis_actually_measured(env):
    b = build_media_brief(env["project"])
    src = b["sources"][0]
    assert src["asset_id"] == env["asset"].asset_id and src["sec"] > 0
    assert src["speech"] == "real" and src["energy_db"] and src["shots"]
    assert b["outline"] and all(r["text"] and r["asset"] == src["asset_id"] for r in b["outline"])
    assert [_sec(r["at"]) for r in b["outline"]] == sorted(_sec(r["at"]) for r in b["outline"])
    assert b["music"] and ("bpm" in b["music"][0])
    assert (b["music"][0]["bpm"] > 0) != any("no measurable pulse" in f for f in b["flags"])
    assert isinstance(b["flags"], list)


def test_the_outline_is_capped_so_a_long_source_still_fits_a_prompt(env):
    b = build_media_brief(env["project"], max_items=3, max_chars=100)
    assert len(b["outline"]) <= 3 and sum(len(r["text"]) for r in b["outline"]) <= 100
    assert len(build_media_brief(env["project"])["outline"]) <= 40


def test_a_placeholder_transcript_is_flagged_and_not_outlined(env, monkeypatch):
    project, aid = env["project"], env["asset"].asset_id
    real = project.load_transcript(aid)
    monkeypatch.setattr(project, "load_transcript", lambda a: real.model_copy(update={"is_placeholder": True}))
    b = build_media_brief(project)
    assert b["outline"] == [] and any("placeholder" in f for f in b["flags"])


def test_the_story_model_reads_the_media_brief(env):
    seen = {}

    class Recorder:
        name = "recorder"

        def select_story(self, brief, cands, budget):
            seen["brief"] = brief
            return MockProvider().select_story(brief, cands, budget)

    sp = plan_story(env["project"], "a 30 second short about pricing", Recorder())
    assert seen["brief"]["media"]["sources"][0]["asset_id"] == env["asset"].asset_id
    assert seen["brief"]["media"]["outline"] and len(seen["brief"]["media"]["outline"][0]["text"]) <= MAX_CHARS
    assert sp.provenance["media"].endswith("flag(s)")

"""Intent Engine, scope resolution, revision interpretation, ledger and impact analysis (no media needed)."""
import pytest

from cutcraft.core.schemas import Clip, EditPlan, ScopeRef, Transcript, Word
from cutcraft.intent import ledger as L
from cutcraft.intent.clarify import apply_answers
from cutcraft.intent.interpreter import IntentContext, detect_platform, extract_phrases, interpret_create, parse_duration
from cutcraft.intent.revision import classify, interpret_revision
from cutcraft.intent.scope import clips_in_scope, resolve_tags, resolve_text
from cutcraft.orchestrator.impact import CHANGES, agents_for, explain
from cutcraft.qa.requirements import CHECKS

CTX = IntentContext(has_music_asset=True)


def _plan(n=4, each=6000):
    return EditPlan(project_id="p", clips=[Clip(id=f"c{i}", asset_id="a", src_in_ms=i * 10000, src_out_ms=i * 10000 + each, role="hook" if i == 0 else "body") for i in range(n)])


# ------------------------------------------------------------------------------------------------ create
def test_durations():
    assert parse_duration("a 30 second short") == (30, None)
    assert parse_duration("under 45 seconds") == (None, 45)
    assert parse_duration("20-30s please") == (25, 30)
    assert parse_duration("about 2 minutes") == (120, None)
    assert parse_duration("no numbers here") == (None, None)


def test_platform_prefers_the_longest_alias():
    assert detect_platform("for youtube shorts") == "youtube_shorts"
    assert detect_platform("a youtube video") == "youtube"
    assert detect_platform("nothing") == "generic"


def test_phrases_are_split_into_musts_nots_and_openers_and_toggles_are_not_phrases():
    must, nots, opens = extract_phrases("Must mention the discount. Don't talk about pricing. Open with the question about sleep. No music. Without captions.")
    assert must == ["discount"] and nots == ["pricing"] and opens == ["question about sleep"]
    assert extract_phrases('make sure to include "free shipping"')[0] == ["free shipping"]
    must, nots, opens = extract_phrases("30 second short, no music, must mention pricing and don't say cats, open with a question")
    assert (must, nots, opens) == (["pricing"], ["cats"], ["question"])            # clauses joined by commas / 'and' are separate directives


def test_create_intent_full_example():
    s = interpret_create("A punchy 30 second YouTube Shorts, no music. Must mention the discount. Don't talk about pricing.", CTX)
    assert (s.platform, s.aspect, s.target_duration_s, s.max_duration_s, s.music, s.style) == ("youtube_shorts", "9:16", 30, 60, False, "punchy")
    ids = {r.id for r in s.requirements}
    assert {"technical", "resolution", "duration", "duration_max", "loudness", "true_peak", "captions_readable", "music_off", "must_discount", "not_pricing"} <= ids
    by = {r.id: r for r in s.requirements}
    assert by["duration"].severity == "MUST" and by["duration_max"].severity == "SHOULD"   # 60s came from the platform, 30s from the user
    assert any("conservative limit" in a for a in s.assumptions)


def test_user_stated_cap_is_a_hard_requirement_but_a_platform_cap_is_not():
    s = interpret_create("under 45 seconds, instagram reel", CTX)
    by = {r.id: r for r in s.requirements}
    assert by["duration_max"].severity == "MUST" and by["duration_max"].verify.params["max_s"] == 45
    assert by["duration"].severity == "SHOULD" and by["duration"].source == "assumption"


def test_vague_brief_gets_visible_assumptions_not_questions():
    s = interpret_create("just make something good", CTX)
    assert s.blocking_questions == [] and s.target_duration_s == 30 and s.aspect == "9:16"
    assert any("about 30 seconds" in a for a in s.assumptions) and any("vertical" in a for a in s.assumptions)


def test_every_check_named_in_a_ledger_exists_and_ids_are_unique():
    for text in ["A 30 second short. Must mention pricing. Don't mention cats. Open with a question. With captions. With music. Cinematic.", "no captions, no music"]:
        s = interpret_create(text, CTX)
        assert len({r.id for r in s.requirements}) == len(s.requirements)
        for r in s.requirements:
            assert r.verify.method == "human_only" or r.verify.check in CHECKS, r.id


def test_subjective_tone_is_human_only_never_auto_passed():
    s = interpret_create("make it funny, 30 seconds", CTX)
    t = next(r for r in s.requirements if r.id.startswith("tone_"))
    assert t.verify.method == "human_only" and t.severity == "SHOULD"


def test_music_requested_without_a_music_file_becomes_an_assumption_not_a_requirement():
    s = interpret_create("30 second short with music", IntentContext(has_music_asset=False))
    assert "music_on" not in {r.id for r in s.requirements} and any("no music file" in a for a in s.assumptions)


def test_conflicting_length_asks_one_blocking_question_and_answers_resolve_it():
    s = interpret_create("90 seconds for tiktok", CTX)
    assert [q.id for q in s.blocking_questions] == ["q_duration"]
    s2 = apply_answers(s, {"q_duration": "90s"})
    assert s2.target_duration_s == 90 and s2.max_duration_s is None and s2.blocking_questions == []
    s3 = apply_answers(s, {})   # unanswered -> the default is applied and recorded as an assumption
    assert s3.target_duration_s == 60 and any("Assumed" in a for a in s3.assumptions)


def test_language_detection_and_llm_refine_is_additive_and_validated():
    assert interpret_create("हिंदी में 30 second reel", CTX).language == "hi"

    class Prov:
        def interpret_intent(self, text, schema):
            return {"must_haves": ["the offer", 5, "x"], "must_nots": "oops", "tone": "warm", "category": "evil", "target_duration_s": 999}
    s = interpret_create("A 30 second short about pricing", CTX, Prov())
    assert s.source == "llm+rules" and "the offer" in s.must_haves and s.tone == "warm"
    assert s.target_duration_s == 30 and s.category == "short_form"      # numbers and unknown categories are never taken from the model

    class Broken:
        def interpret_intent(self, *a):
            raise RuntimeError("down")
    assert interpret_create("30 second short", CTX, Broken()).source == "rules"


def test_same_text_same_intent():
    a, b = interpret_create("30 second reel, must mention sale", CTX), interpret_create("30 second reel, must mention sale", CTX)
    strip = lambda s: s.model_dump(exclude={"intent_id"})  # noqa: E731
    assert strip(a) == strip(b)


# ------------------------------------------------------------------------------------------------ revisions
@pytest.mark.parametrize("text,ct,params", [
    ("make the captions bigger and yellow", "captions.style", {"size_step": 1, "color": "#FFD400"}),
    ("put captions at the top, 3 words per line", "captions.style", {"position": "top", "max_words": 3}),
    ("highlight the words in red", "captions.style", {"highlight": "#FF3B30"}),
    ("remove captions", "captions.toggle", {"enabled": False}),
    ("music is too loud", "audio.music", {"action": "down"}),
    ("turn the music off", "audio.music", {"action": "remove"}),
    ("make it 20 seconds", "content.retarget", {"target_s": 20}),
    ("use a dissolve between clips", "transition.set", {"kind": "dissolve"}),
    ("start over", "content.rework", {}),
    ('fix the caption "Chuck craft" to "CutCraft"', "captions.text", {"from": "Chuck craft", "to": "CutCraft"}),
])
def test_revision_classification(text, ct, params):
    d, u = classify(text)
    got = next((x for x in d if x.change_type == ct), None)
    assert got is not None, [x.change_type for x in d]
    for k, v in params.items():
        assert got.params.get(k) == v


def test_multiple_changes_in_one_sentence_and_tighten_vs_loosen():
    d, _ = classify("tighten the pauses and remove the ums")
    assert {x.change_type for x in d} == {"timing.tighten", "timing.remove_filler"}
    d, _ = classify("it feels too rushed, let it breathe")
    assert [x.change_type for x in d] == ["timing.loosen"]


def test_unsupported_requests_are_reported_with_the_phase_that_adds_them_not_dropped():
    d, u = classify("add a watermark and translate to hindi")
    kinds = {x.kind: x.planned_for for x in u}
    assert d == [] and {"graphics_extra", "translate"} <= set(kinds) and kinds["graphics_extra"] == "Backlog"


def test_colour_is_a_supported_change_now():
    d, u = classify("make it warmer and match the colours of the shots")
    assert {x.change_type for x in d} == {"color.look", "color.match"} and not [x for x in u if x.kind == "color"]


def test_framing_is_a_supported_change_now():
    d, u = classify("zoom in on my face and keep me in frame")
    assert {x.change_type for x in d} == {"framing.focus", "framing.auto"} and not [x for x in u if x.kind == "framing"]


def test_revision_is_never_silently_empty():
    s = interpret_revision("make it better", _plan(), CTX)
    assert s.directives == [] and [q.id for q in s.blocking_questions] == ["q_unclear"]


def test_global_changes_ignore_a_tag_with_a_note_and_local_ones_use_it():
    plan = _plan()
    s = interpret_revision("bigger captions and tighten the pauses", plan, CTX, tags=[{"kind": "clip", "clip_ids": ["c1"]}])
    by = {d.change_type: d for d in s.directives}
    assert by["captions.style"].scope.kind == "whole" and by["timing.tighten"].scope.clip_ids == ["c1"]
    assert any("applies to the whole video" in a for a in s.assumptions)


def test_pointing_without_a_tag_asks_which_part():
    s = interpret_revision("remove this part", _plan(), CTX)
    assert {q.id for q in s.blocking_questions} & {"q_scope", "q_remove"}


def test_revision_requirements_always_include_the_guardrails():
    s = interpret_revision("make the music quieter", _plan(), CTX)
    ids = {r.id for r in s.requirements}
    assert {"locks", "scope_unchanged"} <= ids
    s = interpret_revision("turn off the music, must mention pricing", _plan(), CTX)
    assert {"music_off", "must_pricing"} <= {r.id for r in s.requirements}


# ------------------------------------------------------------------------------------------------ scope
def test_clips_in_scope_by_kind():
    plan = _plan()   # 6 s clips back to back: c0 0-6, c1 6-12, c2 12-18, c3 18-24
    assert clips_in_scope(plan, ScopeRef(kind="time_range", start_ms=5000, end_ms=13000)) == ["c0", "c1", "c2"]
    assert clips_in_scope(plan, ScopeRef(kind="frame_point", t_ms=7000)) == ["c1"]
    assert clips_in_scope(plan, ScopeRef(kind="clip", clip_ids=["c3", "nope"])) == ["c3"]
    assert clips_in_scope(plan, ScopeRef(kind="whole")) == ["c0", "c1", "c2", "c3"]


def test_bad_tags_are_reported_not_trusted():
    plan = _plan()
    r = resolve_tags(plan, [{"kind": "time_range", "start_ms": 900000, "end_ms": 950000}, {"kind": "clip"}, {"kind": "clip", "clip_ids": ["c2"]}])
    assert r.clip_ids == ["c2"] and len(r.warnings) == 2
    r = resolve_tags(plan, [{"kind": "time_range", "start_ms": 900000, "end_ms": 950000}])
    assert r.scope.kind == "whole" and r.warnings


def test_text_references_resolve_by_timebase():
    plan = _plan()
    assert resolve_text(plan, "fix the intro").clip_ids == ["c0"]
    assert resolve_text(plan, "trim the ending").clip_ids == ["c3"]
    assert resolve_text(plan, "the second clip is boring").clip_ids == ["c1"]
    r = resolve_text(plan, "from 0:06 to 0:12")
    assert r.scope.kind == "time_range" and r.clip_ids == ["c1"]
    assert resolve_text(plan, "first 5 seconds").clip_ids == ["c0"]
    assert resolve_text(plan, "make it nicer") is None
    assert resolve_text(plan, "cut this part").ambiguous is True


# ------------------------------------------------------------------------------------------------ ledger
def test_merge_replaces_by_id_and_removed_requirements_are_not_active():
    s = interpret_create("a 30 second short", CTX)
    rev = interpret_revision("make it 20 seconds, no music", _plan(), CTX)
    merged = L.merge_ledger(s.requirements, rev.requirements)
    dur = [r for r in merged if r.id == "duration"]
    assert len(dur) == 1 and dur[0].verify.params["target_s"] == 20
    merged = L.merge_ledger(merged, [], ["music_off"])
    assert "music_off" not in {r.id for r in L.active(merged)} and "music_off" in {r.id for r in merged}


def test_ledger_persists_and_intents_round_trip(tmp_path):
    from cutcraft.core.store import Workspace

    p = Workspace(tmp_path / "w").create("x")
    s = interpret_create("a 30 second short, must mention pricing", CTX)
    L.save_ledger(p, s.requirements)
    L.save_intent(p, s)
    assert [r.id for r in L.load_ledger(p)] == [r.id for r in s.requirements]
    assert L.latest_intent(p).intent_id == s.intent_id and L.load_intent(p, "../../etc") is None
    (p.root / "intent" / "ledger.json").write_text("{not json")
    assert L.load_ledger(p) == []        # a corrupt ledger never blocks editing


# ------------------------------------------------------------------------------------------------ impact
def test_impact_analysis_orders_agents_and_adds_downstream_for_timing_changes():
    assert agents_for(["captions.style"]) == ["captioner", "renderer", "qa"]
    assert agents_for(["audio.music"]) == ["mixer", "renderer", "qa"]
    assert agents_for(["timing.tighten"]) == ["fine_cutter", "captioner", "mixer", "renderer", "qa"]
    assert agents_for(["content.hook", "captions.style"]) == ["story_editor", "captioner", "mixer", "renderer", "qa"]
    assert any("re-check because timing changed" in x for x in explain(["timing.tighten"]))


def test_every_change_type_the_interpreter_can_emit_has_an_owner():
    emitted = {"captions.style", "captions.text", "captions.toggle", "timing.tighten", "timing.loosen", "timing.remove_filler", "content.hook", "content.retarget", "content.remove", "content.rework", "audio.music", "audio.levels", "transition.set", "framing.auto", "framing.focus"}
    assert emitted <= set(CHANGES)

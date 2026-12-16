"""Intent v2 (plan 3.5): one duration parser, negations respected, vague taste turned into concrete moves (no media)."""
import pytest

from cutcraft.brain.brief import parse_brief
from cutcraft.brain.providers.base import DirectiveProposal, RevisionProposal
from cutcraft.core.schemas import Clip, EditPlan
from cutcraft.intent.interpreter import IntentContext, extract_phrases, interpret_create, parse_duration
from cutcraft.intent.revision import interpret_revision


def _plan():
    return EditPlan(project_id="p", clips=[Clip(id=f"c{i}", asset_id="a", src_in_ms=i * 6000, src_out_ms=i * 6000 + 6000) for i in range(3)])


@pytest.mark.parametrize("text,expected", [
    ("a 30 second short", (30, None)),
    ("under 45 seconds", (None, 45)),
    ("20-30s please", (25, 30)),
    ("between 20 and 30 seconds", (25, 30)),
    ("about 2 minutes", (120, None)),
    ("make it 1 minute 15", (75, None)),
    ("1 minute and 15 seconds", (75, None)),
    ("1:15", (75, None)),
    ("ninety seconds", (90, None)),
    ("one and a half minutes", (90, None)),
    ("two and a half minutes", (150, None)),
    ("half a minute", (30, None)),
    ("about a minute", (60, None)),
    ("a hundred seconds", (100, None)),
    ("don't make it longer than 30 seconds", (None, 30)),
    ("from 1:15 to 1:20", (None, None)),
    ("no numbers here", (None, None)),
])
def test_one_duration_parser(text, expected):
    assert parse_duration(text) == expected


def test_create_mode_and_the_brief_share_the_parser():
    s = interpret_create("a short between 20 and 30 seconds", IntentContext())
    assert (s.target_duration_s, s.max_duration_s) == (25, 30)
    assert parse_brief("a 1 minute 15 second short").target_duration_s == 75


def test_negation_is_respected_by_the_rules():
    by = {d.change_type: d.params for d in interpret_revision("don't use music", _plan()).directives}
    assert by["audio.music"] == {"action": "remove"}          # used to be action=add
    by = {d.change_type: d.params for d in interpret_revision("do not add captions", _plan()).directives}
    assert by["captions.toggle"] == {"enabled": False}        # used to be enabled=True
    assert extract_phrases("do not add captions")[1] == []    # and no bogus "captions" requirement


def test_negation_removes_only_the_contradicting_parameter():
    s = interpret_revision("don't make the captions bigger, just make them yellow", _plan())
    style = next(d for d in s.directives if d.change_type == "captions.style")
    assert style.params.get("color") == "#FFD400" and "size_step" not in style.params
    assert any("not bigger" in a for a in s.assumptions)


def test_the_model_cannot_override_a_stated_dont():
    class Prov:
        def interpret_revision(self, text, summary, changes):
            return RevisionProposal(directives=[DirectiveProposal(change_type="timing.tighten", params={"style": "snappy"}, why="model")], note="model")

    s = interpret_revision("don't make it faster", _plan(), provider=Prov())
    assert not [d for d in s.directives if d.change_type in ("timing.tighten", "motion.speed")]
    assert any("Ignored a timing.tighten" in a for a in s.assumptions)


def test_vague_taste_becomes_concrete_moves():
    s = interpret_revision("make it more energetic", _plan())
    by = {d.change_type: d.params for d in s.directives}
    assert by["timing.tighten"] == {"style": "snappy"}
    assert by["framing.focus"]["action"] == "in"
    assert by["audio.music"]["action"] == "up"
    assert by["captions.style"]["preset"] == "pop"
    assert any("tighter pacing" in a for a in s.assumptions)


def test_too_energetic_asks_for_calmer_not_more():
    by = {d.change_type: d.params for d in interpret_revision("it feels too energetic", _plan()).directives}
    assert by["timing.loosen"] == {} and by["audio.music"]["action"] == "down"


def test_less_energetic_is_calmer():
    assert any(d.change_type == "timing.loosen" for d in interpret_revision("make it less energetic", _plan()).directives)


def test_not_only_is_a_positive_ask_not_a_negation():
    by = {d.change_type: d.params for d in interpret_revision("make not only the captions bigger but also the music louder", _plan()).directives}
    assert by["captions.style"]["size_step"] == 1 and by["audio.music"]["action"] == "up"


def test_not_energetic_enough_asks_for_more():
    assert any(d.change_type == "timing.tighten" for d in interpret_revision("it is not energetic enough", _plan()).directives)


def test_an_explicit_pacing_ask_wins_over_taste():
    tighten = [d for d in interpret_revision("tighten the pauses and make it more energetic", _plan()).directives if d.change_type == "timing.tighten"]
    assert len(tighten) == 1 and tighten[0].params["style"] == "normal"


def test_negated_taste_does_nothing():
    assert interpret_revision("don't make it more energetic", _plan()).directives == []


def test_a_spoken_reference_finds_the_clip_and_a_missing_topic_asks():
    from cutcraft.core.schemas import Transcript, Word

    plan = EditPlan(project_id="p", clips=[Clip(id="c0", asset_id="a", src_in_ms=0, src_out_ms=6000),
                                           Clip(id="c1", asset_id="a", src_in_ms=6000, src_out_ms=12000)])
    words = [Word(text=t, start_ms=ms, end_ms=ms + 300) for t, ms in
             [("hello", 1000), ("we", 6400), ("talk", 6700), ("about", 7000), ("taxes", 7300)]]
    tr = {"a": Transcript(asset_id="a", words=words)}
    d = next(x for x in interpret_revision("tighten where I talk about taxes", plan, transcripts=tr).directives if x.change_type == "timing.tighten")
    assert d.scope.clip_ids == ["c1"]
    s = interpret_revision("tighten where I talk about crypto", plan, transcripts=tr)
    assert [q.id for q in s.blocking_questions] == ["q_scope"]

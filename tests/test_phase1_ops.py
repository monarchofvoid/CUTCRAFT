"""Phase 1 ops: speech-range deletion, caption word fixes (undoable plan state), scoped tighten, schema 1.2 migration."""
import pytest

from cutcraft.core import ops
from cutcraft.core.migrations import migrate_plan
from cutcraft.core.ops import OpContext, OpError
from cutcraft.core.schemas import SCHEMA_VERSION, Clip, EditPlan, MediaAsset, Transcript, Word
from cutcraft.core.timebase import timeline_words


def _clip(i, a, b, **kw):
    return Clip(id=f"c{i}", asset_id="a", src_in_ms=a, src_out_ms=b, **kw)


def _ctx(actor="user", words=None):
    a = MediaAsset(asset_id="a", original_filename="x.mp4", relative_path="x", sha256="0", duration_ms=60000, width=1280, height=720, has_audio=True)
    ws = words or [Word(text=f"w{i}", start_ms=i * 500, end_ms=i * 500 + 400) for i in range(100)]
    return OpContext(assets={"a": a}, transcripts={"a": Transcript(asset_id="a", words=ws)}, actor=actor)


def test_edit_transcript_range_splits_without_cutting_words():
    plan = EditPlan(project_id="p", clips=[_clip(1, 0, 10000)])
    new, _, _ = ops.execute(plan, "edit_transcript_range", {"clip_id": "c1", "src_start_ms": 3000, "src_end_ms": 4000}, _ctx())
    assert len(new.clips) == 2
    a, b = new.clips
    assert a.id == "c1" and a.src_in_ms == 0 and b.id != "c1" and b.transition_in.kind == "cut"
    assert a.src_out_ms == 3000 and b.src_in_ms == 4000  # both edges sit on word boundaries (w6 starts 3000, w8 starts 4000)


def test_edit_transcript_range_edges_inside_words_keep_the_words():
    plan = EditPlan(project_id="p", clips=[_clip(1, 0, 10000)])
    new, _, _ = ops.execute(plan, "edit_transcript_range", {"clip_id": "c1", "src_start_ms": 3100, "src_end_ms": 4100}, _ctx())
    a, b = new.clips
    assert a.src_out_ms == 3400   # w6 (3000-3400) is kept whole
    assert b.src_in_ms == 4000    # w8 (4000-4400) is kept whole


def test_edit_transcript_range_at_head_just_trims_and_keeps_identity():
    plan = EditPlan(project_id="p", clips=[_clip(1, 0, 10000, role="hook")])
    new, _, _ = ops.execute(plan, "edit_transcript_range", {"clip_id": "c1", "src_start_ms": 0, "src_end_ms": 1000}, _ctx())
    assert len(new.clips) == 1 and new.clips[0].id == "c1" and new.clips[0].role == "hook" and new.clips[0].src_in_ms == 1000


def test_edit_transcript_range_refuses_whole_clip_and_intra_word_spans():
    plan = EditPlan(project_id="p", clips=[_clip(1, 0, 1000)])
    with pytest.raises(OpError):
        ops.execute(plan, "edit_transcript_range", {"clip_id": "c1", "src_start_ms": 0, "src_end_ms": 1000}, _ctx())
    plan = EditPlan(project_id="p", clips=[_clip(1, 0, 10000)])
    with pytest.raises(OpError):
        ops.execute(plan, "edit_transcript_range", {"clip_id": "c1", "src_start_ms": 3050, "src_end_ms": 3300}, _ctx())


def test_edit_transcript_range_will_not_leave_a_speech_sliver():
    words = [Word(text="hi", start_ms=0, end_ms=150), Word(text="there", start_ms=600, end_ms=1000), Word(text="you", start_ms=3000, end_ms=3400)]
    plan = EditPlan(project_id="p", clips=[_clip(1, 0, 5000)])
    with pytest.raises(OpError):  # the 0-150 ms head would still hold the word "hi" but is shorter than 200 ms
        ops.execute(plan, "edit_transcript_range", {"clip_id": "c1", "src_start_ms": 150, "src_end_ms": 2000}, _ctx(words=words))


def test_edit_caption_word_is_applied_in_timeline_words_and_replaces_prior_fix():
    plan = EditPlan(project_id="p", clips=[_clip(1, 0, 2000)])
    ctx = _ctx()
    p1, _, _ = ops.execute(plan, "edit_caption_word", {"asset_id": "a", "start_ms": 500, "text": "Hello"}, ctx)
    p2, _, _ = ops.execute(p1, "edit_caption_word", {"asset_id": "a", "start_ms": 500, "text": "Hullo"}, ctx)
    assert len(p2.word_fixes) == 1
    texts = [w.text for w, *_ in timeline_words(p2, ctx.transcripts)]
    assert texts[1] == "Hullo" and texts[0] == "w0"
    assert ctx.transcripts["a"].words[1].text == "w1"  # the transcript itself is never edited
    with pytest.raises(OpError):
        ops.execute(plan, "edit_caption_word", {"asset_id": "a", "start_ms": 501, "text": "x"}, ctx)


def test_tighten_silences_can_be_scoped_to_clips():
    words = [Word(text="a", start_ms=0, end_ms=400), Word(text="b", start_ms=3000, end_ms=3400), Word(text="c", start_ms=6000, end_ms=6400)]
    plan = EditPlan(project_id="p", clips=[_clip(1, 0, 7000), Clip(id="c2", asset_id="a", src_in_ms=0, src_out_ms=7000)])
    ctx = _ctx(words=words)
    new, _, _ = ops.execute(plan, "tighten_silences", {"clip_ids": ["c2"]}, ctx)
    ids = [c.id for c in new.clips]
    assert ids[0] == "c1" and new.clips[0].src_out_ms == 7000 and len(new.clips) > 2  # c1 untouched, c2 split


def test_schema_1_1_plan_migrates_to_current():
    d = EditPlan(project_id="p").model_dump()
    d["schema_version"] = "1.1"
    d.pop("word_fixes")
    assert SCHEMA_VERSION >= "1.3"
    out = migrate_plan(d)
    plan = out[0] if isinstance(out, tuple) else out
    assert plan["schema_version"] == SCHEMA_VERSION and plan["word_fixes"] == []

import pytest
from cutcraft.core import ops
from cutcraft.core.ops import OpContext, OpError
from cutcraft.core.schemas import Clip, EditPlan, Transition, Word, Transcript, MediaAsset
from cutcraft.core.store import PathEscape, Project, Workspace, safe_filename
from cutcraft.core.timebase import layout, plan_duration_ms, source_to_timeline, timeline_words


def _plan(clips):
    return EditPlan(project_id="p", clips=clips)


def _clip(i, a, b, **kw):
    return Clip(id=f"c{i}", asset_id="a", src_in_ms=a, src_out_ms=b, **kw)


def test_layout_and_transition_overlap():
    p = _plan([_clip(1, 0, 10000), _clip(2, 20000, 30000, transition_in=Transition(kind="fade", duration_ms=500))])
    pl = layout(p)
    assert pl[1].tl_start_ms == 9500 and plan_duration_ms(p) == 19500
    assert source_to_timeline(pl[1], 20000) == 9500


def test_speed_changes_timeline_length():
    p = _plan([_clip(1, 0, 10000, speed=2.0)])
    assert plan_duration_ms(p) == 5000


def test_timeline_words_exclude_cut_words():
    t = Transcript(asset_id="a", words=[Word(text="a", start_ms=0, end_ms=500), Word(text="b", start_ms=5000, end_ms=5500), Word(text="c", start_ms=9000, end_ms=9500)])
    p = _plan([_clip(1, 4000, 10000)])
    got = [w.text for w, *_ in timeline_words(p, {"a": t})]
    assert got == ["b", "c"]


def test_clip_validation():
    with pytest.raises(Exception):
        _clip(1, 5000, 5100)


def _ctx(actor="user", placeholder=False):
    a = MediaAsset(asset_id="a", original_filename="x.mp4", relative_path="x", sha256="0", duration_ms=60000, width=1280, height=720, has_audio=True)
    t = Transcript(asset_id="a", is_placeholder=placeholder, words=[Word(text=f"w{i}", start_ms=i * 500, end_ms=i * 500 + 400) for i in range(100)])
    return OpContext(assets={"a": a}, transcripts={"a": t}, actor=actor)


def test_trim_snaps_to_word_edges_and_checks_bounds():
    plan = _plan([_clip(1, 0, 10000)])
    new, _, _ = ops.execute(plan, "trim_clip", {"clip_id": "c1", "src_in_ms": 2100}, _ctx())
    assert new.clips[0].src_in_ms == 2000  # inside word w4 (2000-2400) -> start of that word
    with pytest.raises(OpError):
        ops.execute(plan, "trim_clip", {"clip_id": "c1", "src_out_ms": 90000}, _ctx())
    with pytest.raises(OpError):
        ops.execute(plan, "trim_clip", {"clip_id": "nope", "src_out_ms": 5000}, _ctx())


def test_unknown_tool_and_bad_params_are_rejected_with_messages():
    plan = _plan([_clip(1, 0, 10000)])
    with pytest.raises(OpError, match="unknown tool"):
        ops.execute(plan, "rm_rf", {}, _ctx())
    with pytest.raises(OpError, match="bad parameters"):
        ops.execute(plan, "set_speed", {"clip_id": "c1", "speed": 9}, _ctx())
    with pytest.raises(OpError, match="bad parameters"):
        ops.execute(plan, "set_speed", {"clip_id": "c1", "speed": 1.2, "shell": "x"}, _ctx())


def test_ai_cannot_touch_locked_clips_but_user_can():
    plan = _plan([_clip(1, 0, 10000, locked=True)])
    with pytest.raises(OpError, match="locked"):
        ops.execute(plan, "set_speed", {"clip_id": "c1", "speed": 1.2}, _ctx("ai"))
    new, _, _ = ops.execute(plan, "set_speed", {"clip_id": "c1", "speed": 1.2}, _ctx("user"))
    assert new.clips[0].speed == 1.2


def test_tighten_silences_removes_dead_air():
    a = MediaAsset(asset_id="a", original_filename="x", relative_path="x", sha256="0", duration_ms=30000, width=1, height=1)
    words = [Word(text="a", start_ms=0, end_ms=400), Word(text="b", start_ms=500, end_ms=900), Word(text="c", start_ms=4000, end_ms=4400), Word(text="d", start_ms=4500, end_ms=4900)]
    ctx = OpContext(assets={"a": a}, transcripts={"a": Transcript(asset_id="a", words=words)})
    new, msg, _ = ops.execute(_plan([_clip(1, 0, 5200)]), "tighten_silences", {"max_gap_ms": 500, "keep_ms": 100}, ctx)
    assert len(new.clips) == 2 and "removed" in msg
    assert new.clips[0].src_out_ms == 1000 and new.clips[1].src_in_ms == 3900


def test_history_undo_redo_checkpoint(tmp_path):
    ws = Workspace(tmp_path)
    p = ws.create("x")
    base = _plan([_clip(1, 0, 10000)]).model_copy(update={"project_id": p.id})
    p.commit_plan(base, "start", "ai")
    p.commit_plan(base.model_copy(update={"title": "two"}), "two", "user")
    ck = p.checkpoint("here")
    p.commit_plan(base.model_copy(update={"title": "three"}), "three", "user")
    assert p.undo().title == "two" and p.undo().title == ""
    assert p.undo() is None and p.redo().title == "two"
    p.commit_plan(base.model_copy(update={"title": "branch"}), "branch", "user")
    assert not p.history()["can_redo"]  # new edit drops the redo tail
    assert p.restore_checkpoint(ck).title == "two"


def test_paths_cannot_escape_project(tmp_path):
    p = Workspace(tmp_path).create("x")
    with pytest.raises(PathEscape):
        p.resolve("../../etc/passwd")
    with pytest.raises(PathEscape):
        Workspace(tmp_path).open("../evil")
    assert safe_filename("../../a b$.mp4") == "a b_.mp4"

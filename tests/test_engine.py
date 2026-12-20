import json, os, shutil, subprocess, sys, threading, time
from pathlib import Path

import pytest

from fake_agents import make_agent, registry_of, run_plan
from cutcraft.agents.base import AgentOutput
from cutcraft.agents.registry import AgentRegistry, ManifestError, get_registry
from cutcraft.config import Settings
from cutcraft.core import ops
from cutcraft.core.contracts import AgentManifest
from cutcraft.core.ops import OpContext, OpError, ToolBeltViolation
from cutcraft.core.schemas import Clip, EditPlan, ScopeRef, SoundItem, Overlay, SCHEMA_VERSION, SCHEMA_VERSION_V3
from cutcraft.core.store import Workspace, JobDB
from cutcraft.core.txn import BatchError, LockViolation, execute_batch, find_lock_violations, plan_diff
from cutcraft.events.reducer import reduce_events, view_from_snapshot, view_projection
from cutcraft.orchestrator.constraints import PlanValidationError, validate_run_plan
from cutcraft.runs.engine import Engine, EngineBusy
from cutcraft.runs.store import RunStore


def mk(tmp_path, reg, **kw):
    ws = Workspace(tmp_path / "ws")
    eng = Engine(ws, RunStore(tmp_path / "ws" / "c.db"), reg, Settings(home=tmp_path / "ws"), kw.pop("jobs", None), **kw)
    return ws, eng


def plan3():
    return EditPlan(project_id="p", clips=[Clip(id=f"c{i}", asset_id="a", src_in_ms=i * 10000, src_out_ms=i * 10000 + 8000) for i in range(3)])


def ctx(actor="ai"):
    from cutcraft.core.schemas import MediaAsset
    a = MediaAsset(asset_id="a", original_filename="x.mp4", relative_path="x", sha256="0", duration_ms=60000, width=1280, height=720, has_audio=True)
    s = MediaAsset(asset_id="s", original_filename="sfx_pop.wav", relative_path="y", sha256="1", duration_ms=2000, role="sfx", has_audio=True, has_video=False)
    return OpContext(assets={"a": a, "s": s}, actor=actor, agent_id="test", task_id="t", run_id="r")


# ============================================================================================ manifests / registry
def test_real_registry_has_all_phase0_agents_and_valid_manifests():
    reg = get_registry()
    assert set(reg.agents) == {"intake", "audio_analyst", "visual_analyst", "transcriber", "story_editor", "fine_cutter", "assembler", "framer", "captioner", "mixer", "renderer", "qa",
                               "colorist", "motion_editor", "graphics_designer", "dialogue_engineer", "sound_designer"}
    for a in reg.agents.values():
        assert (a.root / "skill.md").exists() and (a.root / "rules.yaml").exists() and a.skill and a.rules
        assert a.manifest.mutates_plan == bool(a.manifest.ops)


@pytest.mark.parametrize("bad", [{"tools": ["rm_everything"]}, {"ops": ["format_disk"], "mutates_plan": True}, {"gates": ["made_up_gate"]}])
def test_manifest_naming_unknown_things_is_refused_at_startup(bad):
    base = dict(id="x", version="1", role="x", kind="deterministic", resource_class="light", mutates_plan=False, tools=[], ops=[], gates=[])
    with pytest.raises(ManifestError, match="unknown"):
        AgentRegistry.validate_manifest(AgentManifest.model_validate({**base, **bad}))


def test_manifest_with_ops_must_declare_mutation():
    with pytest.raises(Exception, match="mutates_plan"):
        AgentManifest(id="x", version="1", role="x", kind="deterministic", resource_class="light", mutates_plan=False, ops=["set_title"])


# ============================================================================================ constraints (Master validator)
def _tasks(reg, spec):
    return run_plan(reg, spec)


def test_validator_enforces_ordering_rules():
    reg = registry_of(make_agent("story_editor", mutates=True, ops=["set_title"]), make_agent("captioner", mutates=True, ops=["set_title"]), make_agent("mixer", mutates=True, ops=["set_title"]),
                      make_agent("renderer"), make_agent("qa"), make_agent("transcriber"))
    known = set(reg.agents)
    validate_run_plan(_tasks(reg, [("a", "transcriber", []), ("b", "story_editor", ["a"]), ("c", "captioner", ["b"]), ("d", "mixer", ["c"]), ("e", "renderer", ["d"]), ("f", "qa", ["e"])]), known)
    cases = {
        "single-writer": [("b", "story_editor", []), ("c", "captioner", [])],
        "render before edit": [("b", "story_editor", []), ("e", "renderer", []), ("c", "captioner", ["b"])],
        "qa not last": [("e", "renderer", []), ("f", "qa", ["e"]), ("g", "captioner", ["f"])],
        "qa needs render": [("f", "qa", [])],
        "mixer before story": [("m", "mixer", []), ("b", "story_editor", ["m"])],
        "cycle": [("a", "transcriber", ["b"]), ("b", "renderer", ["a"])],
        "unknown dep": [("a", "transcriber", ["zzz"])],
    }
    for name, spec in cases.items():
        with pytest.raises(PlanValidationError):
            validate_run_plan(_tasks(reg, spec), known)


# ============================================================================================ atomic batches, dry run, tool belt
def test_batch_is_all_or_nothing_and_reports_the_failing_op():
    p = plan3()
    before = p.model_dump()
    batch = [{"tool": "set_title", "params": {"title": "x"}}, {"tool": "set_speed", "params": {"clip_id": "c1", "speed": 1.25}}, {"tool": "trim_clip", "params": {"clip_id": "nope", "src_out_ms": 9000}}]
    with pytest.raises(BatchError) as e:
        execute_batch(p, batch, ctx())
    assert e.value.index == 2 and "no clip" in str(e.value)
    assert p.model_dump() == before  # the original plan object is untouched


def test_dry_run_returns_a_reviewable_diff_without_changing_anything():
    p = plan3()
    res = execute_batch(p, [{"tool": "set_speed", "params": {"clip_id": "c1", "speed": 1.5}}, {"tool": "delete_clip", "params": {"clip_id": "c2"}}, {"tool": "set_title", "params": {"title": "New"}}], ctx())
    assert any("removes 1 clip" in d for d in res.diff) and any("changes clip" in d and "speed" in d for d in res.diff) and any("New" in d for d in res.diff)
    assert [a.name for a in res.applied] == ["set_speed", "delete_clip", "set_title"] and res.applied[0].targets == ["c1"]
    assert len(p.clips) == 3 and p.title == ""


def test_op_outside_the_agents_allow_list_is_rejected():
    with pytest.raises(ToolBeltViolation, match="not in this agent's tool belt"):
        execute_batch(plan3(), [{"tool": "delete_clip", "params": {"clip_id": "c1"}}], ctx(), allowed_ops={"set_title"})


# ============================================================================================ locks (scope-aware)
def _locked(p, **scope):
    new, *_ = ops.execute(p, "add_lock", {"scope": scope, "reason": "t"}, ctx("user"))
    return new


@pytest.mark.parametrize("scope,batch,ok_batch", [
    ({"kind": "clip", "clip_ids": ["c1"]}, [{"tool": "set_speed", "params": {"clip_id": "c1", "speed": 1.2}}], [{"tool": "set_speed", "params": {"clip_id": "c0", "speed": 1.2}}]),
    ({"kind": "clip", "clip_ids": ["c1"]}, [{"tool": "delete_clip", "params": {"clip_id": "c1"}}], [{"tool": "delete_clip", "params": {"clip_id": "c2"}}]),
    ({"kind": "time_range", "start_ms": 9000, "end_ms": 15000}, [{"tool": "trim_clip", "params": {"clip_id": "c1", "src_in_ms": 10500}}], [{"tool": "trim_clip", "params": {"clip_id": "c2", "src_in_ms": 20500}}]),
    ({"kind": "track", "track": "captions"}, [{"tool": "set_caption_style", "params": {"size": 100}}], [{"tool": "set_audio_mix", "params": {"music_gain_db": -20}}]),
    ({"kind": "track", "track": "music"}, [{"tool": "set_audio_mix", "params": {"music_gain_db": -20}}], [{"tool": "set_caption_style", "params": {"size": 100}}]),
    ({"kind": "track", "track": "video"}, [{"tool": "move_clip", "params": {"clip_id": "c0", "to_index": 2}}], [{"tool": "set_caption_style", "params": {"size": 100}}]),
    ({"kind": "track", "track": "dialogue"}, [{"tool": "set_clip_audio", "params": {"clip_id": "c2", "fx": "radio"}}], [{"tool": "set_clip_speed" if False else "set_speed", "params": {"clip_id": "c2", "speed": 1.1}}]),
    ({"kind": "whole"}, [{"tool": "set_title", "params": {"title": "x"}}], []),
])
def test_agents_cannot_touch_locked_scopes_but_the_user_can(scope, batch, ok_batch):
    p = _locked(plan3(), **scope)
    with pytest.raises(LockViolation):
        execute_batch(p, batch, ctx("ai"))
    execute_batch(p, batch, ctx("user"))  # the user is never blocked by their own lock
    if ok_batch:
        execute_batch(p, ok_batch, ctx("ai"))  # ... and unrelated parts stay editable by agents


def test_element_lock_on_a_sound_and_title():
    p = plan3()
    p, *_ = ops.execute(p, "add_sound", {"asset_id": "s", "start_ms": 1000}, ctx("user"))
    p, *_ = ops.execute(p, "add_overlay", {"text": "Hello"}, ctx("user"))
    sid, oid = p.sounds[0].id, p.overlays[0].id
    for typ, eid, bad in (("sound", sid, {"tool": "update_sound", "params": {"sound_id": sid, "gain_db": -1}}), ("overlay", oid, {"tool": "update_overlay", "params": {"overlay_id": oid, "text": "No"}})):
        q = _locked(p, kind="element", element_type=typ, element_id=eid)
        with pytest.raises(LockViolation):
            execute_batch(q, [bad], ctx("ai"))
    assert find_lock_violations(p, p) == []


# ============================================================================================ scheduler rules
def _timeline():
    spans, lock = [], threading.Lock()

    def work(name, sec=0.25):
        def f(ctx):
            t0 = time.time()
            time.sleep(sec)
            with lock:
                spans.append((name, t0, time.time()))
            return AgentOutput()
        return f
    return spans, work


def _overlaps(a, b):
    return a[1] < b[2] - 0.02 and b[1] < a[2] - 0.02


def test_single_writer_and_resource_classes_under_parallel_analysis(tmp_path):
    spans, work = _timeline()
    reg = registry_of(make_agent("h1", rc="cpu_heavy", run=work("h1")), make_agent("h2", rc="cpu_heavy", run=work("h2")), make_agent("l1", rc="light", run=work("l1")), make_agent("l2", rc="light", run=work("l2")),
                      make_agent("w1", mutates=True, ops=["set_title"], run=work("w1")), make_agent("w2", mutates=True, ops=["set_title"], run=work("w2")))
    ws, eng = mk(tmp_path, reg, parallel_read_only=True)
    p = ws.create("x")
    rid = eng.start(p.id, run_plan(reg, [("a", "h1", []), ("b", "h2", []), ("c", "l1", []), ("d", "l2", []), ("e", "w1", ["a", "b", "c", "d"]), ("f", "w2", ["e"])]))
    assert eng.wait(rid, 30)["status"] == "completed"
    by = {n: (n, s, e) for n, s, e in spans}
    assert not _overlaps(by["h1"], by["h2"])                    # cpu_heavy cap = 1 even though both were ready together
    assert _overlaps(by["l1"], by["l2"]) or _overlaps(by["l1"], by["h1"]) or _overlaps(by["l2"], by["h1"])  # light work does run in parallel
    for w in ("w1", "w2"):                                        # a mutating task never overlaps anything
        assert all(not _overlaps(by[w], by[o]) for o in by if o != w)


def test_serial_mode_runs_one_task_at_a_time(tmp_path):
    spans, work = _timeline()
    reg = registry_of(*(make_agent(n, run=work(n, 0.15)) for n in ("a", "b", "c")))
    ws, eng = mk(tmp_path, reg, parallel_read_only=False)
    rid = eng.start(ws.create("x").id, run_plan(reg, [("1", "a", []), ("2", "b", []), ("3", "c", [])]))
    assert eng.wait(rid, 30)["status"] == "completed"
    assert all(not _overlaps(x, y) for i, x in enumerate(spans) for y in spans[i + 1:])


def test_only_one_active_run_per_project(tmp_path):
    reg = registry_of(make_agent("slow", run=lambda c: (time.sleep(0.6), AgentOutput())[1]))
    ws, eng = mk(tmp_path, reg)
    p = ws.create("x")
    rid = eng.start(p.id, run_plan(reg, [("1", "slow", [])]))
    with pytest.raises(EngineBusy):
        eng.start(p.id, run_plan(reg, [("1", "slow", [])]))
    assert eng.wait(rid, 20)["status"] == "completed"
    eng.start(p.id, run_plan(reg, [("1", "slow", [])]))  # allowed again once the first finished


# ============================================================================================ gates, retry, fallback, failure
def test_gate_failure_feeds_back_and_the_retry_passes(tmp_path):
    seen = []

    def run(c):
        seen.append(list(c.feedback))
        return AgentOutput(data={"ok": c.attempt > 1, "why": "first try is bad"})
    reg = registry_of(make_agent("flaky", run=run))
    ws, eng = mk(tmp_path, reg)
    rid = eng.start(ws.create("x").id, run_plan(reg, [("1", "flaky", [])]))
    assert eng.wait(rid, 20)["status"] == "completed"
    t = eng.store.get_task(rid, "1")
    assert t["attempts"] == 2 and seen[0] == [] and seen[1][0]["gate"] == "t_data_ok" and seen[1][0]["detail"] == "first try is bad"
    assert [a["status"] for a in eng.store.attempts(rid, "1")] == ["failed", "passed"]


def test_fallback_runs_after_retries_are_exhausted(tmp_path):
    reg = registry_of(make_agent("needs_fb", fallback="rules", run=lambda c: AgentOutput(data={"ok": c.use_fallback, "why": "model unusable"})))
    ws, eng = mk(tmp_path, reg)
    rid = eng.start(ws.create("x").id, run_plan(reg, [("1", "needs_fb", [])]))
    assert eng.wait(rid, 20)["status"] == "completed"
    t = eng.store.get_task(rid, "1")
    assert t["result"]["used_fallback"] is True and t["attempts"] == 3
    assert any(e["type"] == "task.retrying" and e["data"]["strategy"] == "fallback" for e in eng.store.events(rid))


def test_exhausted_task_fails_the_run_into_awaiting_user_and_retry_or_skip_resumes(tmp_path):
    state = {"fix": False}
    reg = registry_of(make_agent("bad", run=lambda c: AgentOutput(data={"ok": state["fix"], "why": "broken"})), make_agent("after"))
    ws, eng = mk(tmp_path, reg)
    rid = eng.start(ws.create("x").id, run_plan(reg, [("1", "bad", []), ("2", "after", ["1"])]))
    r = eng.wait(rid, 20)
    assert r["status"] == "awaiting_user" and eng.store.get_task(rid, "1")["status"] == "failed" and eng.store.get_task(rid, "2")["status"] == "queued"
    assert "t_data_ok" in eng.store.get_task(rid, "1")["message"]
    state["fix"] = True
    eng.retry(rid, "1")
    assert eng.wait(rid, 20, until=("completed",))["status"] == "completed"
    assert eng.store.get_task(rid, "1")["attempts"] == 3  # the retry got a fresh attempt budget
    # skip path
    state["fix"] = False
    ws2, eng2 = mk(tmp_path / "b", reg)
    rid2 = eng2.start(ws2.create("y").id, run_plan(reg, [("1", "bad", []), ("2", "after", ["1"])]))
    eng2.wait(rid2, 20)
    eng2.skip(rid2, "1")
    assert eng2.wait(rid2, 20, until=("completed",))["status"] == "completed" and eng2.store.get_task(rid2, "2")["status"] == "done"


def test_should_gates_warn_but_do_not_block(tmp_path):
    reg = registry_of(make_agent("soft", gates=("t_pass", {"name": "t_should", "severity": "SHOULD"})))
    ws, eng = mk(tmp_path, reg)
    rid = eng.start(ws.create("x").id, run_plan(reg, [("1", "soft", [])]))
    assert eng.wait(rid, 20)["status"] == "completed"
    r = eng.store.get_task(rid, "1")["result"]
    assert any("t_should" in w for w in r["warnings"]) and [g["status"] for g in r["gates"]] == ["passed", "failed"]


def test_agent_using_a_tool_or_op_outside_its_belt_fails_cleanly_and_changes_nothing(tmp_path):
    reg = registry_of(
        make_agent("snoop", tools=["probe_asset"], run=lambda c: AgentOutput(data={"x": c.toolbelt.call("render_video", kind="preview")})),
        make_agent("greedy", mutates=True, ops=["set_title"], run=lambda c: AgentOutput(ops=[{"tool": "delete_clip", "params": {"clip_id": "c0"}}])))
    ws, eng = mk(tmp_path, reg)
    p = ws.create("x")
    p.commit_plan(plan3().model_copy(update={"project_id": p.id}), "base", "user")
    rev = p.current_revision()
    for agent, msg in (("snoop", "may not use tool"), ("greedy", "not in this agent's tool belt")):
        rid = eng.start(p.id, run_plan(reg, [("1", agent, [])]))
        assert eng.wait(rid, 20)["status"] == "awaiting_user"
        assert msg in eng.store.get_task(rid, "1")["message"]
        eng.cancel(rid)
        eng.wait(rid, 20, until=("cancelled",))
    assert p.current_revision() == rev and len(p.plan().clips) == 3


def test_agent_with_an_unknown_tool_param_or_foreign_asset_is_refused(tmp_path):
    from cutcraft.tools.registry import ToolBelt
    ws = Workspace(tmp_path / "w")
    p = ws.create("x")
    belt = ToolBelt("a", ["probe_asset", "transcribe"], p)
    with pytest.raises(ToolBeltViolation, match="not part of this project"):
        belt.call("probe_asset", asset_id="asset_other_project")
    with pytest.raises(ToolBeltViolation, match="invalid parameters"):
        belt.call("probe_asset", asset_id="x", shell="rm -rf /")


# ============================================================================================ proposals / approvals / provenance / rebase
def _mutator(title="Agent title"):
    return make_agent("writer", mutates=True, ops=["set_title", "set_caption_style"], gates=("t_pass", "locked_regions_untouched"), run=lambda c: AgentOutput(ops=[{"tool": "set_title", "params": {"title": title}}], decision_notes=["wrote the title"]))


def _project(ws):
    from cutcraft.core.schemas import MediaAsset
    p = ws.create("x")
    p.put_asset(MediaAsset(asset_id="a", original_filename="x.mp4", relative_path="assets/originals/x.mp4", sha256="0", duration_ms=60000, width=1280, height=720, has_audio=True))
    p.commit_plan(plan3().model_copy(update={"project_id": p.id}), "base", "user")
    return p


def test_applied_edits_carry_provenance_and_become_one_undo_step(tmp_path):
    reg = registry_of(_mutator())
    ws, eng = mk(tmp_path, reg)
    p = _project(ws)
    rid = eng.start(p.id, run_plan(reg, [("w", "writer", [])]))
    assert eng.wait(rid, 20)["status"] == "completed"
    h = p.history()["entries"][-1]
    assert h["agent"] == "writer" and h["task_id"] == "w" and h["run_id"] == rid and h["actor"] == "ai" and p.plan().title == "Agent title"
    ev = [e for e in eng.store.events(rid) if e["type"] == "op.applied"][0]["data"]
    assert ev["name"] == "set_title" and ev["revision"] == p.current_revision()
    p.undo()
    assert p.plan().title == ""


def test_review_before_holds_the_plan_until_approved(tmp_path):
    reg = registry_of(_mutator("Proposed"))
    ws, eng = mk(tmp_path, reg)
    p = _project(ws)
    rid = eng.start(p.id, run_plan(reg, [("w", "writer", [], {"approval": "before"})]))
    assert eng.wait(rid, 20)["status"] == "awaiting_user"
    assert p.plan().title == "" and eng.store.get_task(rid, "w")["status"] == "awaiting_approval"
    prop = [e for e in eng.store.events(rid) if e["type"] == "op.proposed"][0]["data"]
    assert any("Proposed" in d for d in prop["diff"])
    eng.approve(rid, "w")
    assert eng.wait(rid, 20, until=("completed",))["status"] == "completed" and p.plan().title == "Proposed"


def test_rejecting_a_proposal_cancels_the_run_and_changes_nothing(tmp_path):
    reg = registry_of(_mutator("Nope"))
    ws, eng = mk(tmp_path, reg)
    p = _project(ws)
    rid = eng.start(p.id, run_plan(reg, [("w", "writer", [], {"approval": "before"})]))
    eng.wait(rid, 20)
    eng.reject(rid, "w")
    assert eng.wait(rid, 20, until=("cancelled",))["status"] == "cancelled" and p.plan().title == ""


def test_review_after_applies_then_holds_and_reject_reverts(tmp_path):
    reg = registry_of(_mutator("Applied"))
    ws, eng = mk(tmp_path, reg)
    p = _project(ws)
    rid = eng.start(p.id, run_plan(reg, [("w", "writer", [], {"approval": "after"})]))
    assert eng.wait(rid, 20)["status"] == "awaiting_user" and p.plan().title == "Applied"
    eng.reject(rid, "w")
    eng.wait(rid, 20, until=("cancelled",))
    assert p.plan().title == ""
    rid2 = eng.start(p.id, run_plan(reg, [("w", "writer", [], {"approval": "after"})]))
    eng.wait(rid2, 20)
    eng.approve(rid2, "w")
    assert eng.wait(rid2, 20, until=("completed",))["status"] == "completed" and p.plan().title == "Applied"
    assert eng.store.get_task(rid2, "w")["result"]["ops_applied"][0]["name"] == "set_title"


def test_revert_last_task_but_not_an_older_one(tmp_path):
    reg = registry_of(make_agent("w1", mutates=True, ops=["set_title"], gates=("t_pass",), run=lambda c: AgentOutput(ops=[{"tool": "set_title", "params": {"title": "One"}}])),
                      make_agent("w2", mutates=True, ops=["set_title"], gates=("t_pass",), run=lambda c: AgentOutput(ops=[{"tool": "set_title", "params": {"title": "Two"}}])))
    ws, eng = mk(tmp_path, reg)
    p = _project(ws)
    rid = eng.start(p.id, run_plan(reg, [("a", "w1", []), ("b", "w2", ["a"])]))
    eng.wait(rid, 20)
    with pytest.raises(ValueError, match="later edits exist"):
        eng.revert_task(rid, "a")
    eng.revert_task(rid, "b")
    assert p.plan().title == "One"
    eng.revert_task(rid, "a")
    assert p.plan().title == ""


def test_user_edit_made_while_an_agent_works_is_preserved_not_overwritten(tmp_path):
    gate_open = threading.Event()

    def slow(c):
        gate_open.wait(10)
        return AgentOutput(ops=[{"tool": "set_title", "params": {"title": "From agent"}}])
    reg = registry_of(make_agent("slowwriter", mutates=True, ops=["set_title"], gates=("t_pass",), run=slow))
    ws, eng = mk(tmp_path, reg)
    p = _project(ws)
    rid = eng.start(p.id, run_plan(reg, [("w", "slowwriter", [])]))
    time.sleep(0.4)
    from cutcraft.brain.planner import make_ctx
    new, *_ = ops.execute(p.plan(), "set_caption_style", {"size": 120}, make_ctx(p, "user"))
    p.commit_plan(new, "user edit", "user")
    gate_open.set()
    assert eng.wait(rid, 20)["status"] == "completed"
    q = p.plan()
    assert q.title == "From agent" and q.captions.size == 120  # both changes survive


# ============================================================================================ cancel / timeout / pause
def _loop(ctx):
    for i in range(400):
        ctx.progress("work", i / 400, "working")
        time.sleep(0.02)
    return AgentOutput()


def test_cancel_stops_a_running_task_and_cancels_the_rest(tmp_path):
    reg = registry_of(make_agent("loop", run=_loop), make_agent("next"))
    ws, eng = mk(tmp_path, reg)
    rid = eng.start(ws.create("x").id, run_plan(reg, [("1", "loop", []), ("2", "next", ["1"])]))
    time.sleep(0.5)
    t0 = time.time()
    eng.cancel(rid)
    assert eng.wait(rid, 10, until=("cancelled",))["status"] == "cancelled" and time.time() - t0 < 3
    assert {t["task_id"]: t["status"] for t in eng.store.tasks(rid)} == {"1": "cancelled", "2": "cancelled"}


def test_task_timeout_fails_the_task_with_a_clear_reason(tmp_path):
    reg = registry_of(make_agent("hang", run=_loop))
    ws, eng = mk(tmp_path, reg)
    rid = eng.start(ws.create("x").id, run_plan(reg, [("1", "hang", [], {"timeout_s": 1, "max_attempts": 1})]))
    assert eng.wait(rid, 20)["status"] == "awaiting_user"
    assert "timed out" in eng.store.get_task(rid, "1")["message"]


def test_pause_holds_new_tasks_and_resume_continues(tmp_path):
    spans, work = _timeline()
    reg = registry_of(*(make_agent(n, run=work(n, 0.3)) for n in ("a", "b", "c")))
    ws, eng = mk(tmp_path, reg)
    rid = eng.start(ws.create("x").id, run_plan(reg, [("1", "a", []), ("2", "b", ["1"]), ("3", "c", ["2"])]))
    time.sleep(0.15)
    eng.pause(rid)
    time.sleep(1.2)
    done = [t["task_id"] for t in eng.store.tasks(rid) if t["status"] == "done"]
    assert eng.store.get_run(rid)["status"] == "paused" and done == ["1"]  # the in-flight task finished; nothing new started
    eng.resume(rid)
    assert eng.wait(rid, 20, until=("completed",))["status"] == "completed"


# ============================================================================================ recovery (real SIGKILL)
def test_kill_and_restart_resumes_without_redoing_finished_work(tmp_path):
    home, count = tmp_path / "ws", tmp_path / "counts"
    home.mkdir(); count.mkdir()
    child = subprocess.Popen([sys.executable, str(Path(__file__).parent / "_engine_kill.py"), str(home), str(count)], env={**os.environ, "PYTHONPATH": str(Path(__file__).parent.parent)})
    try:
        t0 = time.time()
        while time.time() - t0 < 30:
            if (home / "rid.txt").exists() and (count / "slow.log").exists():
                break
            time.sleep(0.1)
        else:
            pytest.fail("child never reached the slow task")
        time.sleep(0.3)
    finally:
        child.kill()  # SIGKILL on POSIX; TerminateProcess on Windows (no SIGKILL there)
        child.wait()
    rid = (home / "rid.txt").read_text()
    st = RunStore(home / "c.db")
    assert st.get_run(rid)["status"] == "running" and st.get_task(rid, "t1")["status"] == "done" and st.get_task(rid, "t2")["status"] == "running"

    def fast(name):
        def f(ctx):
            with open(count / f"{name}.log", "a") as fh: fh.write("x\n")
            return AgentOutput(decision_notes=[name])
        return f
    reg = registry_of(*(make_agent(n, run=fast(n)) for n in ("first", "slow", "last")))
    eng = Engine(Workspace(home), st, reg, Settings(home=home))
    assert eng.recover() == [rid]
    assert eng.wait(rid, 20, until=("completed",))["status"] == "completed"
    assert (count / "first.log").read_text().count("x") == 1          # finished work was NOT redone
    assert (count / "last.log").read_text().count("x") == 1
    tasks = {t["task_id"]: t for t in st.tasks(rid)}
    assert tasks["t2"]["attempts"] == 2 and all(t["status"] == "done" for t in tasks.values())
    types = [e["type"] for e in st.events(rid)]
    assert "run.recovered" in types and types.count("task.done") == 3
    assert view_projection(reduce_events(st.events(rid, 0, 10000)))["tasks"]["t2"]["status"] == "done"  # the log still replays to the true state


# ============================================================================================ migration
def test_old_plan_files_migrate_with_a_backup(tmp_path):
    ws = Workspace(tmp_path / "w")
    p = ws.create("x")
    d = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=3000)]).model_dump()
    d["schema_version"] = "1.0"
    d.pop("locks")
    (p.root / "editplan.json").write_text(json.dumps(d))
    plan = p.plan()
    assert plan.schema_version == SCHEMA_VERSION and plan.locks == [] and plan.word_fixes == [] and plan.clips[0].crop.path == []
    # flag is now on by default: the 1.0 file migrates the full chain to v3 (3.1) with a v3 backup
    assert (p.root / "editplan.pre-3.0.bak.json").exists() and json.loads((p.root / "editplan.json").read_text())["schema_version"] == SCHEMA_VERSION_V3
    d["schema_version"] = "9.9"
    (p.root / "editplan.json").write_text(json.dumps(d))
    with pytest.raises(ValueError, match="understands up to"):
        p.plan()

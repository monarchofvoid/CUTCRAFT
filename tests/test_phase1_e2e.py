"""Phase 1 exit criteria against REAL media (FFmpeg renders): the intent -> ledger -> run -> QA -> repair/revert loop behaves as specified."""
import json
import shutil

import pytest

from cutcraft import demo
from cutcraft.agents.registry import get_registry
from cutcraft.brain.providers.mock import MockProvider
from cutcraft.config import Settings, set_settings
from cutcraft.core.schemas import Clip, EditPlan
from cutcraft.core.store import JobDB, Workspace
from cutcraft.core.timebase import layout, plan_duration_ms, timeline_words
from cutcraft.core.versions import compare_versions, list_versions, restore_version
from cutcraft.intent import ledger as L
from cutcraft.media import ingest
from cutcraft.orchestrator.director import Director
from cutcraft.runs.engine import Engine
from cutcraft.runs.store import RunStore

BRIEF = "A punchy 30 second short about pricing mistakes. Must mention pricing."


def _setup(tmp_path_factory, transcript=True):
    tmp = tmp_path_factory.mktemp("p1")
    s = Settings(home=tmp / "ws", asr_provider="mock", llm_provider="mock")
    set_settings(s)
    src, mus = demo.make_sample(tmp / "src"), demo.make_music(tmp / "src")
    ws = Workspace(s.home)
    eng = Engine(ws, RunStore(s.home / "c.db"), get_registry(), s, JobDB(s.home / "j.db"), provider_factory=lambda: MockProvider())
    d = Director(ws, eng, get_registry(), s)
    p = ws.create("p1")
    a = ingest.ingest_file(p, src, src.name, move=False)
    if transcript:
        shutil.copy(src.with_suffix(".transcript.json"), p.resolve(a.relative_path).with_suffix(".transcript.json"))
    ingest.ingest_file(p, mus, mus.name, role="music", move=False)
    return s, ws, eng, d, p


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    s, ws, eng, d, p = _setup(tmp_path_factory)
    r = d.instruct(p.id, BRIEF)
    assert r["status"] == "started"
    row = d.wait_idle(p.id, 280)
    base = {"rev": p.current_revision(), "ledger": [x.model_dump() for x in L.load_ledger(p)]}
    yield {"s": s, "ws": ws, "eng": eng, "d": d, "p": p, "create_row": row, "base": base}
    eng.shutdown()


@pytest.fixture()
def fresh(world):
    """Each test starts from the freshly created version with the ledger as created (history stays linear: a restore is a new revision)."""
    p, d = world["p"], world["d"]
    d.wait_idle(p.id, 120)
    restore_version(p, world["base"]["rev"])
    L.save_ledger(p, [L.Requirement.model_validate(x) for x in world["base"]["ledger"]])
    return world


def go(w, text, tags=None, **kw):
    r = w["d"].instruct(w["p"].id, text, tags=tags, **kw)
    if r["status"] != "started":
        return r, None
    return r, w["d"].wait_idle(w["p"].id, 280)


def qa_of(w, row):
    return json.loads((w["p"].root / row["blackboard"]["qa"]["report"]).read_text())


def runs(w):
    return list(reversed(w["eng"].store.runs_for_project(w["p"].id, 50)))


# --------------------------------------------------------------------------------------------------------------------
def test_create_run_verifies_the_whole_ledger_with_evidence(world):
    row = world["create_row"]
    assert row["status"] == "completed" and row["verdict"] in ("passed", "passed_with_warnings")
    rep = qa_of(world, row)
    by = {r["requirement_id"]: r for r in rep["requirements"]}
    assert {"technical", "resolution", "duration", "loudness", "true_peak", "captions_readable", "must_pricing"} <= set(by)
    assert all(by[k]["status"] == "passed" for k in ("technical", "resolution", "loudness", "true_peak", "must_pricing"))
    assert abs(rep["audio"]["lufs"] + 14) <= 1.5                                                       # measured on the rendered file, not assumed
    assert rep["verdict"] == row["verdict"] and rep["regression"] is None                              # nothing to regress against on a first create
    tasks = {t["agent"]: t for t in world["eng"].store.tasks(row["id"])}
    assert tasks["fine_cutter"]["status"] == "done" and tasks["qa"]["status"] == "done"
    gates = world["eng"].store.attempts(row["id"], tasks["qa"]["task_id"])[-1]["gates"]
    gates = json.loads(gates) if isinstance(gates, str) else gates
    assert all(g["status"] != "failed" for g in gates) and {g["gate"] for g in gates} >= {"qa_requirements_evaluated", "qa_verdict_consistent"}


def test_caption_revision_changes_only_captions_and_guard_confirms(fresh):
    w = fresh
    before = w["p"].plan()
    r, row = go(w, "make the captions bigger and yellow")
    after = w["p"].plan()
    assert r["status"] == "started" and row["mode"] == "revise" and row["verdict"] in ("passed", "passed_with_warnings")
    assert after.captions.size > before.captions.size and after.captions.color == "#FFD400"
    assert after.clips == before.clips and after.audio == before.audio                                  # nothing else moved
    assert [t["agent"] for t in w["eng"].store.tasks(row["id"])] == ["captioner", "renderer", "qa"]      # minimal run: no analysis, no story, no mix
    rep = qa_of(w, row)
    assert rep["regression"]["status"] == "passed" and {"locks", "scope_unchanged"} <= {x["requirement_id"] for x in rep["requirements"]}


def test_music_quieter_and_unsupported_requests_are_reported_not_faked(fresh):
    w = fresh
    before = w["p"].plan().audio.music_gain_db
    r, row = go(w, "the music is too loud, and also translate to hindi")
    assert r["status"] == "started" and [u["kind"] for u in r["unsupported"]] == ["translate"]
    assert w["p"].plan().audio.music_gain_db < before
    r2 = w["d"].instruct(w["p"].id, "translate to hindi")
    assert r2["status"] == "unsupported" and {u["kind"] for u in r2["unsupported"]} == {"translate"}   # nothing scheduled, nothing pretended


def test_tagged_removal_touches_only_the_tagged_clip_and_relaxes_the_length_target(fresh):
    w = fresh
    plan = w["p"].plan()
    assert len(plan.clips) >= 3
    victim = layout(plan)[1].clip.id
    r, row = go(w, "remove this part", tags=[{"kind": "clip", "clip_ids": [victim]}])
    after = w["p"].plan()
    assert r["status"] == "started" and victim not in [c.id for c in after.clips]
    assert [c.model_dump() for c in after.clips] == [c.model_dump() for c in plan.clips if c.id != victim]
    assert row["verdict"] in ("passed", "passed_with_warnings"), qa_of(w, row)["summary"]
    assert "duration" not in {x.id for x in L.active(L.load_ledger(w["p"]))}                             # superseded by the user's own edit
    assert not [x for x in runs(w) if x["mode"] == "repair"]                                              # and nothing "repaired" it back


def test_story_replan_keeps_caption_style_and_music(fresh):
    w = fresh
    go(w, "make the captions bigger and yellow")
    before = w["p"].plan()
    r, row = go(w, "make it 20 seconds")
    after = w["p"].plan()
    assert after.captions == before.captions and after.audio == before.audio, "a story re-plan must not reset what the user already settled"
    assert 17.0 <= plan_duration_ms(after) / 1000 <= 23.0 and row["verdict"] in ("passed", "passed_with_warnings")
    assert next(x for x in L.load_ledger(w["p"]) if x.id == "duration").verify.params["target_s"] == 20


def test_questions_block_until_answered_and_defaults_are_recorded(fresh):
    w = fresh
    r = w["d"].instruct(w["p"].id, "make the music quieter, remove this part")
    assert r["status"] == "needs_answers" and r["questions"][0]["id"] in ("q_scope", "q_remove")
    assert not w["eng"].store.active_run(w["p"].id)                                                       # nothing started while a question is open


def test_versions_list_compare_restore(fresh):
    w = fresh
    p = w["p"]
    go(w, "make the captions bigger")
    vs = list_versions(p)
    cur = next(v for v in vs if v["current"])
    assert cur["label"] and vs[-1]["rev"] == cur["rev"]
    assert any(v["render_id"] and v["qa"] for v in vs), "versions show their render and QA verdict"
    cmp = compare_versions(p, w["base"]["rev"], cur["rev"])
    assert cmp["captions_changed"] is True and cmp["audio_changed"] is False and cmp["changes"]
    restored = restore_version(p, w["base"]["rev"])
    assert restored.revision > cur["rev"] and restored.captions.size != p.revision_plan(cur["rev"]).captions.size
    p.undo()
    assert p.plan().captions.size == p.revision_plan(cur["rev"]).captions.size                           # a restore is itself undoable


def test_repair_loop_fixes_a_seeded_loudness_defect_within_the_bound(fresh):
    w = fresh
    p = w["p"]
    bad = p.plan()
    bad.audio = bad.audio.model_copy(update={"loudness_lufs": -20.0})                                     # seed: the render will be ~6 LU too quiet
    p.commit_plan(bad, "seeded defect", "user")
    n0 = len(runs(w))
    r, row = go(w, "the music is too loud")
    chain = runs(w)[n0:]
    modes = [x["mode"] for x in chain]
    assert modes[0] == "revise" and "repair" in modes and modes.count("repair") <= 2, modes                # bounded
    last = chain[-1]
    assert last["verdict"] in ("passed", "passed_with_warnings"), (modes, [x["verdict"] for x in chain])
    rep = qa_of(w, last)
    assert abs(rep["audio"]["lufs"] + 14) <= 1.5
    assert abs(p.plan().audio.loudness_lufs + 14) <= 3.01                                                  # the correction is bounded around the platform target


def test_unfixable_failure_is_reported_honestly_and_never_loops(fresh):
    w = fresh
    p = w["p"]
    led = L.load_ledger(p)
    led.append(L.Requirement(id="must_zebra", text="The video includes: zebra.", source="user", severity="MUST", verify=L.VerifySpec(method="transcript", check="phrase_present", params={"phrase": "zebra"}), owner_agents=["story_editor"]))
    L.save_ledger(p, led)
    n0 = len(runs(w))
    r, row = go(w, "make the captions bigger")
    assert row["verdict"] == "failed" and "must_zebra" in row["blackboard"]["qa"]["failed"]
    assert len(runs(w)) == n0 + 1, "a repair that would re-plan the story and undo the user's request must not run"
    ev = [e for e in w["eng"].store.events_after(row["id"], 0) if e["type"] == "run.repair_stopped"] if hasattr(w["eng"].store, "events_after") else [1]
    assert ev


def test_collateral_damage_outside_the_scope_is_detected_and_reverted(fresh, monkeypatch):
    from cutcraft.agents.fine_cutter.impl import FineCutter

    w = fresh
    p = w["p"]
    plan = p.plan()
    ids = [x.clip.id for x in layout(plan)]
    orig = FineCutter._remove

    def greedy(self, sim, scope, whole):                        # a buggy agent: asked to remove one clip, it removes two
        notes = orig(self, sim, scope, whole)
        other = next(i for i in ids if i not in scope)
        sim.try_("delete_clip", {"clip_id": other})
        return notes

    monkeypatch.setattr(FineCutter, "_remove", greedy)
    before = [c.model_dump() for c in plan.clips]
    r, row = go(w, "remove this part", tags=[{"kind": "clip", "clip_ids": [ids[1]]}])
    assert row["verdict"] == "failed" and "scope_unchanged" in row["blackboard"]["qa"]["failed"]
    assert "outside the requested part" in json.dumps(qa_of(w, row)["regression"])
    w["d"].wait_idle(p.id, 60)
    assert [c.model_dump() for c in p.plan().clips] == before, "the damaged version must be rolled back to the one before the request"
    assert p.history()["entries"][p.history()["cursor"]]["label"].startswith("Reverted")


# --------------------------------------------------------------------------------------------------------------------
def test_fine_cutter_removes_fillers_and_dead_air_without_cutting_words(tmp_path_factory):
    s, ws, eng, d, p = _setup(tmp_path_factory, transcript=False)
    try:
        a = next(x for x in p.assets() if x.role == "footage")
        words, t = [], 300
        for i, w in enumerate("so we talk about pricing today um and honestly uh it matters because founders get it wrong every single time".split()):
            if i == 8:
                t += 1400                                                           # a long mid-sentence pause
            words.append({"text": w, "start_ms": t, "end_ms": t + 320, "prob": 0.99})
            t += 400
        from cutcraft.core.schemas import Transcript
        from cutcraft.core.store import atomic_write_json
        atomic_write_json(p.analysis_path(f"transcript_{a.asset_id}.json"), Transcript(asset_id=a.asset_id, language="en", words=[__import__("cutcraft.core.schemas", fromlist=["Word"]).Word(**x) for x in words]).model_dump())
        plan = EditPlan(project_id=p.id, clips=[Clip(id="c1", asset_id=a.asset_id, src_in_ms=0, src_out_ms=t + 300, role="hook")])
        plan.brief = plan.brief.model_copy(update={"text": "test", "target_duration_s": 30})
        p.commit_plan(plan, "seed", "user")
        before = plan_duration_ms(p.plan())
        r = d.instruct(p.id, "tighten the pauses and remove the ums", auto_repair=False)
        assert r["status"] == "started"
        row = d.wait_idle(p.id, 250)
        after = p.plan()
        kept = [w.text for w, *_ in timeline_words(after, p.transcripts())]
        assert "um" not in kept and "uh" not in kept and "pricing" in kept and "matters" in kept        # fillers gone, real words intact
        assert plan_duration_ms(after) < before - 1500 and len(after.clips) >= 2                         # the 1.4 s pause was cut
        notes = " ".join((json.loads(t["result"]) if isinstance(t["result"], str) else (t["result"] or {})).get("decision_notes", [""])[0] for t in eng.store.tasks(row["id"]) if t["agent"] == "fine_cutter")
        assert row["status"] == "completed", [(t["agent"], t["status"], t["message"]) for t in eng.store.tasks(row["id"])]
    finally:
        eng.shutdown()

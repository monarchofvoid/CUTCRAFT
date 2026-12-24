"""Phase 0 exit criteria against REAL media: the agent run reproduces v0.2, the log replays to the true state, and the API/SSE work."""
import json, shutil, time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cutcraft import demo
from cutcraft.agents.registry import get_registry
from cutcraft.analysis.pipeline import run_analysis
from cutcraft.api.app import create_app
from cutcraft.brain import planner
from cutcraft.brain.providers.mock import MockProvider
from cutcraft.config import Settings
from cutcraft.core.store import JobDB, Workspace
from cutcraft.events.reducer import reduce_events, view_from_snapshot, view_projection
from cutcraft.media import ingest
from cutcraft.orchestrator.master import build_run
from cutcraft.render.ffmpeg_renderer import render
from cutcraft.runs.engine import Engine
from cutcraft.runs.store import RunStore

BRIEF = "A punchy 30 second short about pricing mistakes"


def make_project(ws, src, mus, name, transcript=True):
    p = ws.create(name)
    a = ingest.ingest_file(p, src, src.name, move=False)
    if transcript:
        shutil.copy(src.with_suffix(".transcript.json"), p.resolve(a.relative_path).with_suffix(".transcript.json"))
    ingest.ingest_file(p, mus, mus.name, role="music", move=False)
    return p


def engine_for(tmp, settings, **kw):
    ws = Workspace(settings.home)
    return ws, Engine(ws, RunStore(settings.home / "c.db"), get_registry(), settings, JobDB(settings.home / "j.db"), provider_factory=lambda: MockProvider(), **kw)


def norm_clips(plan):
    # framing (focus/path) is a Phase 2 addition; parity here is about story, timing, tone and transitions
    return [(c.src_in_ms, c.src_out_ms, c.role, c.speed, (c.crop.mode, c.crop.zoom), c.transition_in.model_dump(), c.candidate_id, c.reason, c.fx, c.muted) for c in plan.clips]


def norm_plan(plan, music_ids=()):
    d = plan.model_dump(exclude={"project_id", "revision", "provenance", "clips", "locks", "schema_version"})
    d["audio"] = {**d["audio"], "music_asset_id": bool(d["audio"]["music_asset_id"])}
    return d


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("p0")
    s = Settings(home=tmp / "ws", asr_provider="mock", llm_provider="mock")
    from cutcraft.config import set_settings
    set_settings(s)
    src, mus = demo.make_sample(tmp / "src"), demo.make_music(tmp / "src")
    ws, eng = engine_for(tmp, s)
    legacy, agentic = make_project(ws, src, mus, "legacy"), make_project(ws, src, mus, "agentic")
    run_analysis(legacy)
    lp = planner.generate_plan(legacy, BRIEF, MockProvider())
    lman = render(legacy, lp, "preview")
    rid = eng.start(agentic.id, build_run(agentic, get_registry(), s, brief=BRIEF))
    assert eng.wait(rid, 300)["status"] == "completed"
    return dict(tmp=tmp, s=s, ws=ws, eng=eng, legacy=legacy, agentic=agentic, lp=lp, lman=lman, rid=rid, src=src, mus=mus)


# ---------------------------------------------------------------------------------- exit criterion 1: v0.2 behaviour, visible run
def test_run_has_fourteen_visible_tasks_all_done_with_verdict(world):
    eng, rid = world["eng"], world["rid"]
    tasks = eng.store.tasks(rid)
    # Display order is the template's canonical order (dialogue_engineer before
    # framer; framer depends_on dialogue_engineer in the template graph).
    assert [t["agent"] for t in tasks] == ["intake", "audio_analyst", "visual_analyst", "transcriber", "story_editor", "fine_cutter", "dialogue_engineer", "framer", "motion_editor", "colorist", "captioner", "mixer", "renderer", "qa"]
    assert all(t["status"] == "done" and t["attempts"] == 1 for t in tasks)
    run = eng.store.get_run(rid)
    assert run["verdict"] == "passed" and run["result_revision"] == world["agentic"].current_revision()


def test_agent_plan_is_the_legacy_plan_with_dead_air_removed(world):
    """Phase 0 reproduced v0.2 exactly. Since Phase 1 the Fine Cutter removes the long pauses INSIDE each chosen moment, so the agent plan is the legacy
    plan split at those pauses: same moments in the same order, same roles and reasons, every spoken word kept, nothing added, strictly less silence."""
    from cutcraft.core.timebase import plan_duration_ms, timeline_words

    lp, ap = world["lp"], world["agentic"].plan()
    legacy = [(c.src_in_ms, c.src_out_ms, c.candidate_id) for c in lp.clips]
    assert len(ap.clips) > len(lp.clips) >= 2
    for c in ap.clips:                                                  # every agent clip lies inside exactly one legacy moment
        # ±100 ms tolerance: the legacy planner bounds moments from transcript
        # words, the fine cutter from audio-silence frames — the two boundary
        # definitions legitimately differ by a few ms (observed: 14 ms).
        assert sum(1 for a, b, _ in legacy if a - 100 <= c.src_in_ms and c.src_out_ms <= b + 100) == 1
    assert [c.candidate_id for c in ap.clips if c.candidate_id] and ap.clips[0].role == "hook" == lp.clips[0].role
    seen = []
    for c in ap.clips:
        if c.candidate_id not in seen:
            seen.append(c.candidate_id)
    assert seen == [c.candidate_id for c in lp.clips]                  # same moments, same order
    words = lambda plan, proj: [w.text for w, *_ in timeline_words(plan, proj.transcripts())]  # noqa: E731
    assert words(lp, world["legacy"]) == words(ap, world["agentic"])    # not one spoken word lost
    assert plan_duration_ms(ap) < plan_duration_ms(lp)
    assert norm_plan(lp) == norm_plan(ap)
    assert lp.audio.music_asset_id and ap.audio.music_asset_id and lp.warnings == ap.warnings
    assert [c.asset_id for c in ap.clips] == [world["agentic"].footage()[0].asset_id] * len(ap.clips)


@pytest.mark.determinism
def test_rendering_the_agent_plan_again_is_byte_identical(world):
    p = world["agentic"]
    man = next(r for r in p.renders() if r["kind"] == "preview")
    again = render(p, p.plan(), "preview")
    assert again["sha256"] == man["sha256"], "same plan + same FFmpeg must give the same bytes"
    assert again["expected_ms"] == man["expected_ms"]


def test_every_declared_gate_ran_and_none_failed(world):
    reg = get_registry()
    for t in world["eng"].store.tasks(world["rid"]):
        declared = [g.name for g in reg.get(t["agent"]).manifest.gates]
        got = {g["gate"]: g for g in t["result"]["gates"]}
        assert set(got) == set(declared), t["agent"]
        assert all(g["status"] in ("passed", "skipped") for g in got.values()), (t["agent"], [g for g in got.values() if g["status"] == "failed"])
        for g in got.values():
            if g["status"] == "passed":
                assert g["measured"] or g["detail"]  # a pass states what was measured


def test_edits_are_attributed_to_the_agents_that_made_them(world):
    entries = world["agentic"].history()["entries"]
    agents = [e.get("agent") for e in entries]
    assert agents[0] == "story_editor" and "mixer" in agents and all(e["actor"] == "ai" for e in entries)
    assert all(e.get("run_id") == world["rid"] for e in entries)


def test_milestones_became_named_checkpoints(world):
    labels = [c["label"] for c in world["agentic"].checkpoints()]
    assert "milestone: story locked" in labels and "milestone: mix ready" in labels and "milestone: delivered" in labels
    ck = next(c for c in world["agentic"].checkpoints() if c["label"] == "milestone: story locked")
    assert ck["rev"] == 1  # the story editor's revision, before the mixer touched anything


def test_legacy_job_row_tracks_the_run(world):
    run = world["eng"].store.get_run(world["rid"])
    job = JobDB(world["s"].home / "j.db").get(run["job_id"])
    assert job["status"] == "done" and job["progress"] == 1.0 and job["kind"] == "run"


# ---------------------------------------------------------------------------------- exit criterion 3: event replay == state
def test_event_log_is_contiguous_and_replays_to_the_database_state(world):
    st, rid = world["eng"].store, world["rid"]
    ev = st.events(rid, 0, 100000)
    assert [e["seq"] for e in ev] == list(range(1, len(ev) + 1))
    replayed = view_projection(reduce_events(ev))
    assert replayed == view_from_snapshot(st.snapshot(rid))
    types = {e["type"] for e in ev}
    assert {"run.planned", "task.started", "task.progress", "gate.result", "op.applied", "handoff.posted", "artifact.created", "preview.updated", "qa.verdict", "task.done", "run.completed"} <= types
    # replaying any prefix never produces an impossible state
    for n in (5, 20, len(ev) // 2):
        v = reduce_events(ev[:n])
        assert all(t["status"] in ("queued", "ready", "running", "retrying", "done", "failed", "skipped", "cancelled", "awaiting_approval") for t in v["tasks"].values())


def test_story_decisions_and_discoveries_are_explained(world):
    t = next(t for t in world["eng"].store.tasks(world["rid"]) if t["agent"] == "story_editor")
    notes = " ".join(t["result"]["decision_notes"])
    assert "as the hook" in notes and "candidate moments" in notes and [o["name"] for o in t["result"]["ops_applied"]][0] == "init_plan"


# ---------------------------------------------------------------------------------- re-run: caching + idempotence
@pytest.mark.determinism
def test_rerun_uses_cached_analysis_and_reproduces_the_same_edit(world):
    eng, p = world["eng"], world["agentic"]
    before = norm_clips(p.plan())
    rid2 = eng.start(p.id, build_run(p, get_registry(), world["s"], brief=BRIEF))
    assert eng.wait(rid2, 300)["status"] == "completed"
    tasks = {t["agent"]: t for t in eng.store.tasks(rid2)}
    assert all(tasks[a]["cached"] for a in ("intake", "audio_analyst", "visual_analyst", "transcriber")), {a: tasks[a]["cached"] for a in ("intake", "audio_analyst", "visual_analyst", "transcriber")}   # analysis was not redone
    assert not tasks["story_editor"]["cached"] and norm_clips(p.plan()) == before
    # the new render of an unchanged plan is byte-identical, and the renderer's determinism gate saw it
    det = next(g for g in tasks["renderer"]["result"]["gates"] if g["gate"] == "deterministic_hash")
    if det["status"] != "passed":  # diagnostics for a nondeterminism report
        import subprocess
        rs = [r for r in p.renders() if r["kind"] == "preview"]
        diff = subprocess.run(["cmp", "-l", str(p.resolve(rs[0]["path"])), str(p.resolve(rs[1]["path"]))], capture_output=True, text=True).stdout.splitlines()
        g = [p.resolve(r["graph"]).read_text() for r in rs]
        print("DIAG", [(r["plan_hash"], r["sha256"][:8], r["seconds_to_render"]) for r in rs], "bytes differing:", len(diff), "graphs equal:", g[0] == g[1], "sizes", [p.resolve(r["path"]).stat().st_size for r in rs])
        import difflib
        print("DIAG", [l[:160] for l in list(difflib.unified_diff(g[0].splitlines(), g[1].splitlines(), lineterm=""))[:8]])
    assert det["status"] == "passed", det


# ---------------------------------------------------------------------------------- degraded modes
def test_no_real_transcript_runs_end_to_end_with_captions_off_and_honest_flags(world):
    s, eng, ws = world["s"], world["eng"], world["ws"]
    p = make_project(ws, world["src"], world["mus"], "placeholder", transcript=False)
    legacy = make_project(ws, world["src"], world["mus"], "placeholder-legacy", transcript=False)
    run_analysis(legacy)
    lp = planner.generate_plan(legacy, BRIEF, MockProvider())
    rid = eng.start(p.id, build_run(p, get_registry(), s, brief=BRIEF))
    assert eng.wait(rid, 300)["status"] == "completed"
    ap = p.plan()
    assert norm_clips(lp) == norm_clips(ap) and norm_plan(lp) == norm_plan(ap)
    assert ap.captions.enabled is False and any("No real transcript" in w for w in ap.warnings)
    tasks = {t["agent"]: t for t in eng.store.tasks(rid)}
    assert [o["name"] for o in tasks["captioner"]["result"]["ops_applied"]] == ["set_caption_style"]
    gates = {g["gate"]: g["status"] for g in tasks["transcriber"]["result"]["gates"]}
    assert gates["coverage"] == "skipped" and any("placeholder" in w for w in tasks["transcriber"]["result"]["warnings"])


def test_failing_speech_model_falls_back_to_placeholder_and_the_run_still_completes(world, monkeypatch):
    s, eng, ws = world["s"], world["eng"], world["ws"]
    p = make_project(ws, world["src"], world["mus"], "asr-down", transcript=False)

    class Broken:
        name = "broken-asr"
        def transcribe(self, *a, **k):
            raise RuntimeError("model crashed")
    monkeypatch.setattr("cutcraft.asr.base.get_asr", lambda settings=None: Broken())
    rid = eng.start(p.id, build_run(p, get_registry(), s, brief=BRIEF))
    assert eng.wait(rid, 300)["status"] == "completed"
    t = next(t for t in eng.store.tasks(rid) if t["agent"] == "transcriber")
    assert t["result"]["used_fallback"] is True and t["attempts"] == 3
    assert any(e["type"] == "task.retrying" and e["data"].get("strategy") == "fallback" for e in eng.store.events(rid))
    assert p.load_transcript(p.footage()[0].asset_id).is_placeholder


# ---------------------------------------------------------------------------------- HTTP + SSE
def _wait_http(c, rid, timeout=300, until=("completed", "failed", "cancelled", "awaiting_user")):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = c.get(f"/api/runs/{rid}").json()
        if r["run"]["status"] in until:
            return r
        time.sleep(0.4)
    raise TimeoutError


def test_http_run_flow_sse_resume_and_conflicts(world, tmp_path):
    s = Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock")
    app = create_app(s)
    c = TestClient(app, base_url="http://127.0.0.1")
    ag = c.get("/api/agents").json()
    assert {a["id"] for a in ag["agents"]} >= {"story_editor", "renderer"} and ag["templates"][0]["name"] == "shorts_talking_head"
    assert any(t["name"] == "render_video" for t in c.get("/api/tools").json())
    pid = c.post("/api/projects", json={"name": "api"}).json()["id"]
    assert c.post(f"/api/projects/{pid}/runs", json={"brief": BRIEF}).status_code == 409  # no footage yet
    with open(world["src"], "rb") as f:
        a = c.post(f"/api/projects/{pid}/assets", files={"file": ("sample_talk.mp4", f, "video/mp4")}).json()
    words = json.loads(world["src"].with_suffix(".transcript.json").read_text())["words"]
    c.put(f"/api/projects/{pid}/assets/{a['asset_id']}/transcript", json={"asset_id": a["asset_id"], "language": "en", "words": words})
    r = c.post(f"/api/projects/{pid}/runs", json={"brief": BRIEF, "target_duration_s": 30})
    assert r.status_code == 200, r.text
    rid = r.json()["run_id"]
    assert c.post(f"/api/projects/{pid}/runs", json={"brief": BRIEF}).status_code == 409        # one active run per project
    assert c.delete(f"/api/projects/{pid}?confirm={pid}").status_code == 409                       # cannot delete mid-run
    assert c.post(f"/api/runs/{rid}/tasks/t01/explode").status_code == 404 and c.get("/api/runs/run_notreal").status_code == 404
    # live stream: read the first events, drop the connection, resume from Last-Event-ID
    first = []
    with c.stream("GET", f"/api/runs/{rid}/events") as resp:
        assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/event-stream")
        for line in resp.iter_lines():
            if line.startswith("data: "):
                first.append(json.loads(line[6:]))
            if len(first) >= 6:
                break
    assert [e["seq"] for e in first] == [1, 2, 3, 4, 5, 6]
    rest = []
    with c.stream("GET", f"/api/runs/{rid}/events", headers={"Last-Event-ID": "6"}) as resp:
        for line in resp.iter_lines():
            if line.startswith("data: ") and line != "data: {}":
                rest.append(json.loads(line[6:]))
    allev = first + rest
    assert [e["seq"] for e in allev] == list(range(1, len(allev) + 1))                              # no gap, no duplicate across the reconnect
    assert allev[-1]["type"] == "run.completed"                                                     # stream ends by itself when the run does
    snap = _wait_http(c, rid)
    assert snap["run"]["status"] == "completed" and snap["run"]["verdict"] in ("passed", "passed_with_warnings")  # no music here: QA may flag the 1.4 s silent gaps
    assert view_projection(reduce_events(allev)) == view_from_snapshot(snap)
    assert c.get(f"/api/runs/{rid}/log").json()["view"]["status"] == "completed"
    runs = c.get(f"/api/projects/{pid}/runs").json()
    assert runs[0]["id"] == rid and runs[0]["status"] == "completed"
    # the project is still a normal project: manual edits, undo, locks keep working after an agent run
    plan = c.get(f"/api/projects/{pid}/plan").json()["plan"]
    cid = plan["clips"][0]["id"]
    assert c.post(f"/api/projects/{pid}/ops", json={"tool": "set_speed", "params": {"clip_id": cid, "speed": 1.1}}).status_code == 200
    lk = c.post(f"/api/projects/{pid}/locks", json={"scope": {"kind": "clip", "clip_ids": [cid]}, "reason": "keep my opening"})
    assert lk.status_code == 200 and lk.json()["plan"]["locks"][0]["scope"]["clip_ids"] == [cid]
    assert c.post(f"/api/projects/{pid}/locks", json={"scope": {"kind": "time_range", "start_ms": 5, "end_ms": 2}}).status_code == 422
    assert c.delete(f"/api/projects/{pid}/locks/{lk.json()['plan']['locks'][0]['id']}").status_code == 200
    assert c.delete(f"/api/projects/{pid}?confirm={pid}").status_code == 200 and c.get(f"/api/projects/{pid}/runs").status_code == 404

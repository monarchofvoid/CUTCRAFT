"""ASR evaluation harness + the Phase 1 API surface (no pipeline run needed)."""
import json

import pytest
from fastapi.testclient import TestClient

from cutcraft.api.app import create_app
from cutcraft.config import Settings, set_settings
from cutcraft.core.schemas import Clip, EditPlan
from cutcraft.eval.asr import evaluate, normalize
from cutcraft.intent import ledger as L
from cutcraft.intent.interpreter import IntentContext, interpret_create


def W(text, t=0):
    return {"text": text, "start_ms": t}


def test_normalize_keeps_devanagari_and_strips_punctuation():
    assert normalize("Hello, World!") == ["hello", "world"]
    assert normalize("नमस्ते, दोस्तों!") == ["नमस्ते", "दोस्तों"]


def test_wer_counts_each_error_kind():
    ref = [W(x, i * 400) for i, x in enumerate("we raised our prices last year".split())]
    assert evaluate(ref, ref)["wer"] == 0
    hyp = [W(x, i * 400 + 50) for i, x in enumerate("we raised prices last year again".split())]     # 1 deletion (our), 1 insertion (again)
    r = evaluate(ref, hyp)
    assert (r["deletions"], r["insertions"], r["substitutions"]) == (1, 1, 0) and r["wer"] == round(2 / 6, 4)
    sub = evaluate(ref, [W(x) for x in "we raised our PRICES last yeah".split()])
    assert sub["substitutions"] == 1 and sub["wer"] == round(1 / 6, 4)


def test_timing_error_is_measured_on_matched_words_only():
    ref = [W("a", 0), W("b", 1000), W("c", 2000)]
    hyp = [W("a", 100), W("x", 1500), W("c", 2300)]
    r = evaluate(ref, hyp)
    assert r["matched_words"] == 2 and r["timing_median_ms"] in (100, 300)


def test_empty_hypothesis_is_total_failure_not_a_crash():
    r = evaluate([W("hello"), W("world")], [])
    assert r["wer"] == 1.0 and r["deletions"] == 2


# ------------------------------------------------------------------------------------------------ API
@pytest.fixture()
def api(tmp_path):
    s = Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock")
    set_settings(s)
    app = create_app(s)
    return TestClient(app, base_url="http://127.0.0.1"), app


def _project_with_plan(c, app):
    pid = c.post("/api/projects", json={"name": "x"}).json()["id"]
    p = app.state.ws.open(pid)
    plan = EditPlan(project_id=pid, clips=[Clip(id="c1", asset_id="a", src_in_ms=0, src_out_ms=6000), Clip(id="c2", asset_id="a", src_in_ms=7000, src_out_ms=13000)])
    p.commit_plan(plan, "first", "user")
    plan2 = p.plan().model_copy(deep=True)
    plan2.captions = plan2.captions.model_copy(update={"size": 120})
    p.commit_plan(plan2, "bigger captions", "ai")
    return pid, p


def test_instruct_validates_before_doing_anything(api):
    c, app = api
    pid = c.post("/api/projects", json={"name": "x"}).json()["id"]
    assert c.post(f"/api/projects/{pid}/instruct", json={"text": "make a short"}).status_code == 409          # no footage yet
    assert c.post(f"/api/projects/{pid}/instruct", json={"text": "x", "autonomy": "yolo"}).status_code == 422
    assert c.post(f"/api/projects/{pid}/instruct", json={"text": "x", "intent_id": "../../etc"}).status_code == 422
    assert c.post("/api/projects/nope/instruct", json={"text": "x"}).status_code == 404


def test_instruct_job_runs_on_worker_and_cancel_wins(api):
    """#11: instruct runs as a worker job (result in the job row), and a job
    cancelled while queued never executes."""
    import threading, time

    c, app = api
    runner = app.state.runner
    pid = c.post("/api/projects", json={"name": "x"}).json()["id"]
    calls: list[str] = []
    release = threading.Event()

    def fake(pid_, params, prog):
        calls.append(params.get("text") or "")
        if params.get("text") == "block":
            assert release.wait(timeout=30)
        return {"status": "started", "run_id": "run_x"}

    runner.instruct_fn = fake
    j1 = runner.submit(pid, "instruct", {"text": "block"})
    j2 = runner.submit(pid, "instruct", {"text": "second"})
    deadline = time.time() + 30
    while time.time() < deadline and "block" not in calls:
        time.sleep(0.1)  # worker is inside job 1; job 2 sits queued behind it
    r = c.post(f"/api/jobs/{j2}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    release.set()
    deadline = time.time() + 30
    while time.time() < deadline:
        j = c.get(f"/api/jobs/{j1}").json()
        if j["status"] in ("done", "failed", "cancelled"):
            break
        time.sleep(0.2)
    assert j["status"] == "done" and j["result"]["run_id"] == "run_x"
    assert c.get(f"/api/jobs/{j2}").json()["status"] == "cancelled"
    assert calls == ["block"]  # the cancelled job's handler never ran
    assert c.post(f"/api/jobs/{j1}/cancel").status_code == 409  # already done
    assert c.post("/api/jobs/nope/cancel").status_code == 404


def test_scope_resolve_validates_tags_against_the_current_plan(api):
    c, app = api
    pid, p = _project_with_plan(c, app)
    r = c.post(f"/api/projects/{pid}/scope/resolve", json={"tags": [{"kind": "clip", "clip_ids": ["c2", "ghost"]}, {"kind": "time_range", "start_ms": 999999, "end_ms": 1000000}]}).json()
    assert r["clip_ids"] == ["c2"] and r["warnings"] and "clip" in r["label"]


def test_versions_endpoints(api):
    c, app = api
    pid, p = _project_with_plan(c, app)
    vs = c.get(f"/api/projects/{pid}/versions").json()
    assert [v["rev"] for v in vs] == [1, 2] and vs[-1]["current"] and vs[-1]["label"] == "bigger captions"
    cmp = c.get(f"/api/projects/{pid}/versions/compare", params={"a": 1, "b": 2}).json()
    assert cmp["captions_changed"] and not cmp["audio_changed"] and not cmp["identical"]
    assert c.get(f"/api/projects/{pid}/versions/compare", params={"a": 1, "b": 99}).status_code == 404
    r = c.post(f"/api/projects/{pid}/versions/1/restore").json()
    assert r["restored_from"] == 1 and r["revision"] == 3 and p.plan().captions.size != 120
    assert c.post(f"/api/projects/{pid}/versions/42/restore").status_code == 404


def test_intent_and_ledger_endpoints(api):
    c, app = api
    pid, p = _project_with_plan(c, app)
    assert c.get(f"/api/projects/{pid}/intent").json() == {"intent": None, "ledger": []}
    s = interpret_create("30 second short, no music, must mention pricing", IntentContext(has_music_asset=True))
    L.save_intent(p, s)
    L.save_ledger(p, s.requirements)
    j = c.get(f"/api/projects/{pid}/intent").json()
    assert j["intent"]["intent_id"] == s.intent_id and any(r["id"] == "must_pricing" for r in j["ledger"])
    assert c.delete(f"/api/projects/{pid}/ledger/must_pricing").json() == {"removed": "must_pricing"}
    assert next(r for r in c.get(f"/api/projects/{pid}/intent").json()["ledger"] if r["id"] == "must_pricing")["status"] == "removed"
    assert c.delete(f"/api/projects/{pid}/ledger/nope").status_code == 404


def test_qa_endpoints_404_cleanly_and_reject_path_tricks(api):
    c, app = api
    pid, p = _project_with_plan(c, app)
    assert c.get(f"/api/projects/{pid}/qa").status_code == 404
    assert c.get(f"/api/projects/{pid}/qa/..%2f..%2fsecret").status_code in (404, 405)
    (p.root / "reports" / "qa_r1.json").write_text(json.dumps({"verdict": "passed", "render_id": "r1"}))
    assert c.get(f"/api/projects/{pid}/qa").json()["verdict"] == "passed" and c.get(f"/api/projects/{pid}/qa/r1").json()["render_id"] == "r1"


def test_instruction_flow_survives_archive_roundtrip(api, tmp_path):
    c, app = api
    pid, p = _project_with_plan(c, app)
    s = interpret_create("30 second short", IntentContext())
    L.save_ledger(p, s.requirements)
    L.save_intent(p, s)
    z = c.get(f"/api/projects/{pid}/archive")
    assert z.status_code == 200 and z.content[:2] == b"PK"            # the new intent/ directory is allowed into (and out of) archives
    import zipfile, io
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert any(n.endswith("intent/ledger.json") for n in names) and any("/intent/intent_" in n or n.startswith("intent/intent_") for n in names)

"""R0.2 hardening: Host allowlist, input limits, CLI auto-token, FFmpeg watchdog, crash-safe commits."""
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from cutcraft import learning
from cutcraft.api.app import create_app
from cutcraft.config import Settings, get_settings, set_settings
from cutcraft.core import store as store_mod
from cutcraft.core.schemas import EditPlan
from cutcraft.core.store import Workspace, read_json
from cutcraft.media.ffmpeg import FFmpegError, RenderCancelled, ffmpeg_with_progress, run


def _client(tmp_path, **kw):
    s = Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock", **kw)
    return TestClient(create_app(s), base_url="http://127.0.0.1"), s


def test_host_allowlist_blocks_dns_rebinding_but_allows_local_and_configured(tmp_path):
    c, _ = _client(tmp_path, allowed_hosts=["studio.example.com:8787"])
    try:
        assert c.get("/api/projects", headers={"host": "evil.example"}).status_code == 403
        assert c.get("/api/projects", headers={"host": "localhost.evil.example"}).status_code == 403
        assert c.get("/api/projects", headers={"host": "evil@localhost:8787"}).status_code == 403
        for host in ("127.0.0.1", "localhost:8787", "[::1]:8787", "studio.example.com:8787"):
            assert c.get("/api/projects", headers={"host": host}).status_code == 200, host
    finally:
        c.close()


def test_cross_origin_is_checked_against_host(tmp_path):
    c, _ = _client(tmp_path)
    try:
        assert c.post("/api/projects", json={"name": "x"}, headers={"origin": "http://evil.example"}).status_code == 403
        assert c.post("/api/projects", json={"name": "x"}, headers={"origin": "http://127.0.0.1"}).status_code == 200
    finally:
        c.close()


def test_api_rejects_oversized_json_body_and_overlong_fields(tmp_path):
    c, _ = _client(tmp_path, max_json_mb=1)
    try:
        big = c.post("/api/projects", content=b"{" + b" " * (2 * 1024 * 1024), headers={"content-type": "application/json"})
        assert big.status_code == 413
        assert c.post("/api/projects", json={"name": "x" * 81}).status_code == 422
        pid = c.post("/api/projects", json={"name": "ok"}).json()["id"]
        assert c.post(f"/api/projects/{pid}/generate", json={"brief": "x" * 4001}).status_code == 422
        assert c.post(f"/api/projects/{pid}/ops", json={"tool": "x" * 65, "params": {}}).status_code == 422
    finally:
        c.close()


def test_serve_on_nonlocal_host_generates_a_token(tmp_path, monkeypatch, capsys):
    import uvicorn

    from cutcraft import cli

    monkeypatch.delenv("CUTCRAFT_TOKEN", raising=False)
    monkeypatch.setattr("cutcraft.config.load_env_file", lambda *a, **k: None)
    captured = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: captured.update(app=app, kw=kw))
    orig = get_settings()
    set_settings(Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock"))
    try:
        rc = cli.main(["serve", "--host", "0.0.0.0", "--port", "8799", "--home", str(tmp_path / "ws")])
        s = get_settings()
    finally:
        set_settings(orig)
    out = capsys.readouterr().out
    assert rc == 0 and s.token and f"token={s.token}" in out
    assert captured["kw"]["host"] == "0.0.0.0"
    c = TestClient(captured["app"], base_url="http://127.0.0.1")
    try:
        assert c.get("/api/projects").status_code == 401
        assert c.get("/api/projects", headers={"x-cutcraft-token": s.token}).status_code == 200
    finally:
        c.close()


def _long_render_args(seconds: int = 30) -> list[str]:
    return ["-re", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=10", "-t", str(seconds), "-f", "null", "-"]


def test_ffmpeg_watchdog_times_out_and_cancels_without_progress():
    t0 = time.monotonic()
    with pytest.raises(FFmpegError, match="timed out"):
        ffmpeg_with_progress(_long_render_args(), 30000, None, timeout=0.3)
    assert time.monotonic() - t0 < 10
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    with pytest.raises(RenderCancelled):
        ffmpeg_with_progress(_long_render_args(), 30000, None, cancel=cancel, timeout=30)
    with pytest.raises(FFmpegError, match="timed out"):
        run([get_settings().ffmpeg, *(_long_render_args())], timeout=0.3)


def test_wait_idle_waits_for_finish_listeners_before_returning(tmp_path):
    from cutcraft.core.contracts import RunPlan
    from cutcraft.core.store import new_id
    from cutcraft.orchestrator.director import Director
    from cutcraft.runs.engine import Engine
    from cutcraft.runs.store import RunStore

    ws = Workspace(tmp_path / "ws")
    p = ws.create("idle")
    s = Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock")
    eng = Engine(ws, RunStore(tmp_path / "runs.db"), None, s)
    d = Director(ws, eng, None, s, auto_repair=False)
    done = threading.Event()

    def slow_listener(rid):
        time.sleep(0.35)
        done.set()

    eng.add_finish_listener(slow_listener)
    rid = eng.start(p.id, RunPlan(run_id=new_id("run"), tasks=[]))
    row = d.wait_idle(p.id, 5)
    assert row and row["id"] == rid and row["status"] == "completed"
    assert done.is_set()  # the old async listener could return idle before this fired


def test_commit_crash_before_index_keeps_previous_revision_and_hides_orphan_oplog(tmp_path, monkeypatch):
    ws = Workspace(tmp_path / "ws")
    p = ws.create("crash")
    one = EditPlan(project_id=p.id, title="one")
    p.commit_plan(one, "one", "user", {"tool": "set_speed"})
    real = store_mod.atomic_write_json

    def boom_before_index(path, data):
        if path.name == "index.json":
            raise RuntimeError("crash before commit point")
        return real(path, data)

    with monkeypatch.context() as m:
        m.setattr(store_mod, "atomic_write_json", boom_before_index)
        with pytest.raises(RuntimeError):
            p.commit_plan(one.model_copy(update={"title": "two"}), "two", "user", {"feedback": "crash feedback"})
    assert p.current_revision() == 1 and p.plan().title == "one"
    prof = learning.build(ws)
    assert prof.human_edits == 1 and "crash feedback" not in " ".join(prof.feedback)
    p.commit_plan(one.model_copy(update={"title": "two"}), "two", "user", {"feedback": "real feedback"})
    assert p.current_revision() == 2 and p.plan().title == "two"
    prof = learning.build(ws)
    assert prof.human_edits == 2 and prof.feedback == ["real feedback"]


def test_commit_crash_after_index_heals_editplan_view_on_read(tmp_path, monkeypatch):
    ws = Workspace(tmp_path / "ws")
    p = ws.create("heal")
    p.commit_plan(EditPlan(project_id=p.id, title="one"), "one", "user")
    real = store_mod.atomic_write_json

    def boom_on_editplan(path, data):
        if path.name == "editplan.json":
            raise RuntimeError("crash before view replaced")
        return real(path, data)

    with monkeypatch.context() as m:
        m.setattr(store_mod, "atomic_write_json", boom_on_editplan)
        with pytest.raises(RuntimeError):
            p.commit_plan(EditPlan(project_id=p.id, title="two"), "two", "user")
    assert read_json(p.root / "editplan.json")["title"] == "one"  # stale view on disk
    assert p.current_revision() == 2 and p.plan().title == "two"
    assert read_json(p.root / "editplan.json")["title"] == "two"  # healed from the history snapshot


def test_commit_appends_parseable_oplog_after_a_torn_tail(tmp_path):
    ws = Workspace(tmp_path / "ws")
    p = ws.create("torn")
    p.commit_plan(EditPlan(project_id=p.id, title="one"), "one", "user")
    with open(p.root / "oplog.jsonl", "ab") as f:
        f.write(b'{"rev": 99, "broken')
    p.commit_plan(EditPlan(project_id=p.id, title="two"), "two", "user", {"feedback": "still readable"})
    lines = (p.root / "oplog.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[-1])["rev"] == 2
    assert "still readable" in learning.build(ws).feedback

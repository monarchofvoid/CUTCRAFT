import io, json, os, time, zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cutcraft.api.app import create_app
from cutcraft.config import Settings
from cutcraft.core.schemas import Clip, EditPlan


def _client(tmp_path):
    s = Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock")
    app = create_app(s)
    return TestClient(app, base_url="http://127.0.0.1"), app.state.ws, app.state.db


def _project_with_plan(c, ws, env, name="proj"):
    pid = c.post("/api/projects", json={"name": name}).json()["id"]
    with open(env["src"], "rb") as f:
        a = c.post(f"/api/projects/{pid}/assets", files={"file": ("sample_talk.mp4", f, "video/mp4")}).json()
    p = ws.open(pid)
    plan = EditPlan(project_id=pid, clips=[Clip(id="c1", asset_id=a["asset_id"], src_in_ms=1000, src_out_ms=9000)])
    p.commit_plan(plan, "draft", "ai")
    return pid, a, p


def test_summary_status_progression_and_fields(env, tmp_path):
    c, ws, _ = _client(tmp_path)
    pid = c.post("/api/projects", json={"name": "A"}).json()["id"]
    assert c.get("/api/projects").json()[0]["status"] == "empty"
    with open(env["src"], "rb") as f:
        c.post(f"/api/projects/{pid}/assets", files={"file": ("sample_talk.mp4", f, "video/mp4")})
    s = c.get("/api/projects").json()[0]
    assert s["status"] == "footage" and s["footage"] == 1 and s["footage_ms"] == 60000 and s["size_bytes"] > 10_000
    p = ws.open(pid)
    p.commit_plan(EditPlan(project_id=pid, clips=[Clip(id="c1", asset_id=p.footage()[0].asset_id, src_in_ms=0, src_out_ms=8000)]), "x", "user")
    s = c.get("/api/projects").json()[0]
    assert s["status"] == "draft" and s["clips"] == 1 and s["plan_ms"] == 8000 and s["revision"] == 1


def test_list_is_most_recently_edited_first_and_survives_a_damaged_project(env, tmp_path):
    c, ws, _ = _client(tmp_path)
    a = c.post("/api/projects", json={"name": "old"}).json()["id"]
    time.sleep(0.02)
    b = c.post("/api/projects", json={"name": "new"}).json()["id"]
    assert [x["id"] for x in c.get("/api/projects").json()][:2] == [b, a]
    (ws.projects_dir / a / "project.json").write_text("{not json")
    got = {x["id"]: x for x in c.get("/api/projects").json()}
    assert got[a]["status"] == "damaged" and got[b]["status"] == "empty"  # one broken project never hides the rest


def test_rename(env, tmp_path):
    c, *_ = _client(tmp_path)
    pid = c.post("/api/projects", json={"name": "A"}).json()["id"]
    assert c.patch(f"/api/projects/{pid}", json={"name": "  Pricing   short  "}).json()["name"] == "Pricing short"
    assert c.patch(f"/api/projects/{pid}", json={"name": "   "}).status_code == 422
    assert c.patch("/api/projects/nope", json={"name": "x"}).status_code == 404


def test_duplicate_is_independent_and_cheap(env, tmp_path):
    c, ws, _ = _client(tmp_path)
    pid, a, p = _project_with_plan(c, ws, env, "Original")
    (p.root / "renders" / "preview" / "render_x.mp4").write_bytes(b"x")
    dup = c.post(f"/api/projects/{pid}/duplicate", json={}).json()
    assert dup["id"] != pid and dup["name"] == "Original (copy)" and dup["clips"] == 1 and dup["previews"] == 0
    q = ws.open(dup["id"])
    assert q.plan().project_id == dup["id"]
    orig_file, copy_file = p.resolve(a["relative_path"]), q.resolve(a["relative_path"])
    assert copy_file.exists() and os.stat(copy_file).st_ino == os.stat(orig_file).st_ino  # hard-linked: no second copy on disk
    q.commit_plan(q.plan().model_copy(update={"title": "changed"}), "edit copy", "user")
    assert p.plan().title == "" and q.plan().title == "changed"  # editing the copy never touches the original
    u = c.get(f"/api/projects/{dup['id']}/usage").json()
    assert u["shared"] >= a["duration_ms"] and u["shared"] <= u["total"]  # the linked media is reported as shared
    freed = c.delete(f"/api/projects/{dup['id']}?confirm={dup['id']}").json()["freed_bytes"]
    assert freed <= u["total"] - u["shared"]  # deleting a copy must not claim it freed the shared media
    assert orig_file.exists()  # deleting the copy leaves the original's media intact (hard link, not shared dir)


def test_delete_requires_confirm_is_blocked_by_running_job_and_wipes_everything(env, tmp_path):
    c, ws, db = _client(tmp_path)
    pid, a, p = _project_with_plan(c, ws, env, "Doomed")
    other, *_ = _project_with_plan(c, ws, env, "Keeper")
    jid = db.create(pid, "render", {})
    db.update(jid, status="running")
    assert c.delete(f"/api/projects/{pid}").status_code == 400
    assert c.delete(f"/api/projects/{pid}?confirm=wrong").status_code == 400
    r = c.delete(f"/api/projects/{pid}?confirm={pid}")
    assert r.status_code == 409 and p.root.exists()  # a running job blocks the delete
    db.update(jid, status="done")
    r = c.delete(f"/api/projects/{pid}?confirm={pid}")
    assert r.status_code == 200 and r.json()["freed_bytes"] > 10_000
    assert not p.root.exists()                                   # every file is gone
    assert db.for_project(pid) == []                              # and its job history
    assert c.get(f"/api/projects/{pid}").status_code == 404
    assert pid not in [x["id"] for x in c.get("/api/projects").json()]
    assert ws.open(other).plan() is not None                      # other projects untouched
    assert c.delete("/api/projects/..?confirm=..").status_code in (404, 405)
    assert (tmp_path / "ws").exists() and (tmp_path / "ws" / "projects").exists()


def test_delete_handles_read_only_files(env, tmp_path):
    c, ws, _ = _client(tmp_path)
    pid, a, p = _project_with_plan(c, ws, env)
    f = p.resolve(a["relative_path"])
    os.chmod(f, 0o444)
    os.chmod(f.parent, 0o555)  # directory that cannot be modified until the handler fixes permissions
    try:
        r = c.delete(f"/api/projects/{pid}?confirm={pid}")
    finally:
        if p.root.exists():
            os.chmod(f.parent, 0o755)
    assert r.status_code == 200 and not p.root.exists()


def test_usage_and_cleanup_only_touch_rebuildable_files(env, tmp_path):
    c, ws, _ = _client(tmp_path)
    pid, a, p = _project_with_plan(c, ws, env)
    (p.root / "renders" / "preview" / "render_a.mp4").write_bytes(b"x" * 5000)
    work = p.root / "renders" / "preview" / ".work_a"; work.mkdir(); (work / "filter.txt").write_text("y" * 700)
    (p.root / "renders" / "final" / "render_f.mp4").write_bytes(b"z" * 3000)
    u = c.get(f"/api/projects/{pid}/usage").json()
    assert u["previews"] >= 5700 and u["finals"] == 3000 and u["originals"] > 10_000
    assert sum(v for k, v in u.items() if k not in ("total", "summary", "shared")) == u["total"]
    freed = c.post(f"/api/projects/{pid}/cleanup").json()["freed_bytes"]
    assert freed >= 5700
    assert (p.root / "renders" / "final" / "render_f.mp4").exists() and p.plan() is not None and p.resolve(a["relative_path"]).exists()


def test_archive_roundtrip(env, tmp_path):
    c, ws, _ = _client(tmp_path)
    pid, a, p = _project_with_plan(c, ws, env, "Portable")
    (p.root / "renders" / "final" / "render_f.mp4").write_bytes(b"final-bytes")
    (p.root / "renders" / "final" / "render_f.json").write_text(json.dumps({"render_id": "f", "kind": "final", "path": "renders/final/render_f.mp4", "created": 1}))
    (p.root / "renders" / "preview" / "render_p.mp4").write_bytes(b"preview")
    z = c.get(f"/api/projects/{pid}/archive")
    assert z.status_code == 200 and z.content[:2] == b"PK"
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert "project/project.json" in names and "project/editplan.json" in names and not any("renders/preview" in n for n in names)
    r = c.post("/api/projects/import", files={"file": ("p.cutcraft.zip", z.content, "application/zip")})
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["id"] != pid and new["name"] == "Portable (imported)" and new["clips"] == 1 and new["finals"] == 1 and new["status"] == "exported"
    q = ws.open(new["id"])
    assert q.plan().project_id == new["id"] and q.resolve(a["relative_path"]).stat().st_size == p.resolve(a["relative_path"]).stat().st_size
    assert q.asset(a["asset_id"]).sha256 == a["sha256"]


def _zip(entries):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, d in entries.items():
            z.writestr(n, d)
    return b.getvalue()


@pytest.mark.parametrize("entries", [
    {"project/project.json": '{"assets": []}', "project/../../evil.txt": "x"},
    {"project/project.json": '{"assets": []}', "other/stuff.txt": "x"},
    {"project/project.json": '{"assets": []}', "project/run.sh": "rm -rf /"},
    {"project/project.json": '{"assets": []}', "/abs/path.json": "x"},
    {"project/editplan.json": "{}"},
    {"project/project.json": "[1,2]"},
])
def test_import_rejects_hostile_or_foreign_archives(env, tmp_path, entries):
    c, ws, _ = _client(tmp_path)
    before = set(p.name for p in ws.projects_dir.iterdir())
    r = c.post("/api/projects/import", files={"file": ("x.zip", _zip(entries), "application/zip")})
    assert r.status_code == 422, r.text
    assert set(p.name for p in ws.projects_dir.iterdir()) == before  # nothing half-imported is left behind
    assert not (tmp_path / "evil.txt").exists() and not (tmp_path / "ws" / "evil.txt").exists()


def test_import_rejects_non_zip(env, tmp_path):
    c, *_ = _client(tmp_path)
    assert c.post("/api/projects/import", files={"file": ("x.zip", b"not a zip", "application/zip")}).status_code == 422

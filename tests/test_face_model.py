"""Wave A visual_analyst: YuNet face model auto-fetch, checksum verification, stage report and gate."""
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.agents.visual_analyst import gates as _gates  # noqa: F401  (registers the gates)
from cutcraft.analysis.pipeline import STAGES, stage_derive, stage_faces
from cutcraft.config import Settings
from cutcraft.core.schemas import FaceBox, FaceTrack
from cutcraft.core.store import Workspace, read_json
from cutcraft.media import face_model
from cutcraft.media import ingest
from cutcraft.media.ffmpeg import ffmpeg


def _server(body: bytes):
    class Handler(BaseHTTPRequestHandler):
        hits = 0

        def do_GET(self):  # noqa: N802
            type(self).hits += 1
            self.send_response(200 if self.path == "/model.onnx" else 404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.path == "/model.onnx":
                self.wfile.write(body)

        def log_message(self, *a):  # keep pytest output quiet
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, Handler, f"http://127.0.0.1:{srv.server_address[1]}/model.onnx"


def _settings(tmp_path, face="auto"):
    return Settings(home=tmp_path / "home", face_model=face, asr_provider="mock", llm_provider="mock")


def test_auto_fetch_downloads_once_verifies_checksum_and_reuses_cache(tmp_path, monkeypatch):
    body = b"fake-yunet-onnx-bytes-for-fetch-test"
    sha = hashlib.sha256(body).hexdigest()
    srv, handler, url = _server(body)
    monkeypatch.setattr(face_model, "MODEL_URL", url)
    monkeypatch.setattr(face_model, "MODEL_SHA256", sha)
    s = _settings(tmp_path)
    try:
        r1 = face_model.resolve_face_model(s)
        dest = face_model.cache_path(s)
        assert r1["status"] == "yunet" and r1["source"] == "fetched" and r1["error"] == ""
        assert r1["path"] == str(dest) and r1["sha256"] == sha
        assert dest.read_bytes() == body and not dest.with_suffix(".part").exists()
        assert handler.hits == 1

        r2 = face_model.resolve_face_model(s)
        assert r2["status"] == "yunet" and r2["source"] == "cache" and r2["sha256"] == sha
        assert handler.hits == 1  # cached: no second request

        dest.write_bytes(b"stale corrupt cache")
        r3 = face_model.resolve_face_model(s)
        assert r3["status"] == "yunet" and r3["source"] == "fetched" and dest.read_bytes() == body
        assert handler.hits == 2  # a bad cached file is re-fetched, never used

        # checksum mismatch leaves no model and no partial file
        monkeypatch.setattr(face_model, "MODEL_SHA256", "0" * 64)
        dest.unlink()
        r4 = face_model.resolve_face_model(s)
        assert r4["status"] == "failed" and r4["source"] == "fetch" and "checksum mismatch" in r4["error"]
        assert not dest.exists() and not dest.with_suffix(".part").exists()

        # download failure (404) degrades honestly
        monkeypatch.setattr(face_model, "MODEL_URL", url.replace("/model.onnx", "/missing.onnx"))
        r5 = face_model.resolve_face_model(s)
        assert r5["status"] == "failed" and r5["source"] == "fetch" and r5["error"] and not dest.exists()

        # oversized download is rejected before writing the model
        monkeypatch.setattr(face_model, "MAX_DOWNLOAD_BYTES", 8)
        monkeypatch.setattr(face_model, "MODEL_URL", url)
        monkeypatch.setattr(face_model, "MODEL_SHA256", sha)
        r6 = face_model.resolve_face_model(s)
        assert r6["status"] == "failed" and "exceeds" in r6["error"] and not dest.exists()
    finally:
        srv.shutdown()
        srv.server_close()


def test_path_mode_empty_mode_and_doctor_description(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("fetch must not run unless CUTCRAFT_FACE_MODEL=auto")

    monkeypatch.setattr(face_model, "fetch_model", boom)
    off = _settings(tmp_path, face="")
    r = face_model.resolve_face_model(off)
    assert r == {"status": "motion", "source": "none", "path": None, "sha256": "", "error": ""}
    assert "motion-centroid" in face_model.describe(off)

    body = b"custom local model bytes"
    path = tmp_path / "my_yunet.onnx"
    path.write_bytes(body)
    custom = _settings(tmp_path, face=str(path))
    r = face_model.resolve_face_model(custom)
    assert r["status"] == "yunet" and r["source"] == "file" and r["path"] == str(path.resolve())
    assert r["sha256"] == hashlib.sha256(body).hexdigest() and "YuNet at" in face_model.describe(custom)

    missing = _settings(tmp_path, face=str(tmp_path / "nope.onnx"))
    r = face_model.resolve_face_model(missing)
    assert r["status"] == "failed" and r["source"] == "file" and "not found" in r["error"]
    assert "missing" in face_model.describe(missing)

    auto = _settings(tmp_path)
    assert "will fetch YuNet on first use" in face_model.describe(auto)
    dest = face_model.cache_path(auto)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b"wrong")
    assert "checksum mismatch" in face_model.describe(auto)


def _mini_project(tmp_path):
    src = tmp_path / "mini.mp4"
    ffmpeg(["-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=10:duration=1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src)])
    p = Workspace(tmp_path / "ws").create("face")
    a = ingest.ingest_file(p, src, src.name, move=False)
    a, _ = stage_derive(p, a)
    return p, a


def _gate(project, providers, assets, rules=None):
    out = type("O", (), {"data": {"assets": assets, "providers": providers}})()
    return GATES["face_index_ok"](GateContext(project=project, task={}, plan_before=None, plan_after=None, output=out,
                                              rules=rules or get_registry().get("visual_analyst").rules,
                                              assets={}, transcripts={}))


def test_stage_faces_records_model_resolution_and_gate_catches_seeded_defects(tmp_path, monkeypatch):
    p, a = _mini_project(tmp_path)
    off = _settings(tmp_path, face="")
    monkeypatch.setattr(face_model, "get_settings", lambda: off)
    assert STAGES["faces"] == "3"
    provider, cached = stage_faces(p, a)
    assert cached is False and provider == "motion"
    rep = read_json(p.analysis_path(f"faces_{a.asset_id}.json"), {})
    assert rep["model"] == {"status": "motion", "source": "none", "path": None, "sha256": "", "error": ""}
    assert _gate(p, {a.asset_id: "motion"}, [a.asset_id]).status == "passed"
    assert _gate(p, {a.asset_id: "none"}, [a.asset_id]).status == "skipped"

    def write(provider, model, tracks):
        p.analysis_path(f"faces_{a.asset_id}.json").write_text(
            json.dumps({"provider": provider, "tracks": [t.model_dump() for t in tracks], "model": model}), encoding="utf-8")

    track = [FaceTrack(track_id="face0", asset_id=a.asset_id,
                       boxes=[FaceBox(t_ms=0, x=0.5, y=0.5, w=0.3, h=0.4, score=0.9),
                              FaceBox(t_ms=500, x=0.51, y=0.5, w=0.3, h=0.4, score=0.9)])]
    model_file = tmp_path / "real_model.onnx"
    model_file.write_bytes(b"model-bytes")
    good_sha = hashlib.sha256(b"model-bytes").hexdigest()
    good_model = {"status": "yunet", "source": "file", "path": str(model_file), "sha256": good_sha, "error": ""}
    write("yunet", good_model, track)
    assert _gate(p, {a.asset_id: "yunet"}, [a.asset_id]).status == "passed"

    write("yunet", {**good_model, "status": "motion"}, track)
    assert _gate(p, {a.asset_id: "yunet"}, [a.asset_id]).status == "failed"
    write("yunet", {**good_model, "source": "none"}, track)
    assert _gate(p, {a.asset_id: "yunet"}, [a.asset_id]).status == "failed"
    write("yunet", {**good_model, "path": str(tmp_path / "gone.onnx")}, track)
    assert _gate(p, {a.asset_id: "yunet"}, [a.asset_id]).status == "failed"
    write("yunet", {**good_model, "sha256": "0" * 64}, track)
    assert _gate(p, {a.asset_id: "yunet"}, [a.asset_id]).status == "failed"
    write("yunet", good_model, track)
    p.analysis_path(f"faces_{a.asset_id}.json").write_text(json.dumps({"provider": "yunet", "tracks": [t.model_dump() for t in track]}), encoding="utf-8")
    assert _gate(p, {a.asset_id: "yunet"}, [a.asset_id]).status == "failed"  # no model record

    # auto mode with a fetched but non-ONNX file must degrade to provider none with the recorded reason
    body = b"not a real onnx file"
    srv, _handler, url = _server(body)
    monkeypatch.setattr(face_model, "MODEL_URL", url)
    monkeypatch.setattr(face_model, "MODEL_SHA256", hashlib.sha256(body).hexdigest())
    auto = _settings(tmp_path, face="auto")
    monkeypatch.setattr(face_model, "get_settings", lambda: auto)
    provider, cached = stage_faces(p, a, force=True)
    try:
        assert cached is False and provider == "none"
        rep = read_json(p.analysis_path(f"faces_{a.asset_id}.json"), {})
        assert rep["model"]["status"] == "yunet" and rep["model"]["source"] == "fetched"
        assert rep["model"]["error"] and rep["tracks"] == []
        assert face_model.cache_path(auto).is_file()
        assert _gate(p, {a.asset_id: "none"}, [a.asset_id]).status == "skipped"
    finally:
        srv.shutdown()
        srv.server_close()
    monkeypatch.setattr(face_model, "get_settings", lambda: off)
    assert stage_faces(p, a, force=True)[0] == "motion"

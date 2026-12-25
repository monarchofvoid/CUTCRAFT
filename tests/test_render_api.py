import subprocess, time, zipfile
import pytest
from fastapi.testclient import TestClient

from cutcraft.api.app import create_app
from cutcraft.brain import planner
from cutcraft.brain.providers.mock import MockProvider
from cutcraft.config import Settings
from cutcraft.core import ops
from cutcraft.core.store import Workspace
from cutcraft.kaggle import job_contract
from cutcraft.qc.checks import run_qc
from cutcraft.render.ffmpeg_renderer import render


def _probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height", "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout
    return out


def test_render_matches_profile_and_qc_passes(env):
    p = env["project"]
    plan = planner.generate_plan(p, "30 second short about pricing", MockProvider())
    ctx = planner.make_ctx(p, "user")
    plan, *_ = ops.execute(plan, "set_transition", {"clip_id": plan.clips[1].id, "kind": "fade", "duration_ms": 400}, ctx)
    plan = p.commit_plan(plan, "fade", "user")
    man = render(p, plan, "preview")
    out = p.resolve(man["path"])
    assert "h264,video,540,960" in _probe(out) and "aac" in _probe(out)
    rep = run_qc(p, plan, man)
    assert rep.status in ("passed", "passed_with_warnings") and not [c for c in rep.checks if c.status == "failed"]


def test_qc_detects_injected_black_and_silence(env, tmp_path):
    p = env["project"]
    bad = p.resolve("renders/preview/render_bad.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=black:s=540x960:r=30:d=6", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "6", "-c:v", "libx264", "-c:a", "aac", str(bad)], check=True)
    plan = p.plan()
    rep = run_qc(p, plan, {"render_id": "bad", "path": p.rel(bad), "expected_ms": 6000, "width": 540, "height": 960})
    st = {c.name: c.status for c in rep.checks}
    assert st["black_frames"] == "warning" and st["audio_holes"] == "warning"
    rep = run_qc(p, plan, {"render_id": "bad", "path": p.rel(bad), "expected_ms": 20000, "width": 540, "height": 960})
    assert {c.name: c.status for c in rep.checks}["duration"] == "failed"


def _client(tmp_path, **kw):
    s = Settings(home=tmp_path / "ws", asr_provider="mock", llm_provider="mock", **kw)
    return TestClient(create_app(s), base_url="http://127.0.0.1"), s


def _wait(c, jid, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.5)
    raise TimeoutError


def test_full_api_flow(env, tmp_path):
    c, _ = _client(tmp_path)
    pid = c.post("/api/projects", json={"name": "api"}).json()["id"]
    with open(env["src"], "rb") as f:
        r = c.post(f"/api/projects/{pid}/assets", files={"file": ("sample_talk.mp4", f, "video/mp4")})
    assert r.status_code == 200, r.text
    aid = r.json()["asset_id"]
    words = __import__("json").loads(env["src"].with_suffix(".transcript.json").read_text())["words"]
    assert c.put(f"/api/projects/{pid}/assets/{aid}/transcript", json={"asset_id": aid, "language": "en", "words": words}).status_code == 200
    assert _wait(c, c.post(f"/api/projects/{pid}/analyze").json()["job"])["status"] == "done"
    an = c.get(f"/api/projects/{pid}/analysis").json()["transcripts"][aid]
    assert len(an["words"]) == len(words) and not an["is_placeholder"]  # analysis must not overwrite an imported transcript
    assert _wait(c, c.post(f"/api/projects/{pid}/generate", json={"brief": "30 second punchy short", "target_duration_s": 30}).json()["job"])["status"] == "done"
    pd = c.get(f"/api/projects/{pid}/plan").json()
    cid = pd["plan"]["clips"][0]["id"]
    r = c.post(f"/api/projects/{pid}/ops", json={"tool": "set_speed", "params": {"clip_id": cid, "speed": 1.1}})
    assert r.status_code == 200 and r.json()["plan"]["clips"][0]["speed"] == 1.1
    assert c.post(f"/api/projects/{pid}/ops", json={"tool": "set_speed", "params": {"clip_id": cid, "speed": 5}}).status_code == 422
    assert c.post(f"/api/projects/{pid}/undo").json()["plan"]["clips"][0]["speed"] == 1.0
    j = _wait(c, c.post(f"/api/projects/{pid}/render", json={"kind": "preview"}).json()["job"])
    assert j["status"] == "done" and j["result"]["qc"]["status"] != "failed"
    m = c.get(f"/media/{pid}/{j['result']['render']['path']}")
    assert m.status_code == 200 and m.headers["content-type"].startswith("video/")
    z = c.get(f"/api/projects/{pid}/bundle")
    assert z.status_code == 200 and z.content[:2] == b"PK"


def test_api_blocks_traversal_originals_and_foreign_imports(env, tmp_path):
    c, s = _client(tmp_path)
    pid = c.post("/api/projects", json={"name": "sec"}).json()["id"]
    assert c.get(f"/media/{pid}/../../cutcraft.db").status_code in (403, 404)
    assert c.get(f"/media/{pid}/project.json").status_code == 404  # not on the serve whitelist
    assert c.post(f"/api/projects/{pid}/import", json={"path": "/etc/passwd"}).status_code == 403
    assert c.get("/api/projects/..%2f..%2fx").status_code == 404
    assert c.post("/api/projects", json={"name": "x"}, headers={"origin": "http://evil.example"}).status_code == 403


def test_token_required_when_set(tmp_path):
    c, _ = _client(tmp_path, token="s3cret")
    assert c.get("/api/projects").status_code == 401
    assert c.get("/api/projects", headers={"x-cutcraft-token": "wrong"}).status_code == 401
    r = c.get("/api/projects?token=s3cret")
    assert r.status_code == 200 and "cc_token" in r.headers.get("set-cookie", "")
    assert c.get("/api/projects").status_code == 200  # cookie persisted


def test_kaggle_bundle_roundtrip_and_tamper_detection(env, tmp_path):
    p = env["project"]
    z = job_contract.pack_job(p, tmp_path / "jobs")
    res = job_contract.run_bundle(z, tmp_path / "out")
    # fresh project receives the GPU result
    ws = Workspace(tmp_path / "ws2")
    q = ws.create("recv")
    q.put_asset(env["asset"])
    out = job_contract.ingest_result(q, res)
    assert out["transcripts"] == 1 and q.load_candidates()
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(res) as zin, zipfile.ZipFile(bad, "w") as zout:
        for n in zin.namelist():
            data = zin.read(n)
            zout.writestr(n, data.replace(b"\"model\"", b"\"modex\"") if n == "analysis.json" else data)
    with pytest.raises(ValueError, match="checksum"):
        job_contract.ingest_result(q, bad)


def test_filtergraph_is_passed_inline_not_via_removed_option(env, monkeypatch):
    """Regression: FFmpeg 8 removed -filter_complex_script; a fresh winget install failed with 'Option not found'."""
    from cutcraft.render import ffmpeg_renderer as fr
    seen = {}

    def fake(args, total_ms, cb, cwd=None, cancel=None):
        seen["args"] = [str(a) for a in args]
        open(args[-1], "wb").write(b"x")
        return ""

    monkeypatch.setattr(fr, "ffmpeg_with_progress", fake)
    monkeypatch.setattr(fr, "sha256_file", lambda p: "0")
    p = env["project"]
    plan = planner.generate_plan(p, "short about pricing", MockProvider())
    fr.render(p, plan, "preview")
    assert "-filter_complex_script" not in seen["args"]
    i = seen["args"].index("-filter_complex")
    assert "[vout]" in seen["args"][i + 1] and "[aout]" in seen["args"][i + 1]


# ----------------------------------------------------------------------------- sounds, effects, mixing
def test_sound_ops_and_validation(env):
    from cutcraft import sfx
    from cutcraft.media import ingest
    p = env["project"]
    f = sfx.make_sfx("whoosh", env["tmp"])
    a = ingest.ingest_file(p, f, "sfx_whoosh.wav", role="sfx", move=False)
    plan = planner.generate_plan(p, "30 second short about pricing", MockProvider())
    ctx = planner.make_ctx(p, "user")
    plan, msg, _ = ops.execute(plan, "add_sound", {"asset_id": a.asset_id, "start_ms": 4000}, ctx)
    sid = plan.sounds[0].id
    assert plan.sounds[0].kind == "sfx" and plan.sounds[0].duration_ms <= a.duration_ms
    plan, *_ = ops.execute(plan, "update_sound", {"sound_id": sid, "start_ms": 5000, "gain_db": -3, "fade_out_ms": 200}, ctx)
    assert plan.sounds[0].start_ms == 5000 and plan.sounds[0].gain_db == -3
    with pytest.raises(ops.OpError):
        ops.execute(plan, "add_sound", {"asset_id": env["asset"].asset_id}, ctx)  # footage is not a sound
    with pytest.raises(ops.OpError):
        ops.execute(plan, "update_sound", {"sound_id": "nope", "gain_db": 0}, ctx)
    plan, *_ = ops.execute(plan, "set_clip_audio", {"clip_id": plan.clips[0].id, "fx": "clean_voice", "fade_in_ms": 150}, ctx)
    assert plan.clips[0].fx == "clean_voice"
    plan, *_ = ops.execute(plan, "duplicate_clip", {"clip_id": plan.clips[0].id}, ctx)
    assert plan.clips[1].src_in_ms == plan.clips[0].src_in_ms
    plan, *_ = ops.execute(plan, "remove_sound", {"sound_id": sid}, ctx)
    assert plan.sounds == []


@pytest.mark.parametrize("fx", ["clean_voice", "podcast", "radio", "warm", "denoise"])
def test_every_voice_effect_renders(env, fx):
    p = env["project"]
    plan = planner.generate_plan(p, "short about pricing", MockProvider())
    ctx = planner.make_ctx(p, "user")
    for c in list(plan.clips):
        plan, *_ = ops.execute(plan, "set_clip_audio", {"clip_id": c.id, "fx": fx, "fade_in_ms": 100, "fade_out_ms": 100}, ctx)
    plan = p.commit_plan(plan, fx, "user")
    man = render(p, plan, "preview")
    assert run_qc(p, plan, man).status != "failed"


def test_mix_with_music_duck_sfx_and_free_music_renders(env):
    from cutcraft import sfx
    from cutcraft.media import ingest
    p = env["project"]
    a = ingest.ingest_file(p, sfx.make_sfx("impact", env["tmp"]), "sfx_impact.wav", role="sfx", move=False)
    music = env["music"]
    plan = planner.generate_plan(p, "30 second short about pricing", MockProvider())
    ctx = planner.make_ctx(p, "user")
    plan, *_ = ops.execute(plan, "add_sound", {"asset_id": a.asset_id, "start_ms": 1000}, ctx)
    plan, *_ = ops.execute(plan, "add_sound", {"asset_id": music.asset_id, "start_ms": 2000, "duration_ms": 6000}, ctx)
    # v3 storage normalises sound order to music-then-sfx, so locate sounds by asset_id instead of index
    sfx_sound = next(s for s in plan.sounds if s.asset_id == a.asset_id)
    music_sound = next(s for s in plan.sounds if s.asset_id == music.asset_id)
    plan, *_ = ops.execute(plan, "update_sound", {"sound_id": music_sound.id, "ducking": False, "fade_in_ms": 500}, ctx)
    plan = p.commit_plan(plan, "mix", "user")
    man = render(p, plan, "preview")
    rep = run_qc(p, plan, man)
    assert rep.status != "failed", [c for c in rep.checks if c.status == "failed"]
    # the sound effect must actually be audible: render a version without it and compare loudness near 1.0-1.6 s
    import re
    def rms(path):
        out = subprocess.run(["ffmpeg", "-hide_banner", "-ss", "1.0", "-t", "0.6", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr
        return float(re.search(r"max_volume: (-?[0-9.]+)", out).group(1))
    plan2, *_ = ops.execute(plan, "remove_sound", {"sound_id": sfx_sound.id}, ctx)
    man2 = render(p, p.commit_plan(plan2, "no sfx", "user"), "preview")
    assert rms(p.resolve(man["path"])) > rms(p.resolve(man2["path"])) + 1.0


def test_sfx_and_waveform_api(env, tmp_path):
    c, _ = _client(tmp_path)
    pid = c.post("/api/projects", json={"name": "snd"}).json()["id"]
    cat = c.get("/api/sfx").json()
    assert {x["name"] for x in cat} >= {"whoosh", "pop", "riser"}
    a1 = c.post(f"/api/projects/{pid}/sfx", json={"name": "whoosh"}).json()
    a2 = c.post(f"/api/projects/{pid}/sfx", json={"name": "whoosh"}).json()
    assert a1["asset_id"] == a2["asset_id"] and a1["role"] == "sfx"  # created once, reused
    assert c.post(f"/api/projects/{pid}/sfx", json={"name": "../x"}).status_code == 404
    w = c.get(f"/api/projects/{pid}/waveform/{a1['asset_id']}").json()
    assert w["step_ms"] == 20 and 40 <= len(w["peaks"]) <= 50 and max(w["peaks"]) == 255
    m = c.get(f"/media/{pid}/{a1['relative_path']}", headers={"range": "bytes=0-99"})
    assert m.status_code == 206 and len(m.content) == 100  # browsers need range requests to seek audio/video


def test_asset_frame_endpoint_tiles_and_caches(tmp_path):
    """Filmstrip tiles: one JPEG per (asset, second, width), cached on disk."""
    c, s = _client(tmp_path)
    pid = c.post("/api/projects", json={"name": "frames"}).json()["id"]
    from cutcraft import demo as _demo

    src = _demo.make_sample(tmp_path / "src")
    with open(src, "rb") as fh:
        up = c.post(f"/api/projects/{pid}/assets?role=footage", files={"file": (src.name, fh, "video/mp4")})
    assert up.status_code == 200, up.text
    aid = up.json()["asset_id"]

    r = c.get(f"/api/projects/{pid}/assets/{aid}/frame?t_ms=1500&w=160")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert r.content[:2] == b"\xff\xd8"  # JPEG magic
    assert "immutable" in r.headers.get("cache-control", "")
    cache_file = s.home / "projects" / pid / "assets" / "frames" / f"{aid}_1_160.jpg"
    assert cache_file.exists()
    mtime = cache_file.stat().st_mtime_ns
    r2 = c.get(f"/api/projects/{pid}/assets/{aid}/frame?t_ms=1999&w=160")  # same second bucket
    assert r2.status_code == 200 and cache_file.stat().st_mtime_ns == mtime  # served from cache
    assert c.get(f"/api/projects/{pid}/assets/nope/frame").status_code == 404
    assert c.get(f"/api/projects/{pid}/assets/{aid}/frame?t_ms=999999999").status_code == 200  # clamps to duration


def test_ui_assets_cannot_be_served_stale(env, tmp_path):
    """Regression: after an update Chrome ran an OLD cached main.js against the NEW index.html ('Cannot set properties of null')."""
    c, _ = _client(tmp_path)
    r = c.get("/")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    import re
    urls = re.findall(r'(?:src|href)="(/static/[^"]+)"', r.text)
    assert urls and all("?v=" in u for u in urls), urls  # every script/stylesheet URL carries a content version
    assert len({u.split("?v=")[1] for u in urls}) == 1
    js = c.get(urls[-1])
    assert js.status_code == 200 and js.headers["cache-control"] == "no-cache"
    from cutcraft.api.app import ui_version, UI_DIR
    v1 = ui_version()
    # The legacy js/ tree is gone (Vue dist serving); probe with a temp file
    # under UI_DIR instead — any UI file change must rotate the version.
    f = UI_DIR / "_version_probe.tmp"
    try:
        f.write_text("probe", encoding="utf-8")
        assert ui_version() != v1  # editing any UI file changes the URLs, so browsers must refetch
    finally:
        f.unlink(missing_ok=True)
    assert ui_version() == v1

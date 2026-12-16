import httpx, json, time, sys
sys.path.insert(0, "/home/claude/cutcraft")
from pathlib import Path
from cutcraft import demo
c = httpx.Client(base_url="http://127.0.0.1:8801", timeout=300)
src = demo.make_sample(Path("/tmp/uiws/_src"))
music = demo.make_music(Path("/tmp/uiws/_src"))
pid = c.post("/api/projects", json={"name": "UI test"}).json()["id"]
a = c.post(f"/api/projects/{pid}/assets", files={"file": (src.name, open(src, "rb"), "video/mp4")}).json()
m = c.post(f"/api/projects/{pid}/assets?role=music", files={"file": (music.name, open(music, "rb"), "audio/mp4")}).json()
words = json.loads(src.with_suffix(".transcript.json").read_text())["words"]
c.put(f"/api/projects/{pid}/assets/{a['asset_id']}/transcript", json={"asset_id": a["asset_id"], "language": "en", "words": words})
def wait(j):
    while True:
        r = c.get(f"/api/jobs/{j}").json()
        if r["status"] in ("done", "failed"): return r
        time.sleep(0.5)
print("analyze", wait(c.post(f"/api/projects/{pid}/analyze").json()["job"])["status"])
print("generate", wait(c.post(f"/api/projects/{pid}/generate", json={"brief": "punchy 30 second short about pricing mistakes", "target_duration_s": 30}).json()["job"])["status"])
sf = c.post(f"/api/projects/{pid}/sfx", json={"name": "whoosh"}).json()
plan = c.get(f"/api/projects/{pid}/plan").json()["plan"]
def op(tool, params):
    r = c.post(f"/api/projects/{pid}/ops", json={"tool": tool, "params": params}); assert r.status_code == 200, r.text; return r.json()
op("add_sound", {"asset_id": sf["asset_id"], "start_ms": 9000})
op("set_audio_mix", {"music_asset_id": m["asset_id"]})
op("add_overlay", {"text": "Pricing mistakes", "start_ms": 0, "duration_ms": 2500})
op("set_clip_audio", {"clip_id": plan["clips"][0]["id"], "fx": "clean_voice"})
op("set_transition", {"clip_id": plan["clips"][1]["id"], "kind": "fade", "duration_ms": 400})
open("/tmp/pid.txt", "w").write(pid); print("PID", pid)

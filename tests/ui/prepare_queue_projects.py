import httpx, json, sys
from pathlib import Path
sys.path.insert(0, "/home/claude/cutcraft")
from cutcraft import demo
c = httpx.Client(base_url="http://127.0.0.1:8801", timeout=300)
src = demo.make_sample(Path("/tmp/uiws/_src")); music = demo.make_music(Path("/tmp/uiws/_src"))
words = json.loads(src.with_suffix(".transcript.json").read_text())["words"]
ids = {}
for name in ("Run A", "Run B (review)", "Run C (cancel)"):
    pid = c.post("/api/projects", json={"name": name}).json()["id"]
    a = c.post(f"/api/projects/{pid}/assets", files={"file": (src.name, open(src, "rb"), "video/mp4")}).json()
    c.post(f"/api/projects/{pid}/assets?role=music", files={"file": (music.name, open(music, "rb"), "audio/mp4")})
    c.put(f"/api/projects/{pid}/assets/{a['asset_id']}/transcript", json={"asset_id": a["asset_id"], "language": "en", "words": words})
    ids[name] = pid
json.dump(ids, open("/tmp/qids.json", "w")); print(ids)

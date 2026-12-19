"""Wave A visual_analyst - per-shot OCR text via the vision provider: keyframe/provider cache, offline degrade, gate."""
import json

from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.agents.visual_analyst import gates as _gates  # noqa: F401  (registers the gates)
from cutcraft.analysis.pipeline import STAGES, stage_derive, stage_ocr, stage_scenes
from cutcraft.core.store import Workspace
from cutcraft.media import ingest, ocr
from cutcraft.media.ffmpeg import ffmpeg
from cutcraft.tools.registry import ToolBelt

W, H = 320, 180


def _two_shot_video(path):
    ffmpeg(["-y", "-f", "lavfi", "-i", f"testsrc=size={W}x{H}:rate=15:duration=2",
            "-f", "lavfi", "-i", f"color=c=gray:s={W}x{H}:r=15:d=2",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)])
    return path


def _project(tmp_path, name="ocr"):
    mp4 = _two_shot_video(tmp_path / "two.mp4")
    p = Workspace(tmp_path / "ws").create(name)
    a = ingest.ingest_file(p, mp4, mp4.name, move=False)
    a, _ = stage_derive(p, a)
    return p, a


class FakeVision:
    name = "fake:vision-v1"

    def __init__(self, responses=None, fail=False):
        self.fail, self.responses, self.calls = fail, list(responses or []), []

    def describe_frames(self, images, prompt):
        if self.fail:
            raise RuntimeError("vision endpoint down")
        self.calls.append(([str(x) for x in images], prompt))
        if self.responses:
            return self.responses[(len(self.calls) - 1) % len(self.responses)]
        return "  text " + "x" * 400


class OtherVision(FakeVision):
    name = "fake:vision-v2"


def test_ocr_reads_text_caches_per_keyframe_and_provider(tmp_path):
    p, a = _project(tmp_path)
    stage_scenes(p, a)
    fake = FakeVision(["  ACME   SALE\n\n 50% off  ", "NONE", "NEW TEXT"])
    report, cached = stage_ocr(p, a, provider=fake)
    assert cached is False and report["provider"] == fake.name and report["requested"] == fake.name
    scenes = sorted((s for s in p.load_scenes() if s.asset_id == a.asset_id), key=lambda s: s.start_ms)
    assert len(scenes) == 2 and len(fake.calls) == 2
    assert all(len(imgs) == 1 and prompt.startswith("Read all on-screen text") for imgs, prompt in fake.calls)
    shots = report["shots"]
    assert [s["shot_id"] for s in shots] == [s.scene_id for s in scenes]
    assert shots[0]["text"] == "ACME SALE\n50% off"
    assert shots[1]["text"] == ""  # NONE means no on-screen text, recorded as a success
    assert all(s["provider"] == fake.name and s["keyframe_sha256"] and not s["error"] for s in shots)
    assert stage_ocr(p, a, provider=fake) == (report, True)
    assert len(fake.calls) == 2  # manifest cache: no provider call

    changed = p.resolve(scenes[0].keyframe)
    changed.write_bytes(changed.read_bytes() + b"x")
    report2 = ocr.read_shots(p, a, fake)
    assert len(fake.calls) == 3  # only the changed keyframe is re-read
    assert report2["shots"][0]["keyframe_sha256"] != shots[0]["keyframe_sha256"]
    assert report2["shots"][0]["text"] == "NEW TEXT"
    assert report2["shots"][1]["text"] == ""
    assert report2["shots"][1]["keyframe_sha256"] == shots[1]["keyframe_sha256"]

    other = OtherVision(["OTHER TEXT", "NONE"])
    report3, cached3 = stage_ocr(p, a, provider=other)
    assert cached3 is False and report3["provider"] == other.name
    assert len(other.calls) == 2  # a different provider gets its own OCR pass
    assert report3["shots"][0]["text"] == "OTHER TEXT"


def test_ocr_caps_long_text_and_degrades_honestly_offline(tmp_path):
    p, a = _project(tmp_path, "ocr_edge")
    stage_scenes(p, a)
    long_report, _ = stage_ocr(p, a, provider=FakeVision(["y" * 500]))
    assert all(len(s["text"]) == ocr.MAX_OCR_CHARS == 300 and not s["error"] for s in long_report["shots"])

    fake = FakeVision(fail=True)
    report, cached = stage_ocr(p, a, provider=fake, force=True)
    assert cached is False and report["provider"] == "none" and report["requested"] == fake.name
    assert "RuntimeError" in report["note"]
    assert all(not s["text"] and s["error"] for s in report["shots"])
    assert report["shots"][0]["error"] == report["note"] and report["shots"][1]["error"] == "not attempted"
    assert p.analysis_path(f"ocr_{a.asset_id}.json").is_file()
    assert stage_ocr(p, a, provider=fake)[1] is True


def test_ocr_tool_offline_and_manifest(tmp_path, env):
    p, a = _project(tmp_path, "ocr_tool")
    reg = get_registry()
    belt = ToolBelt("visual_analyst", reg.get("visual_analyst").manifest.tools, p)
    r = belt.call("ocr_frames", asset_id=a.asset_id)
    assert r["cached"] is False and r["provider"] == "none" and r["requested"] == "mock:rules-v1"
    assert r["with_text"] == 0 and r["texts"] == [] and "ProviderUnsupported" in r["note"]
    assert belt.call("ocr_frames", asset_id=a.asset_id)["cached"] is True
    m = reg.get("visual_analyst").manifest
    assert "ocr_frames" in m.tools and "ocr_frames_valid" in {g.name for g in m.gates}
    assert reg.get("visual_analyst").rules["max_ocr_chars"] == ocr.MAX_OCR_CHARS
    assert STAGES["ocr"] == "1"


def _gate(p, providers):
    out = type("O", (), {"data": {"ocr_providers": providers}})()
    return GATES["ocr_frames_valid"](GateContext(project=p, task={}, plan_before=None, plan_after=None, output=out,
                                                 rules=get_registry().get("visual_analyst").rules, assets={}, transcripts={}))


def test_ocr_frames_gate_passes_and_catches_seeded_defects(tmp_path):
    p, a = _project(tmp_path, "ocr_gate")
    stage_scenes(p, a)
    assert _gate(p, {a.asset_id: "none"}).status == "skipped"
    fake = FakeVision(["ON SCREEN", "NONE"])
    stage_ocr(p, a, provider=fake)
    assert _gate(p, {a.asset_id: fake.name}).status == "passed"  # an empty text shot is valid
    path = p.analysis_path(f"ocr_{a.asset_id}.json")
    good = json.loads(path.read_text(encoding="utf-8"))

    def check(mutator):
        bad = json.loads(json.dumps(good))
        mutator(bad)
        path.write_text(json.dumps(bad), encoding="utf-8")
        return _gate(p, {a.asset_id: fake.name}).status

    assert check(lambda r: r["shots"][0].update(text="x" * 301)) == "failed"
    assert check(lambda r: r["shots"][0].update(error="model failed")) == "failed"
    assert check(lambda r: r["shots"][0].update(text=None)) == "failed"
    assert check(lambda r: r["shots"][0].update(start_ms=r["shots"][0]["start_ms"] + 1)) == "failed"
    assert check(lambda r: r["shots"][0].update(provider="")) == "failed"
    assert check(lambda r: r["shots"][0].update(keyframe_sha256="")) == "failed"
    assert check(lambda r: r["shots"].pop()) == "failed"
    assert check(lambda r: r.update(provider="fake:other")) == "failed"
    path.unlink()
    assert _gate(p, {a.asset_id: fake.name}).status == "failed"

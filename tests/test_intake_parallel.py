"""Wave A intake: audio extraction + ASR run in parallel with proxy/scene/face/shot/colour work."""
import json
import threading
from pathlib import Path

import pytest

from cutcraft.analysis.pipeline import run_analysis
from cutcraft.core.schemas import Transcript, Word
from cutcraft.core.store import Workspace
from cutcraft.media import ingest
from cutcraft.media.ffmpeg import ffmpeg


def _tiny(path: Path) -> Path:
    ffmpeg(["-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=30:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)])
    return path


def _transcript(asset_id: str) -> Transcript:
    return Transcript(asset_id=asset_id, language="en", model="sync", words=[Word(text="hello", start_ms=100, end_ms=500, prob=0.9)])


class SyncASR:
    name = "sync"

    def __init__(self, started: threading.Event | None = None):
        self.started = started

    def transcribe(self, audio, asset_id, language=None, *, silences=None, duration_ms=0, sidecar_for=None):
        if self.started:
            self.started.set()
        return _transcript(asset_id)


class BrokenASR:
    name = "broken"

    def transcribe(self, audio, asset_id, language=None, **kw):
        raise RuntimeError("asr exploded")


def _project(tmp_path):
    p = Workspace(tmp_path / "ws").create("parallel")
    a = ingest.ingest_file(p, _tiny(tmp_path / "tiny.mp4"), "tiny.mp4", move=False)
    return p, a


def test_asr_starts_while_the_proxy_is_still_building(tmp_path, monkeypatch):
    p, a = _project(tmp_path)
    asr_started = threading.Event()
    real = ingest.build_derivatives

    def slow_proxy(project, asset, **kw):
        assert asr_started.wait(5), "ASR did not start before the proxy was built"
        return real(project, asset, **kw)

    monkeypatch.setattr(ingest, "build_derivatives", slow_proxy)
    summary = run_analysis(p, asr=SyncASR(asr_started))
    assert summary["asr"] == "sync" and summary["assets"][a.asset_id]["words"] == 1
    assert not summary["assets"][a.asset_id]["placeholder"]

    asset = p.asset(a.asset_id)
    assert p.resolve(asset.proxy_path).exists() and p.resolve(asset.audio_path).exists()
    manifest = json.loads(p.analysis_path("manifest.json").read_text(encoding="utf-8"))[a.asset_id]
    assert {"derive", "audio", "scenes", "faces", "shots", "colour", "asr", "diar"} <= set(manifest)
    assert p.load_transcript(a.asset_id).words[0].text == "hello"

    # a second run is fully cached; a forced run re-derives audio and proxy without racing on the WAV
    again = run_analysis(p, asr=SyncASR(asr_started))
    assert again["assets"][a.asset_id]["words"] == 1
    forced = run_analysis(p, asr=SyncASR(asr_started), force=True)
    assert forced["assets"][a.asset_id]["words"] == 1 and p.resolve(p.asset(a.asset_id).audio_path).exists()


def test_audio_thread_failure_surfaces_on_the_main_thread(tmp_path):
    p, a = _project(tmp_path)
    with pytest.raises(RuntimeError, match="asr exploded"):
        run_analysis(p, asr=BrokenASR())
    assert p.resolve(p.asset(a.asset_id).audio_path).exists()


def test_intake_analysis_completes_within_regression_bound(tmp_path):
    """R3.1: intake analysis (parallel audio/ASR + proxy) should complete in bounded time.
    Reports wall-clock time; bound is generous to avoid flakiness on slow CI but catches regressions."""
    import time
    p, a = _project(tmp_path)
    t0 = time.monotonic()
    summary = run_analysis(p, asr=SyncASR())
    elapsed = time.monotonic() - t0
    assert summary["assets"][a.asset_id]["words"] == 1
    assert elapsed < 120, f"intake analysis took {elapsed:.1f}s, expected < 120s"
    print(f"\n[intake benchmark] run_analysis: {elapsed:.1f}s")

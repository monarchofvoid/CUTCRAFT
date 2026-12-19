"""Wave A visual_analyst - visual active speaker (mouth motion correlated with audio) and its gate."""
import json
import wave

import numpy as np

from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.agents.visual_analyst import gates as _gates  # noqa: F401  (registers the gates)
from cutcraft.analysis.pipeline import stage_active_speaker, stage_derive
from cutcraft.core.schemas import Diarisation, FaceBox, FaceTrack, SpeakerTurn
from cutcraft.core.store import Workspace
from cutcraft.media import ingest
from cutcraft.media.ffmpeg import ffmpeg
from cutcraft.tools.registry import ToolBelt

W, H, FPS, TURNS = 320, 180, 10, 4
FACES = [("face0", 0.25), ("face1", 0.75)]
MOUTH_PATTERN = (100, 140, 138, 98)  # |diffs| = 40, 2, 40, 2: high motion on even hops


def _talking_pair(tmp_path):
    """A 6 s clip with two face-like boxes; only the active turn's mouth moves, in sync with the audio envelope."""
    raw = tmp_path / "frames.raw"
    frames = bytearray()
    for k in range(FPS * 6):
        img = np.full((H, W), 40, np.uint8)
        speaking = k // 15 % 2  # 1.5 s turns: face0, face1, face0, face1
        for n, (name, cx) in enumerate(FACES):
            x0, x1 = int((cx - 0.11) * W), int((cx + 0.11) * W)
            y0, y1 = int(0.3 * H), int(0.7 * H)
            img[y0:y1, x0:x1] = 110
            mx0, mx1 = int((cx - 0.055) * W), int((cx + 0.055) * W)
            my0, my1 = int(0.565 * H), int(0.635 * H)
            img[my0:my1, mx0:mx1] = MOUTH_PATTERN[k % 4] if n == speaking else 60
        frames += img.tobytes()
    raw.write_bytes(bytes(frames))
    wav = tmp_path / "voice.wav"
    sr, n_per_hop = 16000, 1600
    t = np.arange(n_per_hop) / sr
    data = np.concatenate([
        (0.40 if k % 2 == 0 else 0.03) * np.sin(2 * np.pi * 220 * t) for k in range(FPS * 6)
    ])
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((data * 32767).astype(np.int16).tobytes())
    mp4 = tmp_path / "pair.mp4"
    ffmpeg(["-y", "-f", "rawvideo", "-pix_fmt", "gray", "-video_size", f"{W}x{H}", "-framerate", str(FPS), "-i", str(raw),
            "-i", str(wav), "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-shortest", str(mp4)])
    return mp4


def _write_analysis(p, aid, face_provider="yunet"):
    tracks = [FaceTrack(track_id=name, asset_id=aid, boxes=[FaceBox(t_ms=t, x=cx, y=0.5, w=0.22, h=0.4, score=0.9)
                                                           for t in range(0, 6001, 400)]) for name, cx in FACES]
    p.analysis_path(f"faces_{aid}.json").write_text(json.dumps({"provider": face_provider, "tracks": [t.model_dump() for t in tracks]}), encoding="utf-8")
    turns = [SpeakerTurn(speaker="S1" if k % 2 == 0 else "S2", start_ms=k * 1500, end_ms=(k + 1) * 1500) for k in range(TURNS)]
    d = Diarisation(asset_id=aid, provider="mfcc_agglomerative", confidence=0.9, speakers=["S1", "S2"], turns=turns)
    p.analysis_path(f"diar_{aid}.json").write_text(json.dumps(d.model_dump()), encoding="utf-8")


def _project(tmp_path, name="active"):
    mp4 = _talking_pair(tmp_path)
    p = Workspace(tmp_path / "ws").create(name)
    a = ingest.ingest_file(p, mp4, mp4.name, move=False)
    a, _ = stage_derive(p, a)
    return p, a


def test_visual_active_speaker_matches_all_turns_in_a_two_person_golden_clip(tmp_path):
    p, a = _project(tmp_path)
    _write_analysis(p, a.asset_id)
    report, cached = stage_active_speaker(p, a)
    assert cached is False and report["provider"] == "mouth_motion" and report["face_provider"] == "yunet"
    assert report["tracks"] == ["face0", "face1"]
    assert report["assigned"] == 4 and report["ambiguous"] == 0
    assert [t["track_id"] for t in report["turns"]] == ["face0", "face1", "face0", "face1"]
    assert report["speaker_tracks"] == {"S1": "face0", "S2": "face1"}
    assert all(t["correlation"] >= 0.5 and t["margin"] > 0.2 for t in report["turns"])
    assert stage_active_speaker(p, a) == (report, True)


def test_visual_active_speaker_degrades_honestly_and_is_registered(tmp_path, env):
    p, a = _project(tmp_path)
    _write_analysis(p, a.asset_id)
    reg = get_registry()
    belt = ToolBelt("visual_analyst", reg.get("visual_analyst").manifest.tools, p)
    r = belt.call("active_speaker", asset_id=a.asset_id)
    assert r["cached"] is False and r["provider"] == "mouth_motion" and r["assigned"] == 4
    assert r["speaker_tracks"] == {"S1": "face0", "S2": "face1"}
    assert belt.call("active_speaker", asset_id=a.asset_id)["cached"] is True
    m = reg.get("visual_analyst").manifest
    assert "active_speaker" in m.tools and "active_speaker_valid" in {g.name for g in m.gates}
    assert reg.get("visual_analyst").rules["min_active_speaker_corr"] == 0.25

    _write_analysis(p, a.asset_id, face_provider="motion")
    report, _ = stage_active_speaker(p, a, force=True)
    assert report["provider"] == "none" and report["turns"] == [] and "YuNet" in report["note"]


def _gate(p, providers):
    out = type("O", (), {"data": {"active_speaker_providers": providers}})()
    return GATES["active_speaker_valid"](GateContext(project=p, task={}, plan_before=None, plan_after=None, output=out,
                                                     rules=get_registry().get("visual_analyst").rules, assets={}, transcripts={}))


def test_active_speaker_gate_passes_and_catches_seeded_defects(tmp_path):
    p, a = _project(tmp_path)
    _write_analysis(p, a.asset_id)
    stage_active_speaker(p, a)
    assert _gate(p, {a.asset_id: "none"}).status == "skipped"
    assert _gate(p, {a.asset_id: "mouth_motion"}).status == "passed"
    path = p.analysis_path(f"active_speaker_{a.asset_id}.json")
    good = json.loads(path.read_text(encoding="utf-8"))

    def check(mutator):
        bad = json.loads(json.dumps(good))
        mutator(bad)
        path.write_text(json.dumps(bad), encoding="utf-8")
        out = _gate(p, {a.asset_id: "mouth_motion"})
        assert out.status == "failed", out
        return out

    assert check(lambda r: r["turns"][0].update(start_ms=r["turns"][0]["start_ms"] + 100))
    assert check(lambda r: r["turns"][0].update(track_id="ghost"))
    assert check(lambda r: r["turns"][0].update(correlation=0.1))
    assert check(lambda r: r.update(assigned=3))
    assert check(lambda r: r["speaker_tracks"].update(S2="face0"))
    assert check(lambda r: r.update(provider="fake"))
    path.unlink()
    assert _gate(p, {a.asset_id: "mouth_motion"}).status == "failed"

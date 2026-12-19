"""Visual active-speaker detection (Phase 3 Wave A): mouth-region motion correlated with audio per diarised turn.

Needs real face boxes (YuNet tracks); with the motion-centroid fallback or without diarised turns it reports
provider 'none' instead of guessing. Only the lower face region moves with speech; each track's frame-to-frame
mouth motion is correlated with the audio envelope inside every speaker turn, and the best track wins when it
clears both a minimum correlation and a margin over the runner-up.
"""
from __future__ import annotations

import shutil
import tempfile
import wave
from pathlib import Path

import numpy as np

from ..core.schemas import FaceBox, FaceTrack, MediaAsset
from ..core.store import Project
from .ffmpeg import ffmpeg

FPS = 10.0
W, H = 320, 180
MIN_CORR = 0.25
MIN_MARGIN = 0.05
MIN_FRAMES = 5
BOX_TOLERANCE_MS = 600


def _frames(project: Project, asset: MediaAsset) -> np.ndarray:
    tmp = Path(tempfile.mkdtemp(prefix="cutcraft_speaker_"))
    raw = tmp / "frames.raw"
    src = project.resolve(asset.proxy_path or asset.relative_path)
    try:
        ffmpeg(["-y", "-i", str(src), "-vf", f"fps={FPS:g},scale={W}:{H},format=gray", "-f", "rawvideo", str(raw)])
        data = np.fromfile(raw, dtype=np.uint8)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    n = data.size // (W * H)
    return data[: n * W * H].reshape(n, H, W).astype(np.float32)


def _audio_rms(wav: Path, step_ms: int, count: int) -> np.ndarray:
    with wave.open(str(wav), "rb") as w:
        sr, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
        data = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    hop = max(1, int(sr * step_ms / 1000))
    out = np.full(count, np.nan, np.float32)
    for i in range(min(count, len(data) // hop)):
        seg = data[i * hop : (i + 1) * hop]
        out[i] = float(np.log(np.sqrt(np.mean(seg**2) + 1e-12)))
    return out


def _box_at(boxes: list[FaceBox], t_ms: int) -> FaceBox | None:
    b = min(boxes, key=lambda x: abs(x.t_ms - t_ms))
    return b if abs(b.t_ms - t_ms) <= BOX_TOLERANCE_MS else None


def _mouth_roi(box: FaceBox) -> tuple[int, int, int, int]:
    """Lower-face mouth window in pixel bounds (x0, y0, x1, y1)."""
    x0 = max(0, int((box.x - 0.28 * box.w) * W))
    x1 = min(W, int((box.x + 0.28 * box.w) * W) + 1)
    y0 = max(0, int((box.y + 0.10 * box.h) * H))
    y1 = min(H, int((box.y + 0.40 * box.h) * H) + 1)
    return x0, y0, x1, y1


def _motion(frames: np.ndarray, track: FaceTrack, step_ms: int) -> np.ndarray:
    boxes = sorted(track.boxes, key=lambda b: b.t_ms)
    out = np.full(max(0, len(frames) - 1), np.nan, np.float32)
    if not boxes:
        return out
    for i in range(out.size):
        b = _box_at(boxes, int(round(i * step_ms)))
        if b is None:
            continue
        x0, y0, x1, y1 = _mouth_roi(b)
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        out[i] = float(np.abs(frames[i + 1, y0:y1, x0:x1] - frames[i, y0:y1, x0:x1]).mean())
    return out


def _corr(m: np.ndarray, a: np.ndarray) -> float:
    ok = ~np.isnan(m) & ~np.isnan(a)
    if int(ok.sum()) < MIN_FRAMES:
        return 0.0
    x, y = m[ok].astype(np.float64), a[ok].astype(np.float64)
    x, y = x - x.mean(), y - y.mean()
    den = float(np.linalg.norm(x) * np.linalg.norm(y))
    if den <= 1e-9:
        return 0.0
    return float(np.clip(np.dot(x, y) / den, -1.0, 1.0))


def analyze(project: Project, asset: MediaAsset) -> dict:
    face_provider, tracks = project.load_faces(asset.asset_id)
    d = project.load_diarisation(asset.asset_id)
    report = {"asset_id": asset.asset_id, "provider": "none", "face_provider": face_provider, "note": "",
              "fps": FPS, "min_corr": MIN_CORR, "min_margin": MIN_MARGIN,
              "tracks": [], "turns": [], "speaker_tracks": {}, "assigned": 0, "ambiguous": 0}
    if face_provider != "yunet" or not tracks:
        report["note"] = "needs real face tracks (YuNet face model); the motion fallback cannot locate mouths"
        return report
    if d is None or not d.turns:
        report["note"] = "no diarised speaker turns"
        return report
    wav = project.resolve(asset.audio_path) if asset.audio_path else None
    if not wav or not wav.exists():
        report["note"] = "no extracted audio to correlate with mouth motion"
        return report
    frames = _frames(project, asset)
    if len(frames) < 2:
        report["note"] = "no decodable frames"
        return report
    step_ms = int(round(1000 / FPS))
    audio = _audio_rms(wav, step_ms, len(frames) - 1)
    motion = {t.track_id: _motion(frames, t, step_ms) for t in tracks}
    turns = []
    for turn in d.turns:
        idx = [i for i in range(len(frames) - 1) if turn.start_ms <= i * step_ms < turn.end_ms]
        scores = []
        for track in tracks:
            m = motion[track.track_id]
            sub = np.array([m[i] for i in idx], np.float32)
            a = audio[idx] if idx else np.zeros(0, np.float32)
            scores.append((_corr(sub, a), track.track_id))
        scores.sort(reverse=True)
        best, best_id = scores[0]
        margin = best - scores[1][0] if len(scores) > 1 else best
        chosen, ambiguous = None, False
        if best >= MIN_CORR and margin >= MIN_MARGIN:
            chosen = best_id
        elif best >= MIN_CORR:
            ambiguous = True
        turns.append({"speaker": turn.speaker, "start_ms": turn.start_ms, "end_ms": turn.end_ms,
                      "track_id": chosen, "correlation": round(best, 3), "margin": round(margin, 3),
                      "ambiguous": ambiguous})
    totals: dict[str, dict[str, int]] = {}
    for t in turns:
        if t["track_id"] is not None:
            bucket = totals.setdefault(t["speaker"], {})
            bucket[t["track_id"]] = bucket.get(t["track_id"], 0) + (t["end_ms"] - t["start_ms"])
    speaker_tracks: dict[str, str] = {}
    for speaker, by_track in totals.items():
        best_track, ms = max(by_track.items(), key=lambda kv: kv[1])
        total = sum(t["end_ms"] - t["start_ms"] for t in turns if t["speaker"] == speaker)
        if total > 0 and ms >= 0.5 * total:
            speaker_tracks[speaker] = best_track
    assigned = sum(1 for t in turns if t["track_id"] is not None)
    report.update({"provider": "mouth_motion", "tracks": [t.track_id for t in tracks], "turns": turns,
                   "speaker_tracks": speaker_tracks, "assigned": assigned,
                   "ambiguous": sum(1 for t in turns if t["ambiguous"])})
    if assigned < len(turns):
        report["note"] = f"{len(turns) - assigned} turn(s) had no clear mouth/audio match"
    return report

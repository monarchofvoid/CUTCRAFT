"""Stage 5 - subject/face tracks (Phase 2). YuNet face detection when a model is configured (CUTCRAFT_FACE_MODEL;
the OpenCV Zoo YuNet ONNX is Apache-2.0), otherwise a coarse motion-centroid fallback so framing still works
without downloading anything. Both write the same FaceTrack data, so the Framer never cares which one ran."""
from __future__ import annotations

import tempfile
from pathlib import Path

from ..core.schemas import FaceBox, FaceTrack, MediaAsset
from ..core.store import Project
from ..config import get_settings
from .ffmpeg import ffmpeg

MIN_HITS = 2
MAX_SAMPLES = 600


def _sample_frames(project: Project, asset: MediaAsset) -> tuple[list[Path], int, Path]:
    """Extract JPEGs at a bounded rate. Returns (frames, step_ms, temp_dir) - caller removes temp_dir."""
    fps = max(0.5, min(2.5, MAX_SAMPLES * 1000 / max(1, asset.duration_ms)))
    tmp = Path(tempfile.mkdtemp(prefix="cutcraft_faces_"))
    src = project.resolve(asset.proxy_path or asset.relative_path)
    ffmpeg(["-y", "-i", str(src), "-vf", f"fps={fps:.3f},scale=640:-2", "-q:v", "4", str(tmp / "f_%05d.jpg")])
    return sorted(tmp.glob("f_*.jpg")), max(1, round(1000 / fps)), tmp


def _match(tracks: list[dict], box: FaceBox, step_ms: int) -> None:
    best, best_d = None, 0.18
    for t in tracks:
        last = t["boxes"][-1]
        if box.t_ms - last.t_ms > 2 * step_ms:
            continue
        d = ((box.x - last.x) ** 2 + (box.y - last.y) ** 2) ** 0.5
        if d < best_d:
            best, best_d = t, d
    if best is None:
        tracks.append({"boxes": [box]})
    else:
        best["boxes"].append(box)


def _yunet_tracks(cv2, frames: list[Path], step_ms: int, asset_id: str) -> list[FaceTrack]:
    det = cv2.FaceDetectorYN_create(get_settings().face_model, "", (320, 320), 0.6, 0.3, 5000)
    grouped: list[dict] = []
    for i, f in enumerate(frames):
        img = cv2.imread(str(f))
        if img is None:
            continue
        h, w = img.shape[:2]
        det.setInputSize((w, h))
        _n, found = det.detect(img)
        for b in (found if found is not None else []):
            x, y, bw, bh = (float(v) for v in b[:4])
            cx_, cy_ = (x + bw / 2) / w, (y + bh / 2) / h
            _match(grouped, FaceBox(t_ms=i * step_ms, x=min(1.0, max(0.0, cx_)), y=min(1.0, max(0.0, cy_)),
                                    w=min(1.0, max(0.01, bw / w)), h=min(1.0, max(0.01, bh / h)), score=float(b[-1])), step_ms)
    tracks = [FaceTrack(track_id=f"face{n}", asset_id=asset_id, boxes=t["boxes"]) for n, t in enumerate(grouped) if len(t["boxes"]) >= MIN_HITS]
    return sorted(tracks, key=lambda t: -sum(b.w * b.h for b in t.boxes))[:3]


def _motion_tracks(cv2, frames: list[Path], step_ms: int, asset_id: str) -> list[FaceTrack]:
    """Coarse subject hint: centroid of moving pixels. No faces, no model - good enough to keep a subject roughly centred."""
    prev, boxes = None, []
    for i, f in enumerate(frames):
        img = cv2.imread(str(f), cv2.IMREAD_GRAYSCALE)
        if img is None:
            continue
        img = cv2.resize(img, (160, 90))
        if prev is not None:
            _n, mask = cv2.threshold(cv2.absdiff(img, prev), 12, 255, cv2.THRESH_BINARY)
            ys, xs = mask.nonzero()
            if len(xs) >= 40:
                boxes.append(FaceBox(t_ms=i * step_ms, x=float(xs.mean()) / 160, y=float(ys.mean()) / 90, w=0.30, h=0.40, score=0.3))
        prev = img
    return [FaceTrack(track_id="motion0", asset_id=asset_id, boxes=boxes)] if len(boxes) >= MIN_HITS else []


def detect_face_tracks(project: Project, asset: MediaAsset) -> tuple[str, list[FaceTrack]]:
    """Returns (provider, tracks). 'none' means no detector was available - callers must not pretend tracks exist."""
    try:
        import cv2  # type: ignore
    except Exception:
        return "none", []
    frames, step_ms, tmp = _sample_frames(project, asset)
    try:
        if get_settings().face_model and Path(get_settings().face_model).exists():
            return "yunet", _yunet_tracks(cv2, frames, step_ms, asset.asset_id)
        return "motion", _motion_tracks(cv2, frames, step_ms, asset.asset_id)
    except Exception:
        return "none", []
    finally:
        for f in frames:
            f.unlink(missing_ok=True)
        tmp.rmdir()

"""Stage 5 - subject/face tracks (Phase 2). YuNet face detection when a model is resolved (CUTCRAFT_FACE_MODEL path,
or "auto" which uses/fetches the pinned OpenCV Zoo YuNet ONNX, Apache-2.0), otherwise a coarse motion-centroid
fallback. Both write the same FaceTrack data, so the Framer never cares which one ran."""
from __future__ import annotations

import tempfile
from math import hypot
from pathlib import Path

from ..core.schemas import FaceBox, FaceTrack, MediaAsset
from ..core.store import Project
from .face_model import resolve_face_model
from .ffmpeg import ffmpeg

MIN_HITS = 2
MAX_SAMPLES = 600
TRACK_GATE = 0.18  # max distance (frame widths) from a track's predicted position to match a detection


def _sample_frames(project: Project, asset: MediaAsset) -> tuple[list[Path], int, Path]:
    """Extract JPEGs at a bounded rate. Returns (frames, step_ms, temp_dir) - caller removes temp_dir."""
    fps = max(0.5, min(2.5, MAX_SAMPLES * 1000 / max(1, asset.duration_ms)))
    tmp = Path(tempfile.mkdtemp(prefix="cutcraft_faces_"))
    src = project.resolve(asset.proxy_path or asset.relative_path)
    ffmpeg(["-y", "-i", str(src), "-vf", f"fps={fps:.3f},scale=640:-2", "-q:v", "4", str(tmp / "f_%05d.jpg")])
    return sorted(tmp.glob("f_*.jpg")), max(1, round(1000 / fps)), tmp


def _predicted(track: dict, t_ms: int, step_ms: int) -> tuple[float, float] | None:
    """Last position extrapolated by the track's recent velocity; None when the track has gone stale."""
    last = track["boxes"][-1]
    gap = t_ms - last.t_ms
    if gap < 0 or gap > 2 * step_ms:
        return None
    if len(track["boxes"]) >= 2 and gap > 0:
        prev = track["boxes"][-2]
        dt = last.t_ms - prev.t_ms
        if 0 < dt <= 2 * step_ms:
            pred_dt = min(gap, dt)
            return last.x + (last.x - prev.x) / dt * pred_dt, last.y + (last.y - prev.y) / dt * pred_dt
    return last.x, last.y


def _assign_frame(tracks: list[dict], boxes: list[FaceBox], step_ms: int) -> None:
    """Match all detections in one frame to tracks one-to-one by predicted distance, so identities never merge or swap."""
    pairs: list[tuple[float, int, int]] = []
    for j, t in enumerate(tracks):
        for i, b in enumerate(boxes):
            pred = _predicted(t, b.t_ms, step_ms)
            if pred is None:
                continue
            d = hypot(b.x - pred[0], b.y - pred[1])
            if d <= TRACK_GATE:
                pairs.append((d, j, i))
    pairs.sort()
    used_t, used_b = set(), set()
    matched: list[tuple[int, int]] = []
    for _d, j, i in pairs:
        if j not in used_t and i not in used_b:
            used_t.add(j)
            used_b.add(i)
            matched.append((j, i))
    for j, i in sorted(matched):
        tracks[j]["boxes"].append(boxes[i])
    for i, b in enumerate(boxes):
        if i not in used_b:
            tracks.append({"boxes": [b]})


def _yunet_tracks(cv2, frames: list[Path], step_ms: int, asset_id: str, model_path: str) -> list[FaceTrack]:
    det = cv2.FaceDetectorYN_create(model_path, "", (320, 320), 0.6, 0.3, 5000)
    grouped: list[dict] = []
    for i, f in enumerate(frames):
        img = cv2.imread(str(f))
        if img is None:
            continue
        h, w = img.shape[:2]
        det.setInputSize((w, h))
        _n, found = det.detect(img)
        frame_boxes = []
        for b in (found if found is not None else []):
            x, y, bw, bh = (float(v) for v in b[:4])
            cx_, cy_ = (x + bw / 2) / w, (y + bh / 2) / h
            frame_boxes.append(FaceBox(t_ms=i * step_ms, x=min(1.0, max(0.0, cx_)), y=min(1.0, max(0.0, cy_)),
                                       w=min(1.0, max(0.01, bw / w)), h=min(1.0, max(0.01, bh / h)), score=float(b[-1])))
        if frame_boxes:
            _assign_frame(grouped, frame_boxes, step_ms)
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


def detect_face_tracks(project: Project, asset: MediaAsset) -> tuple[str, list[FaceTrack], dict]:
    """Returns (provider, tracks, model_resolution). 'none' means no detector was available - callers must not
    pretend tracks exist; `model_resolution` records whether YuNet was used, cached, fetched or why it was not."""
    model = resolve_face_model()
    try:
        import cv2  # type: ignore
    except Exception as e:
        return "none", [], {**model, "error": f"opencv not installed: {type(e).__name__}"}
    frames, step_ms, tmp = _sample_frames(project, asset)
    try:
        if model.get("status") == "yunet" and model.get("path"):
            try:
                return "yunet", _yunet_tracks(cv2, frames, step_ms, asset.asset_id, model["path"]), model
            except Exception as e:  # noqa: BLE001 - an unreadable model degrades honestly, never guesses faces
                return "none", [], {**model, "error": f"YuNet failed: {type(e).__name__}: {str(e)[:120]}"}
        return "motion", _motion_tracks(cv2, frames, step_ms, asset.asset_id), model
    finally:
        for f in frames:
            f.unlink(missing_ok=True)
        tmp.rmdir()

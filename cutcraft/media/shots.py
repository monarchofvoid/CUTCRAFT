"""Per-shot labels and quality scores (Phase 2). numpy only: FFmpeg decodes small grey frames, numpy measures.

Sharpness is the variance of the Laplacian, exposure the mean luma, motion the frame-to-frame change and noise the
high-frequency residual. Shot type comes from the largest face box inside the shot (close_up / medium / wide), or
b_roll when a real face detector saw no face; with the motion fallback the type is 'unknown' because it cannot be told.
"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import numpy as np

from ..core.schemas import MediaAsset, Scene, ShotInfo
from ..core.store import Project
from .ffmpeg import ffmpeg
from .saliency import shot_saliency

FPS = 2.0
W, H = 160, 90
CLOSE_UP_FACE_H = 0.45  # face box height share
MEDIUM_FACE_H = 0.18


def _frames(project: Project, asset: MediaAsset) -> tuple[np.ndarray, int]:
    """Grey frames at 2 fps, 160x90. Returns (frames x H x W float, step_ms)."""
    step = round(1000 / FPS)
    tmp = Path(tempfile.mkdtemp(prefix="cutcraft_shots_"))
    raw = tmp / "frames.raw"
    src = project.resolve(asset.proxy_path or asset.relative_path)
    try:
        ffmpeg(["-y", "-i", str(src), "-vf", f"fps={FPS:g},scale={W}:{H},format=gray", "-f", "rawvideo", str(raw)])
        data = np.fromfile(raw, dtype=np.uint8)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    n = data.size // (W * H)
    return data[: n * W * H].reshape(n, H, W).astype(np.float32), step


def _lap(f: np.ndarray) -> np.ndarray:
    p = np.pad(f, 1, mode="edge")
    return p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] - 4 * f


def _box(f: np.ndarray) -> np.ndarray:
    p = np.pad(f, 1, mode="edge")
    return sum(p[dy:dy + H, dx:dx + W] for dy in range(3) for dx in range(3)) / 9


def _shot_type(provider: str, tracks: list, scene: Scene) -> str:
    if provider != "yunet":
        return "unknown"  # the motion fallback invents its own box size: no honest label
    biggest = max((b.h for t in tracks for b in t.boxes if scene.start_ms <= b.t_ms < scene.end_ms), default=0.0)
    if biggest <= 0.0:
        return "b_roll"
    return "close_up" if biggest >= CLOSE_UP_FACE_H else "medium" if biggest >= MEDIUM_FACE_H else "wide"


def measure_shots(project: Project, asset: MediaAsset) -> tuple[str, list[ShotInfo]]:
    """Returns (provider, shots); 'none' means no scenes or no decodable frames - callers must not pretend."""
    scenes = sorted((s for s in project.load_scenes() if s.asset_id == asset.asset_id), key=lambda s: s.start_ms)
    frames, step = _frames(project, asset)
    if not scenes or len(frames) == 0:
        return "none", []
    provider, tracks = project.load_faces(asset.asset_id)
    shots = []
    for sc in scenes:
        idx = [i for i in range(len(frames)) if sc.start_ms <= i * step < sc.end_ms] or [min(len(frames) - 1, sc.start_ms // step)]
        fs = frames[idx]
        diffs = [float(np.abs(b - a).mean()) / 255 for a, b in zip(fs, fs[1:])]
        shots.append(ShotInfo(
            shot_id=sc.scene_id, asset_id=asset.asset_id, start_ms=sc.start_ms, end_ms=sc.end_ms,
            shot_type=_shot_type(provider, tracks, sc),
            sharpness=round(float(np.mean([np.var(_lap(f)) for f in fs])), 2),
            exposure=round(float(fs.mean()) / 255, 3),
            motion=round(float(np.mean(diffs)) if diffs else 0.0, 4),
            noise=round(float(np.mean([np.abs(f - _box(f)).mean() for f in fs])) / 255, 4),
            **shot_saliency(fs),
        ))
    return "luma_laplacian", shots

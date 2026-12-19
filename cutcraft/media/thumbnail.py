"""Cover/thumbnail frame picker (v0.5 plan cross-cutting `thumbnail_pick`).

Samples the rendered video at a bounded rate (160x90 RGB frames), scores each candidate from measured sharpness
(Laplacian variance), exposure, contrast, colour and spectral-residual saliency, then extracts the winning frame at
the render's full resolution as a JPEG. Nothing is picked when the file cannot be decoded: provider `none`.
"""
from __future__ import annotations

import math
import shutil
import tempfile
from pathlib import Path

import numpy as np

from ..core.store import Project, atomic_write_json, sha256_file
from .ffmpeg import ffmpeg, ffprobe_json
from .saliency import shot_saliency

W, H = 160, 90
TARGET_SAMPLES = 24
MAX_FPS = 2.0
MIN_FPS = 0.01
SHARP_SCALE = 80.0    # Laplacian variance that reads as clearly crisp on a 160x90 grey frame
CONTRAST_SCALE = 0.18  # luma std (0..1) that reads as full contrast
COLOUR_SCALE = 0.35    # mean HSV saturation that reads as fully colourful
WEIGHTS = {"sharpness": 0.30, "exposure": 0.25, "contrast": 0.15, "colour": 0.15, "subject": 0.15}


def _lap(f: np.ndarray) -> np.ndarray:
    p = np.pad(f, 1, mode="edge")
    return p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] - 4 * f


def score_frame(rgb: np.ndarray) -> dict:
    """One 160x90 RGB frame (0..1 float) -> bounded quality components and weighted score 0..1."""
    f = rgb.astype(np.float32)
    grey = (0.2126 * f[..., 0] + 0.7152 * f[..., 1] + 0.0722 * f[..., 2]) * 255.0
    luma = float(grey.mean()) / 255.0
    contrast_raw = float(grey.std()) / 255.0
    sharp_raw = float(np.var(_lap(grey)))
    mx, mn = f.max(axis=2), f.min(axis=2)
    sat = float(np.mean((mx - mn) / np.maximum(mx, 1e-6)))
    sal = shot_saliency(grey[None, :, :])
    comps = {
        "sharpness": float(np.clip(1.0 - math.exp(-sharp_raw / SHARP_SCALE), 0.0, 1.0)),
        "exposure": float(np.clip(1.0 - abs(luma - 0.5) / 0.35, 0.0, 1.0)),
        "contrast": float(np.clip(1.0 - math.exp(-contrast_raw / CONTRAST_SCALE), 0.0, 1.0)),
        "colour": float(np.clip(sat / COLOUR_SCALE, 0.0, 1.0)),
        "subject": float(np.clip(sal["saliency_strength"], 0.0, 1.0)),
    }
    comps = {k: round(v, 4) for k, v in comps.items()}
    comps["score"] = round(sum(WEIGHTS[k] * comps[k] for k in WEIGHTS), 4)
    return comps


def _sample_rgb(video: Path, duration_ms: int) -> tuple[np.ndarray, float]:
    fps = max(MIN_FPS, min(MAX_FPS, TARGET_SAMPLES * 1000.0 / max(1, duration_ms)))
    tmp = Path(tempfile.mkdtemp(prefix="cutcraft_thumb_"))
    raw = tmp / "frames.raw"
    try:
        ffmpeg(["-y", "-an", "-i", str(video), "-vf", f"fps={fps:.6f},scale={W}:{H},format=rgb24", "-f", "rawvideo", str(raw)])
        data = np.fromfile(raw, dtype=np.uint8)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    n = data.size // (W * H * 3)
    return data[: n * W * H * 3].reshape(n, H, W, 3).astype(np.float32) / 255.0, fps


def pick_thumbnail(project: Project, manifest: dict) -> dict:
    """Pick the cover frame of a rendered video and write `<render>_cover.jpg` + `reports/cover_<id>.json`."""
    rid = manifest["render_id"]
    video_rel = manifest["path"]
    video = project.resolve(video_rel)
    cover_rel = (Path(video_rel).parent / f"{rid}_cover.jpg").as_posix()
    report_rel = f"reports/cover_{rid}.json"
    base = {"render_id": rid, "provider": "none", "width": 0, "height": 0, "samples": [], "chosen_t_ms": None,
            "chosen_index": None, "score": 0.0, "cover_path": None, "cover_sha256": "", "report_path": report_rel,
            "error": ""}
    tmp_cover = project.resolve(cover_rel).with_suffix(".part.jpg")
    try:
        info = ffprobe_json(video)
        v = next(s for s in info["streams"] if s.get("codec_type") == "video")
        width, height = int(v["width"]), int(v["height"])
        duration_ms = int(round(float(info["format"]["duration"]) * 1000))
        frames, fps = _sample_rgb(video, duration_ms)
        if len(frames) == 0:
            raise ValueError("no frames could be sampled")
        samples = []
        for i, frame in enumerate(frames):
            t_ms = int(round(i * 1000.0 / fps))
            if t_ms > max(0, duration_ms - 1):
                continue
            samples.append({"t_ms": t_ms, **score_frame(frame)})
        if not samples:
            raise ValueError("no candidate frame inside the video duration")
        best = max(range(len(samples)), key=lambda i: (samples[i]["score"], -i))
        chosen = samples[best]
        cover = project.resolve(cover_rel)
        cover.parent.mkdir(parents=True, exist_ok=True)
        ffmpeg(["-y", "-an", "-ss", f"{chosen['t_ms'] / 1000:.3f}", "-i", str(video), "-frames:v", "1", "-q:v", "2", str(tmp_cover)])
        tmp_cover.replace(cover)
        ci = ffprobe_json(cover)
        cv = next(s for s in ci["streams"] if s.get("codec_type") == "video")
        if (int(cv["width"]), int(cv["height"])) != (width, height):
            raise ValueError(f"cover is {cv['width']}x{cv['height']}, expected {width}x{height}")
        base.update(provider="rgb_frames", width=width, height=height, samples=samples, chosen_t_ms=chosen["t_ms"],
                    chosen_index=best, score=chosen["score"], cover_path=cover_rel, cover_sha256=sha256_file(cover))
    except Exception as e:  # noqa: BLE001 - a cover failure degrades honestly and never breaks the render
        tmp_cover.unlink(missing_ok=True)
        base["error"] = f"{type(e).__name__}: {str(e)[:180]}"
    atomic_write_json(project.resolve(report_rel), base)
    return base

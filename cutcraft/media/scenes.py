"""Stage 3 - shot boundaries. PySceneDetect if installed (BSD-3), otherwise FFmpeg's scene score. Same output either way."""
from __future__ import annotations

import re
from pathlib import Path

from ..core.schemas import MediaAsset, Scene
from ..core.store import Project
from .ffmpeg import ffmpeg


def detect_scenes(project: Project, asset: MediaAsset, threshold: float = 0.32) -> list[Scene]:
    src = project.resolve(asset.proxy_path or asset.relative_path)
    cuts: list[tuple[int, float]] = []
    try:
        from scenedetect import ContentDetector, detect  # type: ignore

        for start, _end in detect(str(src), ContentDetector(threshold=threshold * 100))[1:]:
            cuts.append((int(start.get_seconds() * 1000), 1.0))
    except Exception:
        r = ffmpeg(["-i", str(src), "-an", "-vf", f"select='gt(scene,{threshold})',showinfo", "-f", "null", "-"])
        for m in re.finditer(r"pts_time:([0-9.]+)", r.stderr):
            cuts.append((int(float(m.group(1)) * 1000), 1.0))
    bounds = [0] + [c for c, _ in cuts if 300 < c < asset.duration_ms - 300] + [asset.duration_ms]
    bounds = sorted(set(bounds))
    scenes: list[Scene] = []
    for i, (a, b) in enumerate(zip(bounds[:-1], bounds[1:])):
        if b - a < 400 and scenes:  # merge flicker
            scenes[-1] = scenes[-1].model_copy(update={"end_ms": b})
            continue
        kf = project.resolve(f"assets/keyframes/{asset.asset_id}_{i:03d}.jpg")
        if not kf.exists():
            try:
                ffmpeg(["-y", "-ss", f"{(a + b) / 2000:.3f}", "-i", str(src), "-frames:v", "1", "-vf", "scale=320:-2", str(kf)])
            except Exception:
                kf = None  # type: ignore[assignment]
        scenes.append(Scene(scene_id=f"{asset.asset_id}_s{i:03d}", asset_id=asset.asset_id, start_ms=a, end_ms=b, keyframe=project.rel(kf) if kf else None, cut_score=1.0 if i else 0.0))
    return scenes

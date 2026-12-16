"""Stage 1 - ingest & validate: probe, hash, proxy, thumbnail, ASR audio, waveform."""
from __future__ import annotations

import math
import shutil
from pathlib import Path

from ..core.schemas import MediaAsset
from ..core.store import Project, new_id, safe_filename, sha256_file
from .ffmpeg import FFmpegError, ffmpeg, ffprobe_json

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".mts", ".ts"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus"}


def probe_asset(path: Path, *, role: str, rel: str, original_name: str, sha: str, asset_id: str | None = None) -> MediaAsset:
    info = ffprobe_json(path)
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic", 0) == 0), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if role == "footage" and v is None:
        raise FFmpegError("no video stream found - footage needs a video track")
    if role in ("music", "sfx") and a is None:
        raise FFmpegError("no audio stream found in the music file")
    dur = float(info.get("format", {}).get("duration") or (v or a or {}).get("duration") or 0)
    if dur <= 0:
        raise FFmpegError("could not determine duration (file may be corrupted)")
    w = h = rot = 0
    fn, fd = 0, 1
    if v:
        w, h = int(v.get("width", 0)), int(v.get("height", 0))
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = int(round(float(sd["rotation"]))) % 360
        rot = int(v.get("tags", {}).get("rotate", rot) or rot) % 360
        if rot in (90, 270):
            w, h = h, w
        rate = v.get("avg_frame_rate") or v.get("r_frame_rate") or "0/1"
        n, _, d = rate.partition("/")
        fn, fd = int(n or 0), int(d or 1) or 1
    return MediaAsset(
        asset_id=asset_id or new_id("asset"), original_filename=original_name, relative_path=rel, sha256=sha, role=role,  # type: ignore[arg-type]
        duration_ms=int(round(dur * 1000)), width=w, height=h, fps_num=fn, fps_den=fd,
        video_codec=v.get("codec_name") if v else None, audio_codec=a.get("codec_name") if a else None,
        sample_rate=int(a["sample_rate"]) if a and a.get("sample_rate") else None, channels=int(a["channels"]) if a and a.get("channels") else None,
        rotation=rot, pixel_format=v.get("pix_fmt") if v else None, has_audio=a is not None, has_video=v is not None,
    )


def ingest_file(project: Project, src: Path, original_name: str, role: str = "footage", move: bool = True) -> MediaAsset:
    """Store the original unchanged (immutable) under its content hash prefix, then probe it."""
    ext = Path(original_name).suffix.lower()
    if role == "footage" and ext not in VIDEO_EXT:
        raise ValueError(f"unsupported video type '{ext}'. Supported: {', '.join(sorted(VIDEO_EXT))}")
    if role in ("music", "sfx") and ext not in AUDIO_EXT:
        raise ValueError(f"unsupported audio type '{ext}'. Supported: {', '.join(sorted(AUDIO_EXT))}")
    sha = sha256_file(src)
    for existing in project.assets():
        if existing.sha256 == sha and existing.role == role:
            if move and src.exists() and src.parent == project.resolve("assets/originals"):
                src.unlink()
            return existing  # idempotent: re-uploading the same file changes nothing
    sub = "originals" if role == "footage" else "music"
    dest = project.resolve(f"assets/{sub}/{sha[:10]}_{safe_filename(original_name)}")
    if src.resolve() != dest:
        (shutil.move if move else shutil.copy2)(str(src), str(dest))
    asset = probe_asset(dest, role=role, rel=project.rel(dest), original_name=original_name, sha=sha)
    project.put_asset(asset)
    return asset


def build_derivatives(project: Project, asset: MediaAsset, *, force: bool = False) -> MediaAsset:
    """720p editing proxy, poster thumbnail, 16 kHz mono ASR audio. Each is skipped if already present (resumable)."""
    src = project.resolve(asset.relative_path)
    upd: dict = {}
    if asset.role == "footage" and asset.has_video:
        proxy = project.resolve(f"assets/proxies/{asset.asset_id}.mp4")
        if force or not proxy.exists():
            tmp = proxy.with_suffix(".part.mp4")
            ffmpeg(["-y", "-i", str(src), "-vf", "scale=-2:'min(720,ih)',fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
                    "-g", "30", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(tmp)])
            tmp.replace(proxy)
        pi = ffprobe_json(proxy)
        pv = next(s for s in pi["streams"] if s["codec_type"] == "video")
        upd.update(proxy_path=project.rel(proxy), proxy_width=int(pv["width"]), proxy_height=int(pv["height"]))
        thumb = project.resolve(f"assets/thumbnails/{asset.asset_id}.jpg")
        if force or not thumb.exists():
            ffmpeg(["-y", "-ss", f"{min(1.0, asset.duration_ms / 2000):.2f}", "-i", str(src), "-frames:v", "1", "-vf", "scale=480:-2", str(thumb)])
        upd["thumb_path"] = project.rel(thumb)
    if asset.has_audio:
        wav = project.resolve(f"assets/audio/{asset.asset_id}.wav")
        if force or not wav.exists():
            ffmpeg(["-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)])
        upd["audio_path"] = project.rel(wav)
    new = asset.model_copy(update=upd)
    project.put_asset(new)
    return new


def waveform_peaks(wav: Path, buckets: int = 400) -> list[float]:
    """Min/max-free simple peak envelope (0..1) for the timeline."""
    import wave

    import numpy as np

    with wave.open(str(wav), "rb") as w:
        n = w.getnframes()
        data = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    if data.size == 0:
        return [0.0] * buckets
    edges = np.linspace(0, data.size, buckets + 1, dtype=int)
    peaks = [float(np.max(np.abs(data[a:b]))) if b > a else 0.0 for a, b in zip(edges[:-1], edges[1:])]
    m = max(peaks) or 1.0
    return [round(p / m, 3) for p in peaks]

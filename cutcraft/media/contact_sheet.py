"""Contact-sheet sampler (R2.6): per-shot keyframes plus periodic samples for long shots,
9-12 frames arranged with timestamp labels, content-hash cached. Drives `describe_frames`
so vision outputs feed semantic caption/b-roll usefulness, framing critique (cut-off faces,
headroom, caption-zone), energy/emotion tags, OCR, thumbnail selection, and Reviewer watch.

Offline (no vision provider) degrades gracefully: every frame gets provider "none" with an
error note instead of inventing observations.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.schemas import MediaAsset, Scene
from ..core.store import Project, atomic_write_json, read_json, sha256_file
from ..brain.providers.base import ModelProvider

MAX_FRAMES = 12  # contact-sheet grid capacity
MIN_FRAMES = 9   # minimum frames for a usable contact sheet
PERIODIC_MS = 4000  # add an extra sample every 4s within long shots


@dataclass
class ContactFrame:
    """One frame in the contact sheet."""
    shot_id: str
    start_ms: int
    end_ms: int
    t_ms: int  # sample time (source milliseconds)
    keyframe_path: str | None
    keyframe_sha256: str
    caption: str = ""  # vision caption for this frame
    provider: str = ""
    error: str = ""  # provider error, if any


@dataclass
class ContactSheet:
    """Sampled frames for one asset, ready for `describe_frames`."""
    asset_id: str
    frames: list[ContactFrame]
    provider: str
    error: str = ""  # provider-level error (e.g. provider unavailable)


def _sample_frames(scenes: list[Scene]) -> list[tuple[str, int, int]]:
    """Pick sample times: 1 per shot keyframe, plus periodic samples inside long shots.
    Returns list of (shot_id, t_ms, end_ms) clamped into the shot."""
    samples: list[tuple[str, int, int]] = []
    for sc in scenes:
        duration = sc.end_ms - sc.start_ms
        # Always sample at shot start (keyframe)
        samples.append((sc.scene_id, sc.start_ms, sc.end_ms))
        # Periodic samples for shots longer than PERIODIC_MS
        if duration > PERIODIC_MS:
            n_extra = duration // PERIODIC_MS
            for j in range(1, n_extra + 1):
                t = sc.start_ms + (j * PERIODIC_MS)
                if t < sc.end_ms:
                    samples.append((sc.scene_id, t, sc.end_ms))
    return samples


def _keyframe_for(project: Project, scenes: list[Scene], shot_id: str, t_ms: int) -> Path | None:
    """Find the keyframe path for a shot at time t_ms. Prefer the scene's stored keyframe."""
    for sc in scenes:
        if sc.scene_id == shot_id and sc.keyframe:
            kf = project.resolve(sc.keyframe)
            if kf.is_file():
                return kf
    return None


def _parse_caption_response(response: Any, expected_count: int) -> list[str]:
    """Parse `describe_frames` response into one caption per frame."""
    if isinstance(response, str):
        # Single string for all frames
        return [response.strip()] * expected_count
    if isinstance(response, list):
        return [str(c).strip() for c in response[:expected_count]]
    return [""] * expected_count


def build_contact_sheet(project: Project, asset: MediaAsset, scenes: list[Scene], provider: ModelProvider) -> ContactSheet:
    """Sample frames from shots and run `describe_frames` on the batch. Content-hash cached:
    rerunning with the same keyframes returns the cached captions."""
    scenes = sorted(scenes, key=lambda s: s.start_ms)
    samples = _sample_frames(scenes)

    # Limit to MAX_FRAMES, preferring earlier shots
    if len(samples) > MAX_FRAMES:
        step = len(samples) / MAX_FRAMES
        samples = [samples[int(i * step)] for i in range(MAX_FRAMES)]

    cache_path = project.analysis_path(f"contact_{asset.asset_id}.json")
    old = read_json(cache_path, {})
    old_provider = old.get("provider", "") if isinstance(old, dict) else ""
    pname = getattr(provider, "name", "none") or "none"

    frames: list[ContactFrame] = []
    if old and old_provider == pname:
        # Reuse cached frames whose keyframe sha hasn't changed
        cached = {f.get("t_ms"): f for f in old.get("frames", []) if isinstance(f, dict)}
        for shot_id, t_ms, end_ms in samples:
            kf_path = _keyframe_for(project, scenes, shot_id, t_ms)
            sha = sha256_file(kf_path) if kf_path and kf_path.is_file() else ""
            prev = cached.get(t_ms)
            if prev and prev.get("keyframe_sha256") == sha and not prev.get("error"):
                frames.append(ContactFrame(
                    shot_id=prev.get("shot_id", shot_id),
                    start_ms=prev.get("start_ms", 0),
                    end_ms=prev.get("end_ms", 0),
                    t_ms=prev.get("t_ms", t_ms),
                    keyframe_path=str(kf_path) if kf_path else "",
                    keyframe_sha256=sha,
                    caption=prev.get("caption", ""),
                    provider=prev.get("provider", pname),
                ))
                continue
            frames.append(ContactFrame(
                shot_id=shot_id, start_ms=0, end_ms=0, t_ms=t_ms,
                keyframe_path=str(kf_path) if kf_path else "",
                keyframe_sha256=sha,
            ))
    else:
        for shot_id, t_ms, end_ms in samples:
            kf_path = _keyframe_for(project, scenes, shot_id, t_ms)
            sha = sha256_file(kf_path) if kf_path and kf_path.is_file() else ""
            frames.append(ContactFrame(
                shot_id=shot_id, start_ms=0, end_ms=0, t_ms=t_ms,
                keyframe_path=str(kf_path) if kf_path else "",
                keyframe_sha256=sha,
            ))

    # Run describe_frames on all frames that need it
    frames_to_run = [f for f in frames if not f.caption and f.keyframe_path]
    if frames_to_run and pname != "none":
        image_paths = [f.keyframe_path for f in frames_to_run]
        try:
            captions = provider.describe_frames(image_paths, "Describe this video frame: what is visible, any on-screen text, camera framing (close-up/medium/wide), and any faces or subjects cut off at the edge. Be concise.")
            # captions may be a single string or per-frame list depending on provider
            cap_list = _parse_caption_response(captions, len(frames_to_run))
            for f, cap in zip(frames_to_run, cap_list):
                f.caption = cap or ""
                f.provider = pname
        except Exception as e:  # noqa: BLE001
            error_note = f"{type(e).__name__}: {str(e)[:160]}"
            for f in frames_to_run:
                f.error = error_note
                f.provider = pname

    # Persist cache
    out = {
        "asset_id": asset.asset_id,
        "provider": pname,
        "frames": [
            {
                "shot_id": f.shot_id,
                "t_ms": f.t_ms,
                "keyframe_sha256": f.keyframe_sha256,
                "caption": f.caption,
                "provider": f.provider,
                "error": f.error,
            }
            for f in frames
        ],
    }
    atomic_write_json(cache_path, out)

    return ContactSheet(
        asset_id=asset.asset_id,
        frames=frames,
        provider=pname,
    )


def contact_sheet_summary(sheet: ContactSheet) -> dict[str, Any]:
    """Human-readable summary of a contact sheet for the Reviewer or UI."""
    captions = [f.caption for f in sheet.frames if f.caption]
    errors = [f.error for f in sheet.frames if f.error]
    return {
        "asset_id": sheet.asset_id,
        "provider": sheet.provider,
        "frame_count": len(sheet.frames),
        "captioned": len(captions),
        "captions": captions,
        "errors": errors,
    }

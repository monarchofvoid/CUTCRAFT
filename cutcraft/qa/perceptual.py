"""Perceptual review (plan 10.2): the picture checks code can actually make, plus honest 'unverified' for taste.

A vision-language model is not configured, so 'is the hook visually engaging' or 'does the look feel consistent' cannot be
judged here: they come back `unverified` with the reason instead of a fake score. The measurable checks use the plan's
crop and the face tracks (the same geometry the gates use), so they are reproducible and advisory only.
"""
from __future__ import annotations

from typing import Literal

from ..core.schemas import Strict
from ..core.timebase import crop_window, focus_at, layout, timeline_words


class PerceptualCheck(Strict):
    name: str
    status: Literal["passed", "warning", "unverified"]
    measured: str = ""
    detail: str = ""


CAPTION_BAND = {"bottom": (0.68, 0.95), "center": (0.38, 0.62), "top": (0.05, 0.30)}


def _crop(project, plan, clip):
    a = project.asset(clip.asset_id)
    aspect = plan.profile.width / plan.profile.height
    cw, ch = crop_window(a.width, a.height, aspect, clip.crop.zoom)
    return a, cw, ch


def _out_xy(project, plan, clip, t_ms: int, x: float, y: float) -> tuple[float, float] | None:
    """Normalised position of a source point on the output canvas after the crop."""
    a, cw, ch = _crop(project, plan, clip)
    fx, fy = focus_at(clip.crop, t_ms)
    cx = max(0, min(a.width - cw, fx * a.width - cw / 2))
    cy = max(0, min(a.height - ch, fy * a.height - ch / 2))
    return (x * a.width - cx) / cw, (y * a.height - cy) / ch


def run_perceptual(project, plan) -> list[PerceptualCheck]:
    checks: list[PerceptualCheck] = []
    seen = inside = 0
    for clip in plan.clips:
        _p, tracks = project.load_faces(clip.asset_id)
        for t in tracks:
            for b in t.boxes:
                if not (clip.src_in_ms <= b.t_ms <= clip.src_out_ms):
                    continue
                seen += 1
                pos = _out_xy(project, plan, clip, b.t_ms, b.x, b.y)
                inside += bool(pos and -0.5 <= pos[0] <= 1.5 and -0.5 <= pos[1] <= 1.5)
    if not seen:
        checks.append(PerceptualCheck(name="subject_in_picture", status="unverified", detail="no face tracks in the plan's clips"))
    else:
        share = inside / seen
        checks.append(PerceptualCheck(name="subject_in_picture", status="passed" if share >= 0.98 else "warning",
                                      measured=f"{share:.1%} of {seen} face sample(s)", detail="" if share >= 0.98 else "a face sample sits outside the crop"))

    if not plan.captions.enabled:
        checks.append(PerceptualCheck(name="captions_clear_of_subject", status="unverified", detail="captions are off"))
    else:
        placed = layout(plan)
        band = CAPTION_BAND[plan.captions.position]
        words = hits = 0
        for (w, start, _e, i) in timeline_words(plan, project.transcripts()):
            clip = plan.clips[i]
            src_t = clip.src_in_ms + round((start - placed[i].tl_start_ms) * clip.speed)
            _p, tracks = project.load_faces(clip.asset_id)
            box = min((b for t in tracks for b in t.boxes if clip.src_in_ms <= b.t_ms <= clip.src_out_ms),
                      key=lambda b: abs(b.t_ms - src_t), default=None)
            if box is None:
                continue
            words += 1
            pos = _out_xy(project, plan, clip, box.t_ms, box.x, box.y)
            hits += bool(pos and band[0] <= pos[1] <= band[1])
        if not words:
            checks.append(PerceptualCheck(name="captions_clear_of_subject", status="unverified", detail="no face-and-word overlap to measure"))
        else:
            share = hits / words
            checks.append(PerceptualCheck(name="captions_clear_of_subject", status="passed" if share <= 0.05 else "warning",
                                          measured=f"{hits} of {words} word time(s) with a face in the {plan.captions.position} caption band",
                                          detail="" if share <= 0.05 else "captions may sit over the subject's face"))

    checks.append(PerceptualCheck(name="hook_visually_engaging", status="unverified", detail="needs a vision-language model; none is configured"))
    checks.append(PerceptualCheck(name="look_consistent", status="unverified", detail="needs a vision-language model; none is configured"))
    return checks

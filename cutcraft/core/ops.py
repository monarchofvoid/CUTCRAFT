"""Editing Tool Registry - ONE operation vocabulary shared by the AI and the human editor.

Pattern from MakeMyClip / WeftCut / Kinewright: every change is a typed, bounded operation with a stable name.
The LLM can only *request* these; it never touches FFmpeg, the shell, or arbitrary paths.
Undo is snapshot based (see Project.commit_plan) so every op is reversible without per-op inverse code.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Callable, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from .schemas import (AUDIO_STEPS, AudioStep, WordFix, AudioMix, Brief, CaptionItem, CaptionStyle, Clip, ColorSpec, CropKey, CropSpec, EditPlan, Keyframe, Lock, MediaAsset, OutputProfile, Overlay,
                      Prop, ScopeRef, SoundItem, Transform, Transcript, Transition)
from .store import new_id
from .timebase import clip_length_ms, plan_duration_ms, words_for_clip


class OpError(ValueError):
    """An operation was rejected. The message is shown to the user and fed back to the LLM for repair."""


class ToolBeltViolation(OpError):
    """An agent tried to use an op or tool that is not in its manifest."""


@dataclass
class OpContext:
    assets: dict[str, MediaAsset]
    transcripts: dict[str, Transcript] = field(default_factory=dict)
    actor: Literal["user", "ai"] = "user"
    agent_id: Optional[str] = None  # provenance for agent-made edits
    task_id: Optional[str] = None
    run_id: Optional[str] = None


class P(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ----------------------------------------------------------------------------- params
class TrimClip(P):
    clip_id: str
    src_in_ms: Optional[int] = Field(default=None, ge=0)
    src_out_ms: Optional[int] = Field(default=None, gt=0)
    snap_to_words: bool = True


class MoveClip(P):
    clip_id: str
    to_index: int = Field(ge=0)


class SplitClip(P):
    clip_id: str
    at_src_ms: int = Field(ge=0)


class DeleteClip(P):
    clip_id: str


class AddClip(P):
    asset_id: str
    src_in_ms: int = Field(ge=0)
    src_out_ms: int = Field(gt=0)
    index: Optional[int] = Field(default=None, ge=0)
    role: Literal["hook", "setup", "body", "payoff", "close"] = "body"
    candidate_id: Optional[str] = None
    reason: str = Field(default="", max_length=200)
    transition_kind: Optional[Literal["cut", "fade", "dissolve", "wipeleft", "slideup"]] = None
    transition_ms: int = Field(default=0, ge=0, le=1500)
    snap_to_words: bool = True  # candidates are already cut in silence, so planners pass False


class InitPlan(P):
    """Start a fresh draft: sets the brief + output profile + title and empties the timeline. Only the story editor may do this."""
    brief: dict
    title: str = Field(default="", max_length=120)
    story: list[str] = Field(default_factory=list)
    provenance: dict[str, str] = Field(default_factory=dict)
    keep_presentation: bool = False  # a RE-plan keeps what the user already settled: caption style, audio mix, caption fixes, locks, titles, sounds


class AddLock(P):
    scope: dict
    reason: str = Field(default="", max_length=120)


class RemoveLock(P):
    lock_id: str


class SetCrop(P):
    clip_id: str
    mode: Optional[Literal["fill", "blur_fit"]] = None
    focus_x: Optional[float] = Field(default=None, ge=0, le=1)
    focus_y: Optional[float] = Field(default=None, ge=0, le=1)
    zoom: Optional[float] = Field(default=None, ge=1, le=3)


class SetCropPath(P):
    """Follow a subject across a clip. Keys are SOURCE milliseconds inside the clip, in increasing time order."""

    clip_id: str
    path: list[CropKey] = Field(min_length=1, max_length=200)


class SetClipSource(P):
    """Point a clip at another camera angle of the same moment. Times are SOURCE milliseconds of the NEW asset."""

    clip_id: str
    asset_id: str
    src_in_ms: int = Field(ge=0)
    src_out_ms: int = Field(gt=0)


class SetSpeed(P):
    clip_id: str
    speed: float = Field(ge=0.5, le=2.0)


class SetSpeedRamp(P):
    """Split one clip at a source time and play the halves at different speeds (a stepped ramp)."""

    clip_id: str
    at_src_ms: int = Field(ge=0)
    speed_a: float = Field(default=1.0, ge=0.5, le=2.0)
    speed_b: float = Field(default=0.5, ge=0.5, le=2.0)


class SetKeyframe(P):
    """Set one keyframe on a clip's animatable property (speed or a transform channel).

    The keyframe is item-local time (0 = clip start). Values are clamped to safe ranges;
    speed values must be within 0..4 (0 = freeze frame).
    """

    clip_id: str
    property: Literal["speed", "x", "y", "scale", "rotation", "opacity"]
    t_ms: int = Field(ge=0)
    value: float
    ease: Literal["linear", "ease_in", "ease_out", "ease_in_out", "hold"] = "linear"


class SetTransform(P):
    """Set constant transform values on a clip (x, y, scale, rotation, opacity)."""

    clip_id: str
    x: Optional[float] = Field(default=None, ge=0, le=1)
    y: Optional[float] = Field(default=None, ge=0, le=1)
    scale: Optional[float] = Field(default=None, ge=0.01, le=10)
    rotation: Optional[float] = Field(default=None, ge=-360, le=360)
    opacity: Optional[float] = Field(default=None, ge=0, le=1)


class SetColor(P):
    """Per-shot colour correction and look. Omitted fields are left as they are."""

    clip_id: str
    exposure: Optional[float] = Field(default=None, ge=-0.5, le=0.5)
    contrast: Optional[float] = Field(default=None, ge=0.5, le=1.8)
    saturation: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    temperature: Optional[float] = Field(default=None, ge=-1.0, le=1.0)
    look: Optional[Literal["none", "natural", "warm", "clean", "cinematic", "luxury", "moody", "pastel"]] = None
    intensity: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    lut: Optional[str] = Field(default=None, max_length=500)
    lut_intensity: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class SetTransition(P):
    clip_id: str  # the transition INTO this clip
    kind: Literal["cut", "fade", "dissolve", "wipeleft", "slideup"]
    duration_ms: int = Field(default=400, ge=0, le=1500)


class SetClipGain(P):
    clip_id: str
    gain_db: float = Field(ge=-30, le=12)


class LockClip(P):
    clip_id: str
    locked: bool = True


class SetCaptionStyle(P):
    enabled: Optional[bool] = None
    preset: Optional[Literal["clean", "pop", "boxed", "minimal"]] = None
    size: Optional[int] = Field(default=None, ge=24, le=200)
    position: Optional[Literal["bottom", "center", "top"]] = None
    max_words: Optional[int] = Field(default=None, ge=1, le=10)
    color: Optional[str] = None
    highlight: Optional[str] = None
    font: Optional[str] = Field(default=None, max_length=40)


class EditTranscriptRange(P):
    """Delete a span of SPEECH from a clip (filler words, a stumble). Edges never land inside a word."""
    clip_id: str
    src_start_ms: int = Field(ge=0)
    src_end_ms: int = Field(gt=0)


class RestoreTranscriptRange(P):
    """Restore cut speech from an asset as a new clip. Default placement sits beside the same asset's source neighbours."""
    asset_id: str
    src_start_ms: int = Field(ge=0)
    src_end_ms: int = Field(gt=0)
    index: Optional[int] = Field(default=None, ge=0)
    snap_to_words: bool = True


class MoveTranscriptRange(P):
    """Move a span of speech one step earlier or later in the sequence (earlier/later swaps with its neighbours)."""
    clip_id: str
    src_start_ms: int = Field(ge=0)
    src_end_ms: int = Field(gt=0)
    direction: Literal["earlier", "later"]
    snap_to_words: bool = True


class EditCaptionWord(P):
    """Correct how one word is spelled in the captions. The audio is untouched."""
    asset_id: str
    start_ms: int = Field(ge=0)
    text: str = Field(max_length=60)   # empty = hide the word from the captions


class AddCaptionItem(P):
    """Add a first-class editable caption item on the caption track."""
    text: str = Field(min_length=1, max_length=500)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    style: Optional[CaptionStyle] = None   # per-caption style override; None = plan default


class SetCaptionEmphasis(P):
    """Mark one caption word for emphasis (karaoke highlight) and/or emoji."""
    asset_id: str
    start_ms: int = Field(ge=0)   # word start time
    emphasis: Optional[bool] = None   # True = emphasize (bold/highlight), False = normal
    emoji: Optional[str] = Field(default=None, max_length=16)   # emoji to show with the word


class SetAudioMix(P):
    music_asset_id: Optional[str] = None
    clear_music: bool = False
    music_gain_db: Optional[float] = Field(default=None, ge=-48, le=0)
    duck_depth_db: Optional[float] = Field(default=None, ge=-60, le=0)   # how much to duck music under dialogue
    music_src_in_ms: Optional[int] = Field(default=None, ge=0)
    music_fade_in_ms: Optional[int] = Field(default=None, ge=0, le=5000)
    ducking: Optional[bool] = None
    dialogue_gain_db: Optional[float] = Field(default=None, ge=-24, le=12)
    loudness_lufs: Optional[float] = Field(default=None, ge=-30, le=-8)
    fade_out_ms: Optional[int] = Field(default=None, ge=0, le=5000)


class AddOverlay(P):
    text: str = Field(min_length=1, max_length=120)
    kind: Literal["title", "lower_third", "callout", "progress_bar", "logo", "sticker", "end_card"] = "title"
    start_ms: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=2500, ge=500, le=15000)
    position: Optional[Literal["top", "center", "bottom"]] = None  # None = title top, lower third bottom
    size: int = Field(default=0, ge=0, le=240)
    color: Optional[str] = None
    font: Optional[str] = Field(default=None, max_length=40)
    animation: Literal["none", "fade", "pop"] = "fade"
    animation_ms: int = Field(default=180, ge=0, le=1500)


class RemoveOverlay(P):
    overlay_id: str


class TightenSilences(P):
    """Jump-cut style: split clips at long mid-speech pauses and drop the dead air (from MakeMyClip's silence removal)."""
    max_gap_ms: int = Field(default=450, ge=150, le=3000)
    keep_ms: int = Field(default=120, ge=0, le=600)
    turn_keep_ms: int = Field(default=0, ge=0, le=600)  # at a measured speaker change keep this much pause on each side (0 = keep_ms)
    clip_ids: list[str] = Field(default_factory=list)  # empty = every clip; otherwise only these (scoped re-edits)


class SetClipAudio(P):
    clip_id: str
    fx: Optional[Literal["none", "clean_voice", "podcast", "radio", "warm", "denoise"]] = None
    fade_in_ms: Optional[int] = Field(default=None, ge=0, le=3000)
    fade_out_ms: Optional[int] = Field(default=None, ge=0, le=3000)
    muted: Optional[bool] = None
    gain_db: Optional[float] = Field(default=None, ge=-30, le=12)


class SetAudioChain(P):
    """Measured dialogue cleanup steps; the renderer runs them in the fixed on-site order, not the order given."""

    clip_id: str
    steps: list[AudioStep] = Field(default_factory=list, max_length=8)


class DuplicateClip(P):
    clip_id: str


class AddSound(P):
    asset_id: str
    start_ms: int = Field(default=0, ge=0)
    duration_ms: Optional[int] = Field(default=None, ge=100, le=3_600_000)
    gain_db: Optional[float] = Field(default=None, ge=-48, le=12)


class UpdateSound(P):
    sound_id: str
    start_ms: Optional[int] = Field(default=None, ge=0)
    src_in_ms: Optional[int] = Field(default=None, ge=0)
    duration_ms: Optional[int] = Field(default=None, ge=100, le=3_600_000)
    gain_db: Optional[float] = Field(default=None, ge=-48, le=12)
    fade_in_ms: Optional[int] = Field(default=None, ge=0, le=10_000)
    fade_out_ms: Optional[int] = Field(default=None, ge=0, le=10_000)
    ducking: Optional[bool] = None
    muted: Optional[bool] = None
    loop: Optional[bool] = None


class RemoveSound(P):
    sound_id: str


class UpdateOverlay(P):
    overlay_id: str
    text: Optional[str] = Field(default=None, min_length=1, max_length=120)
    start_ms: Optional[int] = Field(default=None, ge=0)
    end_ms: Optional[int] = Field(default=None, gt=0)
    position: Optional[Literal["top", "center", "bottom"]] = None
    kind: Optional[Literal["title", "lower_third"]] = None
    size: Optional[int] = Field(default=None, ge=0, le=240)
    color: Optional[str] = None
    font: Optional[str] = Field(default=None, max_length=40)
    animation: Optional[Literal["none", "fade", "pop"]] = None
    animation_ms: Optional[int] = Field(default=None, ge=0, le=1500)


class SetTitle(P):
    title: str = Field(max_length=120)


# ----------------------------------------------------------------------------- registry
@dataclass
class Tool:
    name: str
    params: type[P]
    fn: Callable[[EditPlan, P, OpContext], str]
    doc: str
    targets: Callable[[P], list[str]] = lambda p: []


REGISTRY: dict[str, Tool] = {}


def tool(name: str, params: type[P], doc: str, targets: Callable[[P], list[str]] | None = None):
    def deco(fn):
        REGISTRY[name] = Tool(name, params, fn, doc, targets or (lambda p: [getattr(p, "clip_id")] if hasattr(p, "clip_id") else []))
        return fn
    return deco


def _find(plan: EditPlan, clip_id: str) -> tuple[int, Clip]:
    for i, c in enumerate(plan.clips):
        if c.id == clip_id:
            return i, c
    raise OpError(f"no clip with id {clip_id}")


def _asset(ctx: OpContext, asset_id: str) -> MediaAsset:
    a = ctx.assets.get(asset_id)
    if not a:
        raise OpError(f"unknown asset {asset_id}")
    return a


def _piece_id(plan: EditPlan, parent_id: str, src_in: int, src_out: int) -> str:
    """Deterministic id for a piece split off an existing clip, so replaying an agent's op batch names the same clips."""
    ids = {c.id for c in plan.clips}
    salt = 0
    while True:
        cid = "clip_" + hashlib.sha1(f"{parent_id}:{src_in}:{src_out}:{salt}".encode()).hexdigest()[:8]
        if cid not in ids:
            return cid
        salt += 1


def _snap(ms: int, asset_id: str, ctx: OpContext, edge: Literal["in", "out"]) -> int:
    """Never cut through a word: if `ms` lands inside a word, move it to that word's boundary."""
    t = ctx.transcripts.get(asset_id)
    if not t or t.is_placeholder:
        return ms
    for w in t.words:
        if w.start_ms < ms < w.end_ms:
            return w.start_ms if edge == "in" else w.end_ms
    return ms


@tool("trim_clip", TrimClip, "Change the source in/out of a clip. Times are source milliseconds; cuts are snapped to word boundaries.")
def _trim(plan, p: TrimClip, ctx):
    i, c = _find(plan, p.clip_id)
    a = _asset(ctx, c.asset_id)
    new_in = c.src_in_ms if p.src_in_ms is None else p.src_in_ms
    new_out = c.src_out_ms if p.src_out_ms is None else p.src_out_ms
    if p.snap_to_words:
        new_in, new_out = _snap(new_in, c.asset_id, ctx, "in"), _snap(new_out, c.asset_id, ctx, "out")
    if new_out > a.duration_ms:
        raise OpError(f"src_out_ms {new_out} is beyond the end of the source ({a.duration_ms} ms)")
    if new_out - new_in < 200:
        raise OpError("clip would be shorter than 200 ms")
    plan.clips[i] = c.model_copy(update={"src_in_ms": new_in, "src_out_ms": new_out, "candidate_id": c.candidate_id})
    return f"trimmed {c.id} to {new_in}-{new_out} ms"


@tool("move_clip", MoveClip, "Move a clip to a new position in the sequence (0 = first).")
def _move(plan, p: MoveClip, ctx):
    i, c = _find(plan, p.clip_id)
    plan.clips.pop(i)
    j = min(p.to_index, len(plan.clips))
    plan.clips.insert(j, c)
    return f"moved {c.id} to position {j}"


@tool("split_clip", SplitClip, "Split a clip in two at a source time.")
def _split(plan, p: SplitClip, ctx):
    i, c = _find(plan, p.clip_id)
    at = _snap(p.at_src_ms, c.asset_id, ctx, "out")
    if not (c.src_in_ms + 200 <= at <= c.src_out_ms - 200):
        raise OpError("split point must be at least 200 ms inside the clip")
    a = c.model_copy(update={"src_out_ms": at})
    b = c.model_copy(update={"id": _piece_id(plan, c.id, at, c.src_out_ms), "src_in_ms": at, "transition_in": Transition(), "role": "body"})
    plan.clips[i : i + 1] = [a, b]
    return f"split {c.id} at {at} ms"


@tool("delete_clip", DeleteClip, "Remove a clip from the sequence.")
def _delete(plan, p: DeleteClip, ctx):
    i, c = _find(plan, p.clip_id)
    plan.clips.pop(i)
    return f"deleted {c.id}"


@tool("add_clip", AddClip, "Add a source range from an asset to the sequence.", targets=lambda p: [])
def _add(plan, p: AddClip, ctx):
    a = _asset(ctx, p.asset_id)
    if a.role != "footage":
        raise OpError("only footage assets can be placed on the video track")
    s, e = (_snap(p.src_in_ms, p.asset_id, ctx, "in"), _snap(p.src_out_ms, p.asset_id, ctx, "out")) if p.snap_to_words else (p.src_in_ms, p.src_out_ms)
    if e > a.duration_ms:
        raise OpError("range is beyond the end of the source")
    trans = Transition(kind=p.transition_kind, duration_ms=0 if p.transition_kind in (None, "cut") else p.transition_ms) if p.transition_kind else Transition()
    clip = Clip(id=new_id("clip"), asset_id=p.asset_id, src_in_ms=s, src_out_ms=e, role=p.role, candidate_id=p.candidate_id, reason=p.reason, transition_in=trans)
    idx = len(plan.clips) if p.index is None else min(p.index, len(plan.clips))
    plan.clips.insert(idx, clip)
    return f"added {clip.id}"


@tool("set_crop", SetCrop, "Set framing: mode (fill|blur_fit), focus_x/focus_y (0..1 point to keep centred), zoom (1..3). A manual focus replaces any subject path.")
def _crop(plan, p: SetCrop, ctx):
    i, c = _find(plan, p.clip_id)
    upd = {k: v for k, v in p.model_dump(exclude={"clip_id"}).items() if v is not None}
    if "focus_x" in upd or "focus_y" in upd:
        upd["path"] = []
    plan.clips[i] = c.model_copy(update={"crop": CropSpec.model_validate({**c.crop.model_dump(), **upd})})
    return f"framing updated on {c.id}"


@tool("set_crop_path", SetCropPath, "Animate framing: a smoothed focus path (source ms) that keeps the subject in frame.")
def _crop_path(plan, p: SetCropPath, ctx):
    i, c = _find(plan, p.clip_id)
    ts = [k.t_ms for k in p.path]
    if any(b <= a for a, b in zip(ts, ts[1:])):
        raise OpError("crop path times must be strictly increasing")
    if ts[0] < c.src_in_ms or ts[-1] > c.src_out_ms:
        raise OpError(f"crop path must stay inside the clip ({c.src_in_ms}-{c.src_out_ms} ms)")
    mid = p.path[len(p.path) // 2]
    crop = c.crop.model_copy(update={"path": p.path, "focus_x": mid.focus_x, "focus_y": mid.focus_y})
    plan.clips[i] = c.model_copy(update={"crop": crop})
    return f"subject path with {len(p.path)} point(s) on {c.id}"


@tool("set_clip_source", SetClipSource, "Use another camera angle for a clip (multicam). Times are source ms of the new asset; the old crop path is cleared.")
def _clip_source(plan, p: SetClipSource, ctx):
    i, c = _find(plan, p.clip_id)
    a = _asset(ctx, p.asset_id)
    if a.role != "footage":
        raise OpError("only footage assets can be placed on the video track")
    if p.src_in_ms >= p.src_out_ms:
        raise OpError("src_in_ms must be before src_out_ms")
    if p.src_out_ms > a.duration_ms:
        raise OpError(f"src_out_ms {p.src_out_ms} is beyond the end of the source ({a.duration_ms} ms)")
    if p.src_out_ms - p.src_in_ms < 200:
        raise OpError("clip would be shorter than 200 ms")
    plan.clips[i] = c.model_copy(update={"asset_id": p.asset_id, "src_in_ms": p.src_in_ms, "src_out_ms": p.src_out_ms,
                                         "crop": c.crop.model_copy(update={"path": []})})
    return f"angle {p.asset_id} on {c.id}"


@tool("set_speed", SetSpeed, "Playback speed 0.5-2.0 for a clip.")
def _speed(plan, p: SetSpeed, ctx):
    i, c = _find(plan, p.clip_id)
    plan.clips[i] = c.model_copy(update={"speed": p.speed})
    return f"speed {p.speed}x on {c.id}"


@tool("set_speed_ramp", SetSpeedRamp, "Split a clip at a source time and play the two halves at different speeds (stepped ramp; audio stays in sync via atempo).")
def _speed_ramp(plan, p: SetSpeedRamp, ctx):
    i, c = _find(plan, p.clip_id)
    at = _snap(p.at_src_ms, c.asset_id, ctx, "out")
    if not (c.src_in_ms + 200 <= at <= c.src_out_ms - 200):
        raise OpError("ramp point must be at least 200 ms inside the clip")
    if (at - c.src_in_ms) / p.speed_a < 250 or (c.src_out_ms - at) / p.speed_b < 250:
        raise OpError("both ramp segments must be at least 250 ms on the timeline")
    a = c.model_copy(update={"src_out_ms": at, "speed": p.speed_a})
    b = c.model_copy(update={"id": _piece_id(plan, c.id, at, c.src_out_ms), "src_in_ms": at, "transition_in": Transition(), "speed": p.speed_b})
    plan.clips[i : i + 1] = [a, b]
    return f"speed ramp on {c.id} at {at} ms ({p.speed_a}x -> {p.speed_b}x)"


@tool("set_color", SetColor, "Per-clip colour: exposure (eq brightness), contrast, saturation, temperature (warm/cool), look and look intensity.")
def _color(plan, p: SetColor, ctx):
    i, c = _find(plan, p.clip_id)
    upd = {k: v for k, v in p.model_dump(exclude={"clip_id"}).items() if v is not None}
    try:
        color = ColorSpec.model_validate({**c.color.model_dump(), **upd})
    except Exception as e:
        raise OpError(_short(e))
    plan.clips[i] = c.model_copy(update={"color": color})
    return f"colour updated on {c.id}"


@tool("set_transition", SetTransition, "Set the transition INTO a clip (cut, fade, dissolve, wipeleft, slideup).")
def _trans(plan, p: SetTransition, ctx):
    i, c = _find(plan, p.clip_id)
    if i == 0 and p.kind != "cut":
        raise OpError("the first clip has nothing to transition from")
    plan.clips[i] = c.model_copy(update={"transition_in": Transition(kind=p.kind, duration_ms=0 if p.kind == "cut" else p.duration_ms)})
    return f"{p.kind} into {c.id}"


@tool("set_clip_gain", SetClipGain, "Per-clip dialogue gain in dB.")
def _cgain(plan, p: SetClipGain, ctx):
    i, c = _find(plan, p.clip_id)
    plan.clips[i] = c.model_copy(update={"gain_db": p.gain_db})
    return f"gain {p.gain_db} dB on {c.id}"


@tool("lock_clip", LockClip, "Lock a clip so AI revisions cannot change it.")
def _lock(plan, p: LockClip, ctx):
    i, c = _find(plan, p.clip_id)
    plan.clips[i] = c.model_copy(update={"locked": p.locked})
    return f"{'locked' if p.locked else 'unlocked'} {c.id}"


@tool("set_caption_style", SetCaptionStyle, "Caption preset (clean|pop|boxed|minimal), size px, position, words per caption, colours, on/off.")
def _cap(plan, p: SetCaptionStyle, ctx):
    upd = {k: v for k, v in p.model_dump().items() if v is not None}
    plan.captions = CaptionStyle.model_validate({**plan.captions.model_dump(), **upd})
    return "caption style updated"


@tool("set_audio_mix", SetAudioMix, "Music asset, music gain dB, section start, fade-in, ducking on/off, dialogue gain dB, target loudness LUFS, fade-out.")
def _mix(plan, p: SetAudioMix, ctx):
    upd = {k: v for k, v in p.model_dump(exclude={"clear_music"}).items() if v is not None}
    if p.music_asset_id:
        if _asset(ctx, p.music_asset_id).role not in ("music",):
            raise OpError("that asset is not a music track")
    if p.music_src_in_ms is not None:
        mid = p.music_asset_id or plan.audio.music_asset_id
        if mid and p.music_src_in_ms >= _asset(ctx, mid).duration_ms:
            raise OpError("music section start is past the end of the track")
    cur = plan.audio.model_dump()
    if p.clear_music:
        cur["music_asset_id"] = None
    plan.audio = AudioMix.model_validate({**cur, **upd})
    return "audio mix updated"


@tool("add_overlay", AddOverlay, "Add a title or lower-third text overlay at a timeline time (size, colour, font, fade/pop animation).", targets=lambda p: [])
def _ov(plan, p: AddOverlay, ctx):
    dur = plan_duration_ms(plan)
    end = min(p.start_ms + p.duration_ms, max(dur, p.start_ms + 500))
    try:
        ov = Overlay(id=new_id("ov"), kind=p.kind, text=p.text, start_ms=p.start_ms, end_ms=end, position=p.position or ("bottom" if p.kind == "lower_third" else "top"),
                     size=p.size, color=p.color, font=p.font, animation=p.animation, animation_ms=p.animation_ms)
    except Exception as e:
        raise OpError(_short(e))
    plan.overlays.append(ov)
    return "overlay added"


@tool("remove_overlay", RemoveOverlay, "Remove a text overlay.", targets=lambda p: [])
def _rmov(plan, p: RemoveOverlay, ctx):
    n = len(plan.overlays)
    plan.overlays = [o for o in plan.overlays if o.id != p.overlay_id]
    if len(plan.overlays) == n:
        raise OpError(f"no overlay {p.overlay_id}")
    return "overlay removed"


@tool("init_plan", InitPlan, "Start a fresh draft (sets brief, output profile and title; empties the timeline).", targets=lambda p: [])
def _init(plan, p: InitPlan, ctx):
    try:
        brief = Brief.model_validate(p.brief)
    except Exception as e:
        raise OpError(f"bad brief: {_short(e)}")
    fresh = EditPlan(project_id=plan.project_id, profile=OutputProfile.for_aspect(brief.aspect), brief=brief, title=p.title, story=p.story, provenance=p.provenance)
    fresh.captions = fresh.captions.model_copy(update={"enabled": brief.captions})
    keep = ("captions", "audio", "word_fixes", "locks", "overlays", "sounds") if p.keep_presentation else ()
    for k in EditPlan.model_fields:
        if k not in ("project_id", "revision") and k not in keep:
            setattr(plan, k, getattr(fresh, k))
    return "re-planned the draft (kept your caption, audio and lock settings)" if keep else "started a new draft"


@tool("add_lock", AddLock, "Lock a scope (clip, time range, track or element) so AI agents cannot change it.", targets=lambda p: [])
def _addlock(plan, p: AddLock, ctx):
    try:
        sc = ScopeRef.model_validate(p.scope)
    except Exception as e:
        raise OpError(f"bad scope: {_short(e)}")
    if sc.kind not in ("whole", "time_range", "clip", "track", "element"):
        raise OpError(f"a lock cannot cover a '{sc.kind}' scope")
    plan.locks.append(Lock(id=new_id("lock"), scope=sc, reason=p.reason, created=__import__("time").time()))
    return f"locked {sc.label()} for AI"


@tool("remove_lock", RemoveLock, "Remove a lock.", targets=lambda p: [])
def _rmlock(plan, p: RemoveLock, ctx):
    n = len(plan.locks)
    plan.locks = [x for x in plan.locks if x.id != p.lock_id]
    if len(plan.locks) == n:
        raise OpError(f"no lock {p.lock_id}")
    return "lock removed"


@tool("set_clip_audio", SetClipAudio, "Per-clip audio: voice effect (none|clean_voice|podcast|radio|warm|denoise), fade in/out ms, mute, gain dB.")
def _caudio(plan, p: SetClipAudio, ctx):
    i, c = _find(plan, p.clip_id)
    upd = {k: v for k, v in p.model_dump(exclude={"clip_id"}).items() if v is not None}
    plan.clips[i] = Clip.model_validate({**c.model_dump(), **upd})
    return f"audio updated on {c.id}"


@tool("set_audio_chain", SetAudioChain, "Measured dialogue cleanup on a clip: declick, dehum, dehiss, highpass, eq, compress, deess (fixed order at render).")
def _achain(plan, p: SetAudioChain, ctx):
    i, c = _find(plan, p.clip_id)
    steps = [s for s in AUDIO_STEPS if s in p.steps]
    plan.clips[i] = c.model_copy(update={"audio_chain": steps})
    return f"audio chain on {c.id}: {', '.join(steps) or 'none'}"


@tool("edit_transcript_range", EditTranscriptRange, "Delete a span of speech from a clip (remnants keep whole words; remnants under 200 ms are dropped only if they hold no speech).")
def _etr(plan, p: EditTranscriptRange, ctx):
    i, c = _find(plan, p.clip_id)
    a, b = max(p.src_start_ms, c.src_in_ms), min(p.src_end_ms, c.src_out_ms)
    if b - a < 40:
        raise OpError("that range is not inside the clip")
    left_out, right_in = _snap(a, c.asset_id, ctx, "out"), _snap(b, c.asset_id, ctx, "in")
    if right_in < left_out:  # the span lies inside a single word: nothing can be removed without cutting it
        raise OpError("the span lies inside one word; refusing to cut through it")
    t = ctx.transcripts.get(c.asset_id)

    def has_speech(x: int, y: int) -> bool:
        return bool(t and any(x <= (w.start_ms + w.end_ms) // 2 < y for w in t.words))

    pieces: list[tuple[int, int]] = []
    for x, y in ((c.src_in_ms, left_out), (right_in, c.src_out_ms)):
        if y - x >= 200:
            pieces.append((x, y))
        elif y - x > 0 and has_speech(x, y):
            raise OpError("removing that span would leave a sliver that still contains speech")
    if not pieces:
        raise OpError("that would remove the whole clip; use delete_clip instead")
    new: list[Clip] = []
    for k, (x, y) in enumerate(pieces):
        if k == 0:
            new.append(c.model_copy(update={"src_in_ms": x, "src_out_ms": y}))
        else:
            new.append(c.model_copy(update={"id": _piece_id(plan, c.id, x, y), "src_in_ms": x, "src_out_ms": y, "transition_in": Transition(), "role": "body"}))
    plan.clips[i : i + 1] = new
    return f"removed {(right_in - left_out) / 1000:.2f}s of speech from {c.id}"


@tool("restore_transcript_range", RestoreTranscriptRange, "Restore cut speech from an asset as a new clip, inserted beside its source neighbours in the sequence.")
def _restore(plan, p: RestoreTranscriptRange, ctx):
    a = _asset(ctx, p.asset_id)
    if a.role != "footage":
        raise OpError("only footage assets can be placed on the video track")
    s, e = (_snap(p.src_start_ms, p.asset_id, ctx, "in"), _snap(p.src_end_ms, p.asset_id, ctx, "out")) if p.snap_to_words else (p.src_start_ms, p.src_end_ms)
    if e > a.duration_ms:
        raise OpError("range is beyond the end of the source")
    if e - s < 200:
        raise OpError("restore at least 200 ms of speech")
    if any(c.asset_id == p.asset_id and c.src_in_ms < e and c.src_out_ms > s for c in plan.clips):
        raise OpError("that source range is already in the edit")
    idx = p.index
    if idx is None:
        idx = len(plan.clips)
        for i, c in enumerate(plan.clips):
            if c.asset_id == p.asset_id and c.src_in_ms >= e:
                idx = i
                break
        else:
            for i, c in enumerate(plan.clips):
                if c.asset_id == p.asset_id and c.src_out_ms <= s:
                    idx = i + 1
    idx = min(idx, len(plan.clips))
    ref = (next((c for c in plan.clips if c.asset_id == p.asset_id and c.src_out_ms == s), None)
           or next((c for c in plan.clips if c.asset_id == p.asset_id and c.src_in_ms == e), None))
    base: dict = {"speed": 1.0}
    if ref:
        base.update({"speed": ref.speed, "crop": {**ref.crop.model_dump(), "path": []}, "color": ref.color.model_dump(),
                     "gain_db": ref.gain_db, "fx": ref.fx, "audio_chain": list(ref.audio_chain), "muted": ref.muted})
    clip = Clip.model_validate({"id": new_id("clip"), "asset_id": p.asset_id, "src_in_ms": s, "src_out_ms": e,
                                "reason": "restored from transcript", **base})
    plan.clips.insert(idx, clip)
    return f"restored {(e - s) / 1000:.2f}s of speech at position {idx}"


@tool("move_transcript_range", MoveTranscriptRange, "Move a span of speech one clip-step earlier or later in the sequence, splitting its clip around the span first.")
def _mtr(plan, p: MoveTranscriptRange, ctx):
    i, c = _find(plan, p.clip_id)
    a, b = max(p.src_start_ms, c.src_in_ms), min(p.src_end_ms, c.src_out_ms)
    if b - a < 40:
        raise OpError("that range is not inside the clip")
    left_out, right_in = (_snap(a, c.asset_id, ctx, "out"), _snap(b, c.asset_id, ctx, "in")) if p.snap_to_words else (a, b)
    if right_in < left_out:
        raise OpError("the span lies inside one word; refusing to cut through it")
    if right_in - left_out < 200:
        raise OpError("move at least 200 ms of speech")
    t = ctx.transcripts.get(c.asset_id)
    pieces: list[tuple[int, int]] = []
    for x, y in ((c.src_in_ms, left_out), (right_in, c.src_out_ms)):
        if y - x >= 200:
            pieces.append((x, y))
        elif y - x > 0 and t and any(x <= (w.start_ms + w.end_ms) // 2 < y for w in t.words):
            raise OpError("moving that span would leave a sliver that still contains speech")
    whole = not pieces
    rem: list[Clip] = []
    for k, (x, y) in enumerate(pieces):
        if k == 0:
            rem.append(c.model_copy(update={"src_in_ms": x, "src_out_ms": y}))
        else:
            rem.append(c.model_copy(update={"id": _piece_id(plan, c.id, x, y), "src_in_ms": x, "src_out_ms": y, "transition_in": Transition(), "role": "body"}))
    mid = c if whole else c.model_copy(update={"id": _piece_id(plan, c.id, left_out, right_in), "src_in_ms": left_out, "src_out_ms": right_in, "transition_in": Transition(), "role": "body"})
    base = plan.clips[:i] + rem + plan.clips[i + 1:]
    has_prefix = (left_out - c.src_in_ms) >= 200
    natural = i + (1 if has_prefix else 0)
    target = max(0, min(natural - 1 if p.direction == "earlier" else natural + 1, len(base)))
    if target == natural:
        raise OpError(f"already at the {'start' if p.direction == 'earlier' else 'end'} of the edit")
    base.insert(target, mid)
    plan.clips[:] = base
    return f"moved {(right_in - left_out) / 1000:.2f}s of speech {p.direction}"


@tool("edit_caption_word", EditCaptionWord, "Fix the spelling of one caption word, or hide it with empty text (keyed by the word's source start time).", targets=lambda p: [])
def _ecw(plan, p: EditCaptionWord, ctx):
    t = ctx.transcripts.get(p.asset_id)
    if not t or not any(w.start_ms == p.start_ms for w in t.words):
        raise OpError("no word starts at that time in that asset's transcript")
    txt = p.text.strip()
    if "\n" in txt:
        raise OpError("caption text must be a single line")
    plan.word_fixes = [f for f in plan.word_fixes if not (f.asset_id == p.asset_id and f.start_ms == p.start_ms)] + [WordFix(asset_id=p.asset_id, start_ms=p.start_ms, text=txt)]
    return f"caption word at {p.start_ms} ms now reads '{txt}'"


@tool("add_caption_item", AddCaptionItem, "Add a first-class editable caption item on the caption track.", targets=lambda p: [])
def _aci(plan, p: AddCaptionItem, ctx):
    if p.start_ms >= p.end_ms:
        raise OpError("caption end must be after start")
    if p.end_ms > plan.duration_ms:
        raise OpError("caption end is past the end of the edit")
    # overlap check: caption items on the caption track may not overlap
    caps = [it for t in plan.tracks if t.kind == "caption" for it in t.items if isinstance(it, CaptionItem)]
    for existing in caps:
        if p.start_ms < existing.end_ms and p.end_ms > existing.start_ms:
            raise OpError(f"caption {p.start_ms}-{p.end_ms} overlaps existing caption {existing.start_ms}-{existing.end_ms}")
    ci = CaptionItem(
        id=new_id("cap"),
        text=p.text,
        start_ms=p.start_ms,
        end_ms=p.end_ms,
        style=p.style,
    )
    # find the caption track
    caption_track = next((t for t in plan.tracks if t.kind == "caption"), None)
    if caption_track is None:
        raise OpError("no caption track in the plan")
    caption_track.items.append(ci)
    return f"added caption {p.start_ms}-{p.end_ms} ms"


@tool("set_caption_emphasis", SetCaptionEmphasis, "Mark one caption word for emphasis (karaoke highlight) and/or emoji.", targets=lambda p: [])
def _sce(plan, p: SetCaptionEmphasis, ctx):
    if p.emphasis is None and p.emoji is None:
        raise OpError("must set emphasis or emoji (or both)")
    found = False
    for t in plan.tracks:
        if t.kind != "caption":
            continue
        for it in t.items:
            if isinstance(it, CaptionItem):
                for w in it.words:
                    if w.start_ms == p.start_ms:
                        if p.emphasis is not None:
                            w.emphasis = p.emphasis
                        if p.emoji is not None:
                            w.emoji = p.emoji
                        found = True
                        break
                if found:
                    break
        if found:
            break
    if not found:
        raise OpError(f"no word starts at {p.start_ms} ms on the caption track")
    return f"caption word at {p.start_ms} ms emphasis={p.emphasis} emoji={p.emoji or ''}"




@tool("duplicate_clip", DuplicateClip, "Duplicate a clip and place the copy right after it.")
def _dup(plan, p: DuplicateClip, ctx):
    i, c = _find(plan, p.clip_id)
    plan.clips.insert(i + 1, c.model_copy(update={"id": new_id("clip"), "locked": False, "transition_in": Transition()}))
    return f"duplicated {c.id}"


def _sound(plan: EditPlan, sid: str) -> tuple[int, SoundItem]:
    for i, x in enumerate(plan.sounds):
        if x.id == sid:
            return i, x
    raise OpError(f"no sound with id {sid}")


@tool("add_sound", AddSound, "Place a sound effect or music asset on the timeline at a timeline time (ms).", targets=lambda p: [])
def _addsound(plan, p: AddSound, ctx):
    a = _asset(ctx, p.asset_id)
    if a.role not in ("music", "sfx"):
        raise OpError("only music or sound-effect assets can be placed as sounds")
    dur = p.duration_ms or (min(a.duration_ms, 8000) if a.role == "sfx" else min(a.duration_ms, max(5000, plan_duration_ms(plan) - p.start_ms)))
    dur = min(dur, a.duration_ms) if not (a.role == "music") else dur
    item = SoundItem(id=new_id("snd"), asset_id=a.asset_id, kind=a.role, start_ms=p.start_ms, duration_ms=max(100, dur),  # type: ignore[arg-type]
                     gain_db=p.gain_db if p.gain_db is not None else (-6.0 if a.role == "sfx" else -18.0), ducking=a.role == "music", loop=a.role == "music" and dur > a.duration_ms)
    plan.sounds.append(item)
    return f"added {a.original_filename.replace('.wav', '')} at {p.start_ms / 1000:.1f}s"


@tool("update_sound", UpdateSound, "Change a placed sound: start, trim, gain, fades, ducking, mute, loop.", targets=lambda p: [])
def _updsound(plan, p: UpdateSound, ctx):
    i, x = _sound(plan, p.sound_id)
    upd = {k: v for k, v in p.model_dump(exclude={"sound_id"}).items() if v is not None}
    a = _asset(ctx, x.asset_id)
    new = SoundItem.model_validate({**x.model_dump(), **upd})
    if not new.loop and new.src_in_ms + new.duration_ms > a.duration_ms + 50:
        new = new.model_copy(update={"duration_ms": max(100, a.duration_ms - new.src_in_ms)})
    plan.sounds[i] = new
    return "sound updated"


@tool("remove_sound", RemoveSound, "Remove a placed sound.", targets=lambda p: [])
def _rmsound(plan, p: RemoveSound, ctx):
    i, x = _sound(plan, p.sound_id)
    plan.sounds.pop(i)
    return "sound removed"


@tool("update_overlay", UpdateOverlay, "Edit a text overlay: text, timeline start/end, position, kind, size, colour, font, animation.", targets=lambda p: [])
def _updov(plan, p: UpdateOverlay, ctx):
    for i, o in enumerate(plan.overlays):
        if o.id == p.overlay_id:
            upd = {k: v for k, v in p.model_dump(exclude={"overlay_id"}).items() if v is not None}
            try:
                plan.overlays[i] = Overlay.model_validate({**o.model_dump(), **upd})
            except Exception as e:
                raise OpError(_short(e))
            return "overlay updated"
    raise OpError(f"no overlay {p.overlay_id}")


@tool("set_title", SetTitle, "Set the project's working title.", targets=lambda p: [])
def _title(plan, p: SetTitle, ctx):
    plan.title = p.title
    return "title set"


@tool("tighten_silences", TightenSilences, "Remove dead air: split clips at pauses longer than max_gap_ms and drop the gap.", targets=lambda p: [])
def _tighten(plan, p: TightenSilences, ctx):
    out: list[Clip] = []
    removed = 0
    for c in plan.clips:
        t = ctx.transcripts.get(c.asset_id)
        words = words_for_clip(c, t)
        if (p.clip_ids and c.id not in p.clip_ids) or (c.locked and ctx.actor == "ai") or len(words) < 2 or (t and t.is_placeholder):
            out.append(c)
            continue
        ranges: list[tuple[int, int]] = []
        start = c.src_in_ms
        for a, b in zip(words, words[1:]):
            if b.start_ms - a.end_ms > p.max_gap_ms:
                keep = p.turn_keep_ms if p.turn_keep_ms and a.speaker and b.speaker and a.speaker != b.speaker else p.keep_ms
                cut_end = a.end_ms + keep
                next_start = max(cut_end + 1, b.start_ms - keep)
                if cut_end - start >= 200 and c.src_out_ms - next_start >= 200:
                    ranges.append((start, cut_end))
                    removed += next_start - cut_end
                    start = next_start
        ranges.append((start, c.src_out_ms))
        for k, (s_, e_) in enumerate(ranges):
            if k == 0:
                out.append(c.model_copy(update={"src_in_ms": s_, "src_out_ms": e_}))
            else:
                out.append(c.model_copy(update={"id": _piece_id(plan, c.id, s_, e_), "src_in_ms": s_, "src_out_ms": e_, "transition_in": Transition(), "role": "body"}))
    if removed == 0:
        raise OpError("no pauses longer than the threshold were found")
    plan.clips = out
    return f"removed {removed / 1000:.1f}s of dead air"


# ----------------------------------------------------------------------------- execution
def catalog() -> list[dict]:
    """Machine-readable tool catalogue given to the LLM (names + JSON schema + description)."""
    return [{"tool": t.name, "description": t.doc, "params": t.params.model_json_schema().get("properties", {})} for t in REGISTRY.values()]


def validate_plan(plan: EditPlan, ctx: OpContext) -> list[str]:
    """Hard errors raise OpError; soft problems come back as warnings."""
    warnings: list[str] = []
    for c in plan.clips:
        a = ctx.assets.get(c.asset_id)
        if a is None:
            raise OpError(f"clip {c.id} references unknown asset {c.asset_id}")
        if c.src_out_ms > a.duration_ms + 50:
            raise OpError(f"clip {c.id} runs past the end of its source ({c.src_out_ms} > {a.duration_ms} ms)")
    ids = [c.id for c in plan.clips]
    if len(set(ids)) != len(ids):
        raise OpError("duplicate clip ids")
    if plan.audio.music_asset_id and plan.audio.music_asset_id not in ctx.assets:
        raise OpError("music asset missing")
    for x in plan.sounds:
        if x.asset_id not in ctx.assets:
            raise OpError(f"sound {x.id} references a missing asset")
    if plan.clips and any(t.is_placeholder for t in ctx.transcripts.values()):
        warnings.append("No real transcript: clips were chosen from audio energy only. Install faster-whisper or import a transcript for story-aware edits.")
    dur = plan_duration_ms(plan)
    if plan.clips and not (3_000 <= dur <= 185_000):
        warnings.append(f"output length {dur / 1000:.1f}s is outside the usual 3-180 s short-form range")
    target = plan.brief.target_duration_s * 1000
    if plan.clips and abs(dur - target) > max(5000, target * 0.35):
        warnings.append(f"output length {dur / 1000:.1f}s is far from the {plan.brief.target_duration_s}s target")
    for i, c in enumerate(plan.clips):
        for other in plan.clips[i + 1 :]:
            if c.asset_id == other.asset_id and c.src_in_ms < other.src_out_ms and other.src_in_ms < c.src_out_ms:
                warnings.append(f"clips {c.id} and {other.id} overlap in the source (repeated footage)")
    for c in plan.clips:
        t = ctx.transcripts.get(c.asset_id)
        if t and not t.is_placeholder:
            for w in t.words:
                if (w.start_ms + 40 < c.src_in_ms < w.end_ms - 40) or (w.start_ms + 40 < c.src_out_ms < w.end_ms - 40):
                    warnings.append(f"clip {c.id} cuts through the word '{w.text}'")
                    break
    return warnings


def execute(plan: EditPlan, name: str, params: dict, ctx: OpContext) -> tuple[EditPlan, str, list[str]]:
    """Apply one named op to a copy of the plan. Returns (new_plan, message, warnings). Raises OpError."""
    t = REGISTRY.get(name)
    if not t:
        raise OpError(f"unknown tool '{name}'. Available: {', '.join(sorted(REGISTRY))}")
    try:
        p = t.params.model_validate(params)
    except Exception as e:  # pydantic ValidationError -> readable message
        raise OpError(f"bad parameters for {name}: {_short(e)}") from e
    new = plan.model_copy(deep=True)
    if ctx.actor == "ai":
        locked = {c.id for c in plan.clips if c.locked}
        hit = [x for x in t.targets(p) if x in locked]
        if hit:
            raise OpError(f"clip {hit[0]} is locked by the user and cannot be changed by the AI")
    msg = t.fn(new, p, ctx)
    try:
        new = EditPlan.model_validate(new.model_dump())
    except Exception as e:
        raise OpError(f"{name} produced an invalid plan: {_short(e)}") from e
    warnings = validate_plan(new, ctx)
    new.warnings = warnings
    return new, msg, warnings


def _short(e: Exception) -> str:
    try:
        errs = e.errors()  # type: ignore[attr-defined]
        return "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in errs[:3])
    except Exception:
        return str(e)[:200]

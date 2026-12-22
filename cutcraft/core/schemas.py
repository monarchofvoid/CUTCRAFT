"""Versioned data contracts. Everything the platform persists or exchanges is defined here.

Rules (Phase 1 plan, section 7.4):
  * integer milliseconds everywhere - never floating-point seconds;
  * source time and timeline time are separate concepts;
  * the LLM never supplies source timestamps; they come from ASR/analysis records.
"""
from __future__ import annotations

import re
from math import isfinite
from typing import Annotated, Literal, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "1.7"
SCHEMA_VERSION_V3 = "3.1"  # data model v3 (plan section 5); default data model (legacy 1.7 view via CUTCRAFT_PLAN_V3=0)
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}  # PQ, HLG


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ----------------------------------------------------------------------------- media
class MediaAsset(Strict):
    asset_id: str
    original_filename: str
    relative_path: str
    sha256: str
    role: Literal["footage", "music", "sfx"] = "footage"
    duration_ms: int
    width: int = 0  # display size (rotation already applied)
    height: int = 0
    fps_num: int = 0
    fps_den: int = 1
    video_codec: Optional[str] = None
    audio_codec: Optional[str] = None
    sample_rate: Optional[int] = None
    channels: Optional[int] = None
    rotation: int = 0
    pixel_format: Optional[str] = None
    has_audio: bool = False
    has_video: bool = True
    probe_version: str = "1"  # "2" = colour/clock fields below were probed
    colour_primaries: Optional[str] = None
    colour_transfer: Optional[str] = None
    colour_space: Optional[str] = None
    bit_depth: int = 0
    av_offset_ms: int = 0  # audio stream start minus video stream start (source clock)
    proxy_path: Optional[str] = None
    proxy_width: int = 0
    proxy_height: int = 0
    audio_path: Optional[str] = None
    thumb_path: Optional[str] = None

    @property
    def fps(self) -> float:
        return self.fps_num / self.fps_den if self.fps_den else 0.0

    @property
    def is_hdr(self) -> bool:
        return self.colour_transfer in HDR_TRANSFERS or (self.colour_primaries == "bt2020" and self.bit_depth >= 10)


class Word(Strict):
    text: str
    start_ms: int
    end_ms: int
    prob: float = 1.0
    speaker: Optional[str] = None
    emphasis: bool = False  # caption emphasis (v3.1); transcript words leave this False
    emoji: str = Field(default="", max_length=16)


class Transcript(Strict):
    asset_id: str
    language: str = "und"
    model: str = "unknown"
    is_placeholder: bool = False  # True when produced by the mock ASR (no real speech recognition)
    words: list[Word] = Field(default_factory=list)


class Span(Strict):
    start_ms: int
    end_ms: int


class MusicSection(Strict):
    """One level-based music section. The kind is a heuristic label (intro/verse/drop/outro), not musical ground truth."""

    kind: str
    start_ms: int
    end_ms: int
    mean_db: float = 0.0


class LoudnessReport(Strict):
    """Measured EBU R128 loudness of one asset's audio (derived cache, not truth). provider 'none' when unmeasurable."""

    asset_id: str
    provider: str = "none"
    lufs: Optional[float] = None
    true_peak: Optional[float] = None
    lra: Optional[float] = None
    error: str = ""


class BeatGrid(Strict):
    """Music pulse measured from the decoded audio. Empty beats_ms means no usable pulse (no beat-sync claims)."""

    asset_id: str
    bpm: float = 0.0
    beats_ms: list[int] = Field(default_factory=list)
    provider: str = "none"
    confidence: float = 0.0
    meter: int = 0  # beats per bar (2/3/4); 0 = no accent stood out
    downbeats_ms: list[int] = Field(default_factory=list)
    sections: list[MusicSection] = Field(default_factory=list)


class SpeakerTurn(Strict):
    """One continuous run of speech by one speaker (measured, not guessed)."""

    speaker: str
    start_ms: int
    end_ms: int


class Diarisation(Strict):
    """Speaker turns measured from the audio. Empty turns means diarisation was impossible (e.g. placeholder transcript)."""

    asset_id: str
    provider: str = "none"
    confidence: float = 0.0  # separation of the chosen split; 0 when one speaker
    speakers: list[str] = Field(default_factory=list)
    turns: list[SpeakerTurn] = Field(default_factory=list)


class CameraSync(Strict):
    """One angle in a multicam group. `start_ms` is the camera's own clock at reference time 0 (cam = ref + start)."""

    asset_id: str
    start_ms: int = 0
    sync_confidence: float = 0.0


class MulticamGroup(Strict):
    """Angles of the same recording, aligned by their audio. The first camera is the reference clock."""

    group_id: str
    reference_asset_id: str
    cameras: list[CameraSync] = Field(default_factory=list)


class Scene(Strict):
    scene_id: str
    asset_id: str
    start_ms: int
    end_ms: int
    keyframe: Optional[str] = None
    cut_score: float = 0.0  # strength of the cut that opened this scene (0..1)


class FaceBox(Strict):
    """A detected subject box at one source time. Coordinates are normalised to the frame (centre + size)."""

    t_ms: int = Field(ge=0)
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    w: float = Field(default=0.1, gt=0.0, le=1.0)
    h: float = Field(default=0.1, gt=0.0, le=1.0)
    score: float = 0.0


class FaceTrack(Strict):
    track_id: str
    asset_id: str
    boxes: list[FaceBox] = Field(default_factory=list)


class ShotInfo(Strict):
    """One shot's measured label and quality scores (signals, not truth). Normalised 0..1 unless noted."""

    shot_id: str
    asset_id: str
    start_ms: int
    end_ms: int
    shot_type: str = "unknown"  # close_up | medium | wide | b_roll | unknown (no face model: cannot tell)
    sharpness: float = 0.0      # variance of the Laplacian on grey frames (higher = crisper; not 0..1)
    exposure: float = 0.0       # mean luma / 255
    motion: float = 0.0         # mean frame-to-frame change (shake/handheld proxy)
    noise: float = 0.0          # mean high-frequency residual (grain proxy)
    salient_x: float = 0.5      # salient-region centre x (0..1), spectral residual on grey frames
    salient_y: float = 0.5      # salient-region centre y (0..1)
    saliency_strength: float = 0.0  # 0..1 peak-vs-median contrast; 0 on a flat frame
    saliency_area: float = 0.0  # share of the frame above the saliency threshold


class ShotCaption(Strict):
    """One shot's vision-model caption. Derived analysis cache, not truth; an empty caption records an error."""

    shot_id: str
    asset_id: str
    start_ms: int
    end_ms: int
    caption: str = ""
    provider: str = ""
    keyframe_sha256: str = ""
    error: str = ""


class ShotText(Strict):
    """One shot's vision-model on-screen text. Derived analysis cache, not truth; empty text with no error means none seen."""

    shot_id: str
    asset_id: str
    start_ms: int
    end_ms: int
    text: str = ""
    provider: str = ""
    keyframe_sha256: str = ""
    error: str = ""


class ShotColour(Strict):
    """One shot's measured colour (0..1 sRGB means), its skin sample with a real face detector, and scopes."""

    shot_id: str
    asset_id: str
    start_ms: int
    end_ms: int
    r: float = 0.5
    g: float = 0.5
    b: float = 0.5
    luma: float = 0.5
    saturation: float = 0.0
    skin_r: Optional[float] = None
    skin_g: Optional[float] = None
    skin_b: Optional[float] = None
    luma_hist: list[float] = Field(default_factory=list)  # 16 bins over luma 0..1, sums to 1
    chroma_u: float = 0.0                                 # mean Cb (blue-yellow), -0.5..0.5
    chroma_v: float = 0.0                                 # mean Cr (red-cyan), -0.5..0.5
    chroma_radius: float = 0.0                            # mean chroma magnitude (saturation on the vectorscope)
    chroma_spread: float = 0.0                            # chroma std around the mean (colour diversity)
    hue_hist: list[float] = Field(default_factory=list)   # 12 bins (30 deg each), sum = chromatic pixel share
    clipped_highlights: float = 0.0                       # share of pixels with luma >= 0.98
    crushed_shadows: float = 0.0                          # share of pixels with luma <= 0.02


class Candidate(Strict):
    """A scored, explainable candidate moment. Scores are signals, not truth."""
    candidate_id: str
    asset_id: str
    source_start_ms: int
    source_end_ms: int
    first_word: int
    last_word: int
    transcript_text: str
    scores: dict[str, float] = Field(default_factory=dict)
    total: float = 0.0
    reason_codes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    @property
    def duration_ms(self) -> int:
        return self.source_end_ms - self.source_start_ms


# ----------------------------------------------------------------------------- brief
class Brief(Strict):
    text: str = ""
    target_duration_s: int = Field(default=30, ge=5, le=180)
    style: Literal["balanced", "punchy", "calm"] = "balanced"
    keywords: list[str] = Field(default_factory=list)
    captions: bool = True
    aspect: Literal["9:16", "1:1", "16:9"] = "9:16"
    music: bool = True


# ----------------------------------------------------------------------------- treatment
class TreatmentBeat(Strict):
    """One beat of the edit treatment: what it must achieve, and the measured moments that could carry it."""

    role: Literal["hook", "setup", "body", "payoff", "close"]
    goal: str = ""
    candidate_ids: list[str] = Field(default_factory=list)  # a shortlist, not a cut: the story model chooses
    why: str = ""


class Treatment(Strict):
    """The saved plan behind an edit (plan 3.1): structure, pacing, coverage, direction and risks.

    Code measures it from the analysis and the brief; the story model executes it and still owns the final choice of
    moments. It is written for one request, so a later run reuses it only while the request is unchanged.
    """

    schema_version: str = SCHEMA_VERSION
    project_id: str
    request: str = ""
    aspect: str = "9:16"
    target_s: int = Field(default=30, ge=5, le=180)
    style: Literal["balanced", "punchy", "calm"] = "balanced"
    structure: list[TreatmentBeat] = Field(default_factory=list)
    pacing: dict[str, str] = Field(default_factory=dict)      # role -> fast | hold
    coverage: dict[str, str] = Field(default_factory=dict)    # measured facts, one short line each
    direction: dict[str, str] = Field(default_factory=dict)   # captions | graphics | sound | colour goals
    agents: list[str] = Field(default_factory=list)           # optional specialists the treatment calls for
    risks: list[str] = Field(default_factory=list)
    basis: dict[str, str] = Field(default_factory=dict)       # provenance: what this was written from


# ----------------------------------------------------------------------------- edit plan
class OutputProfile(Strict):
    width: int = 1080
    height: int = 1920
    fps: int = 30
    audio_rate: int = 48000
    name: str = "vertical_1080"

    @classmethod
    def for_aspect(cls, aspect: str) -> "OutputProfile":
        return {
            "9:16": cls(width=1080, height=1920, name="vertical_1080"),
            "1:1": cls(width=1080, height=1080, name="square_1080"),
            "16:9": cls(width=1920, height=1080, name="landscape_1080"),
        }[aspect]


class BrandKit(Strict):
    """Project-level brand settings for graphics: the fonts and colours a designer may use, never invented per run."""

    name: str = Field(default="", max_length=80)  # used when the user says "add my name"
    font: str = Field(default="Arial", max_length=40)
    primary: str = "#FFFFFF"
    secondary: str = "#FFD400"
    title_size: int = Field(default=96, ge=32, le=200)
    lower_third_size: int = Field(default=60, ge=24, le=200)
    logo_asset_id: Optional[str] = Field(default=None, max_length=64)  # logo image for logo templates
    sticker_asset_id: Optional[str] = Field(default=None, max_length=64)  # sticker image for sticker templates
    end_card_asset_id: Optional[str] = Field(default=None, max_length=64)  # end card image for end_card templates

    @field_validator("primary", "secondary")
    @classmethod
    def _hex(cls, v: str) -> str:
        if not HEX.match(v):
            raise ValueError("expected #RRGGBB")
        return v.upper()


class CropKey(Strict):
    """One point on an animated crop path. `t_ms` is SOURCE time, like Clip.src_in_ms (schema 1.3)."""

    t_ms: int = Field(ge=0)
    focus_x: float = Field(default=0.5, ge=0.0, le=1.0)
    focus_y: float = Field(default=0.5, ge=0.0, le=1.0)


class CropSpec(Strict):
    mode: Literal["fill", "blur_fit"] = "fill"  # fill = crop to frame; blur_fit = whole frame over blurred backdrop
    focus_x: float = Field(default=0.5, ge=0.0, le=1.0)
    focus_y: float = Field(default=0.5, ge=0.0, le=1.0)
    zoom: float = Field(default=1.0, ge=1.0, le=3.0)
    path: list[CropKey] = Field(default_factory=list)  # empty = static framing; otherwise a smoothed subject path


class Transition(Strict):
    kind: Literal["cut", "fade", "dissolve", "wipeleft", "slideup"] = "cut"
    duration_ms: int = Field(default=0, ge=0, le=1500)


class ColorSpec(Strict):
    """Per-shot colour correction plus a look. Exposure is FFmpeg `eq` brightness (-0.5..0.5, 0 = unchanged)."""

    exposure: float = Field(default=0.0, ge=-0.5, le=0.5)
    contrast: float = Field(default=1.0, ge=0.5, le=1.8)
    saturation: float = Field(default=1.0, ge=0.0, le=2.0)
    temperature: float = Field(default=0.0, ge=-1.0, le=1.0)  # > 0 warms (red up, blue down)
    look: Literal["none", "natural", "warm", "clean", "cinematic", "luxury", "moody", "pastel"] = "none"
    intensity: float = Field(default=1.0, ge=0.0, le=1.0)  # look strength (a LUT-intensity analogue)
    lut: Optional[str] = Field(default=None, max_length=500)  # project-relative path to a .cube 3D LUT
    lut_intensity: float = Field(default=1.0, ge=0.0, le=1.0)  # .cube LUT strength


AudioStep = Literal["declick", "dehum", "dehiss", "deverb", "highpass", "eq", "compress", "deess"]
AUDIO_STEPS: tuple[AudioStep, ...] = ("declick", "dehum", "dehiss", "deverb", "highpass", "eq", "compress", "deess")


class Clip(Strict):
    id: str
    asset_id: str
    src_in_ms: int = Field(ge=0)
    src_out_ms: int = Field(gt=0)
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    crop: CropSpec = Field(default_factory=CropSpec)
    color: ColorSpec = Field(default_factory=ColorSpec)
    transition_in: Transition = Field(default_factory=Transition)
    gain_db: float = Field(default=0.0, ge=-30.0, le=12.0)
    role: Literal["hook", "setup", "body", "payoff", "close"] = "body"
    locked: bool = False
    candidate_id: Optional[str] = None
    reason: str = ""
    fx: Literal["none", "clean_voice", "podcast", "radio", "warm", "denoise"] = "none"  # voice effect chain, applied at render
    audio_chain: list[AudioStep] = Field(default_factory=list)  # measured cleanup steps, rendered in a fixed order
    fade_in_ms: int = Field(default=0, ge=0, le=3000)
    fade_out_ms: int = Field(default=0, ge=0, le=3000)
    muted: bool = False

    @model_validator(mode="after")
    def _order(self) -> "Clip":
        if self.src_out_ms <= self.src_in_ms:
            raise ValueError("src_out_ms must be greater than src_in_ms")
        if self.src_out_ms - self.src_in_ms < 200:
            raise ValueError("clip shorter than 200 ms")
        return self

    @property
    def source_ms(self) -> int:
        return self.src_out_ms - self.src_in_ms


class CaptionStyle(Strict):
    enabled: bool = True
    preset: Literal["clean", "pop", "boxed", "minimal"] = "pop"
    font: str = "Arial"
    size: int = Field(default=84, ge=24, le=200)  # px on the output canvas
    position: Literal["bottom", "center", "top"] = "bottom"
    max_words: int = Field(default=4, ge=1, le=10)
    color: str = "#FFFFFF"
    highlight: str = "#FFD400"

    @field_validator("color", "highlight")
    @classmethod
    def _hex(cls, v: str) -> str:
        if not HEX.match(v):
            raise ValueError("expected #RRGGBB")
        return v.upper()


class AudioMix(Strict):
    music_asset_id: Optional[str] = None
    music_gain_db: float = Field(default=-18.0, ge=-48.0, le=0.0)
    music_src_in_ms: int = Field(default=0, ge=0)  # start the bed at this point of the track (skip a quiet intro)
    music_fade_in_ms: int = Field(default=0, ge=0, le=5000)
    ducking: bool = True
    dialogue_gain_db: float = Field(default=0.0, ge=-24.0, le=12.0)
    loudness_lufs: float = Field(default=-14.0, ge=-30.0, le=-8.0)
    fade_out_ms: int = Field(default=800, ge=0, le=5000)


class Overlay(Strict):
    id: str
    kind: Literal["title", "lower_third", "callout", "progress_bar", "logo", "sticker", "end_card"] = "title"
    text: str = Field(max_length=120)
    start_ms: int = Field(ge=0)  # timeline time
    end_ms: int = Field(gt=0)
    position: Literal["top", "center", "bottom"] = "top"
    size: int = Field(default=0, ge=0, le=240)  # px on the output canvas; 0 = the kind's style default
    color: Optional[str] = None  # None = caption colour
    font: Optional[str] = Field(default=None, max_length=40)  # None = the caption/brand font
    animation: Literal["none", "fade", "pop"] = "fade"
    animation_ms: int = Field(default=180, ge=0, le=1500)

    @field_validator("color")
    @classmethod
    def _color(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not HEX.match(v):
            raise ValueError("expected #RRGGBB")
        return None if v is None else v.upper()

    @model_validator(mode="after")
    def _order(self) -> "Overlay":
        if self.end_ms <= self.start_ms:
            raise ValueError("overlay end must be after start")
        return self


class SoundItem(Strict):
    """A sound placed on the timeline (sound effect or extra music). start_ms is TIMELINE time."""

    id: str
    asset_id: str
    kind: Literal["music", "sfx"] = "sfx"
    start_ms: int = Field(default=0, ge=0)
    src_in_ms: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=2000, ge=100, le=3_600_000)
    gain_db: float = Field(default=-6.0, ge=-48.0, le=12.0)
    fade_in_ms: int = Field(default=0, ge=0, le=10_000)
    fade_out_ms: int = Field(default=0, ge=0, le=10_000)
    ducking: bool = False  # lower under speech (music-like items)
    muted: bool = False
    loop: bool = False


class ScopeRef(Strict):
    """Which part of the project an instruction, task or lock applies to. Created by the UI / code, never invented by a model."""

    kind: Literal["whole", "time_range", "clip", "track", "element", "frame_point", "caption_words", "asset"] = "whole"
    start_ms: Optional[int] = Field(default=None, ge=0)  # timeline time
    end_ms: Optional[int] = Field(default=None, gt=0)
    clip_ids: list[str] = Field(default_factory=list)
    track: Optional[str] = None  # any track id (canonical or extra), not just the six canonical ones
    element_type: Optional[Literal["overlay", "sound", "caption", "marker", "adjustment"]] = None
    element_id: Optional[str] = None
    t_ms: Optional[int] = Field(default=None, ge=0)
    x: Optional[float] = Field(default=None, ge=0, le=1)
    y: Optional[float] = Field(default=None, ge=0, le=1)
    word_range: Optional[tuple[int, int]] = None
    asset_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _shape(self) -> "ScopeRef":
        k = self.kind
        if k == "time_range" and (self.start_ms is None or self.end_ms is None or self.end_ms <= self.start_ms):
            raise ValueError("time_range needs start_ms < end_ms")
        if k == "clip" and not self.clip_ids:
            raise ValueError("clip scope needs clip_ids")
        if k == "track" and not self.track:
            raise ValueError("track scope needs a track name")
        if k == "element" and not (self.element_type and self.element_id):
            raise ValueError("element scope needs element_type and element_id")
        return self

    def label(self) -> str:
        if self.kind == "time_range":
            return f"{(self.start_ms or 0) / 1000:.1f}-{(self.end_ms or 0) / 1000:.1f}s"
        if self.kind == "clip":
            return ",".join(self.clip_ids)
        if self.kind == "track":
            return f"track:{self.track}"
        if self.kind == "element":
            return f"{self.element_type}:{self.element_id}"
        return self.kind


class Lock(Strict):
    """'Lock for AI': agents may not change what a lock covers. The user always can."""

    id: str
    scope: ScopeRef
    reason: str = Field(default="", max_length=120)
    created: float = 0.0


class WordFix(Strict):
    """A caption-text correction keyed by the word's source start time (stable across re-cuts, unlike a word index)."""

    asset_id: str
    start_ms: int = Field(ge=0)
    text: str = Field(default="", max_length=60)   # "" hides the word from the captions (used when a correction merges two words into one)


class EditPlan(Strict):
    schema_version: str = SCHEMA_VERSION
    project_id: str
    revision: int = 0
    profile: OutputProfile = Field(default_factory=OutputProfile)
    brief: Brief = Field(default_factory=Brief)
    title: str = ""
    story: list[str] = Field(default_factory=list)  # human-readable beats: "hook: ...", "payoff: ..."
    clips: list[Clip] = Field(default_factory=list)
    captions: CaptionStyle = Field(default_factory=CaptionStyle)
    audio: AudioMix = Field(default_factory=AudioMix)
    overlays: list[Overlay] = Field(default_factory=list)
    sounds: list[SoundItem] = Field(default_factory=list)
    locks: list[Lock] = Field(default_factory=list)
    word_fixes: list[WordFix] = Field(default_factory=list)  # schema 1.2: undoable caption-text corrections
    provenance: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


# ----------------------------------------------------------------------------- edit plan v3 (plan 5.2)
# v3 keeps the global caption defaults and master mix at plan level; placed things live as items on tracks.
# Keyframe times are item-local milliseconds (0 = the item starts playing). Source time stays on the item's
# src_in_ms/src_out_ms, as in v1.7.
Ease = Literal["linear", "ease_in", "ease_out", "ease_in_out", "hold"]


class Keyframe(Strict):
    t_ms: int = Field(ge=0)
    value: float
    ease: Ease = "linear"

    @field_validator("value")
    @classmethod
    def _finite(cls, v: float) -> float:
        if not isfinite(v):
            raise ValueError("keyframe value must be finite")
        return v


def _check_prop(v) -> object:
    if isinstance(v, list):
        if not v:
            raise ValueError("keyframes cannot be empty; use a constant value instead")
        if any(a.t_ms >= b.t_ms for a, b in zip(v, v[1:])):
            raise ValueError("keyframes must be strictly ordered by t_ms")
    elif not isfinite(float(v)):
        raise ValueError("property value must be finite")
    return v


Prop = Annotated[float | list[Keyframe], AfterValidator(_check_prop)]


def _prop_values(v: Prop) -> list[float]:
    return [k.value for k in v] if isinstance(v, list) else [float(v)]


class Transform(Strict):
    """Per-item transform; each property is a constant or keyframes. Position is normalised 0..1 (frame centre)."""

    x: Prop = 0.5
    y: Prop = 0.5
    scale: Prop = 1.0
    rotation: Prop = 0.0
    opacity: Prop = 1.0


class Provenance(Strict):
    """Who made an item and why. 'unknown' is what migrated pre-v3 items get: v1.7 only recorded provenance per revision."""

    actor: Literal["ai", "user", "unknown"] = "unknown"
    agent: Optional[str] = None
    run_id: Optional[str] = None
    rationale: str = Field(default="", max_length=500)
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    user_touched: bool = False


class ClipItem(Clip):
    item_type: Literal["clip"] = "clip"
    transform: Transform = Field(default_factory=Transform)
    volume: Prop = 1.0  # linear gain envelope layered on gain_db (item-local ms); 0 = silent
    speed_curve: Optional[Prop] = None  # constant/keyframed speed multiplier overriding Clip.speed; 0 = freeze frame
    color_keys: dict[str, Prop] = Field(default_factory=dict)  # keyframed grade params (ColorSpec field names)
    provenance: Provenance = Field(default_factory=Provenance)

    @field_validator("volume")
    @classmethod
    def _volume_nonneg(cls, v: Prop) -> Prop:
        if any(x < 0 for x in _prop_values(v)):
            raise ValueError("volume must be >= 0")
        return v

    @field_validator("speed_curve")
    @classmethod
    def _speed_range(cls, v: Optional[Prop]) -> Optional[Prop]:
        if v is not None and any(x < 0 or x > 4.0 for x in _prop_values(v)):
            raise ValueError("speed values must be within 0..4")
        return v

    @field_validator("color_keys")
    @classmethod
    def _colour_keys_known(cls, v: dict[str, Prop]) -> dict[str, Prop]:
        allowed = {"exposure", "contrast", "saturation", "temperature", "intensity"}
        bad = set(v) - allowed
        if bad:
            raise ValueError(f"unknown colour keyframe properties: {sorted(bad)}")
        return v


class CaptionItem(Strict):
    """One caption group on the caption track; `style` overrides the plan's global CaptionStyle when set."""

    item_type: Literal["caption"] = "caption"
    id: str
    text: str = Field(default="", max_length=500)
    start_ms: int = Field(ge=0)  # timeline time
    end_ms: int = Field(gt=0)
    words: list[Word] = Field(default_factory=list)  # optional word timings (emphasis/emoji live on Word)
    style: Optional[CaptionStyle] = None
    provenance: Provenance = Field(default_factory=Provenance)

    @model_validator(mode="after")
    def _order(self) -> "CaptionItem":
        if self.end_ms <= self.start_ms:
            raise ValueError("caption end must be after start")
        return self

    @field_validator("words")
    @classmethod
    def _words_ordered(cls, v: list[Word]) -> list[Word]:
        if any(w.end_ms < w.start_ms for w in v):
            raise ValueError("caption word end must not precede start")
        if any(a.start_ms > b.start_ms for a, b in zip(v, v[1:])):
            raise ValueError("caption words must be ordered by start_ms")
        return v


class GraphicShape(Strict):
    """Vector shape drawn behind a graphic's text/image."""

    kind: Literal["rect", "ellipse", "line", "arrow"] = "rect"
    fill: Optional[str] = None
    stroke: Optional[str] = None
    stroke_width: float = Field(default=0.0, ge=0.0, le=100.0)
    radius: float = Field(default=0.0, ge=0.0, le=1.0)  # corner radius as a share of the short side

    @field_validator("fill", "stroke")
    @classmethod
    def _hex(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not HEX.match(v):
            raise ValueError("expected #RRGGBB")
        return None if v is None else v.upper()


class GraphicItem(Overlay):
    """A title / lower third / template graphic on a graphics track; Overlay.kind stays the legacy kind."""

    item_type: Literal["graphic"] = "graphic"
    template: str = Field(default="", max_length=40)  # template id; empty = Overlay.kind
    image_asset_id: Optional[str] = None
    shape: Optional[GraphicShape] = None
    params: dict[str, Prop] = Field(default_factory=dict)  # keyframed template params (item-local ms)
    animation_ease: Ease = "linear"
    provenance: Provenance = Field(default_factory=Provenance)

    @field_validator("params")
    @classmethod
    def _param_names(cls, v: dict[str, Prop]) -> dict[str, Prop]:
        if any(not k or len(k) > 40 for k in v):
            raise ValueError("graphic parameter names must be 1..40 chars")
        return v


class SoundTrackItem(SoundItem):
    item_type: Literal["sound"] = "sound"
    volume: Prop = 1.0  # linear gain envelope layered on gain_db (item-local ms)
    ducking_depth_db: float = Field(default=-12.0, ge=-48.0, le=0.0)
    ducking_envelope: list[Keyframe] = Field(default_factory=list)  # editable keyframed ducking (0 = no dip, negative dB)
    provenance: Provenance = Field(default_factory=Provenance)

    @field_validator("volume")
    @classmethod
    def _volume_nonneg(cls, v: Prop) -> Prop:
        if any(x < 0 for x in _prop_values(v)):
            raise ValueError("volume must be >= 0")
        return v

    @field_validator("ducking_envelope")
    @classmethod
    def _envelope_valid(cls, v: list[Keyframe]) -> list[Keyframe]:
        if any(a.t_ms >= b.t_ms for a, b in zip(v, v[1:])):
            raise ValueError("ducking envelope keyframes must be strictly ordered by t_ms")
        if any(k.value > 0.0 or k.value < -48.0 for k in v):
            raise ValueError("ducking envelope values must be negative dB within -48..0")
        return v


class CurvePoint(Strict):
    """One control point of a tone curve (input x -> output y, both 0..1)."""

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)


class AdjustmentItem(Strict):
    """An effect or grade applied to everything below it."""

    item_type: Literal["adjustment"] = "adjustment"
    id: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    effect: str = Field(max_length=40)  # "grade" renders today; other effect ids are validated by ops/tools
    params: dict[str, float | int | str | bool] = Field(default_factory=dict)
    keyframes: dict[str, Prop] = Field(default_factory=dict)  # keyframed effect params (item-local ms)
    curves: dict[str, list[CurvePoint]] = Field(default_factory=dict)  # per-channel tone curves
    provenance: Provenance = Field(default_factory=Provenance)

    @field_validator("params")
    @classmethod
    def _params_valid(cls, v: dict[str, float | int | str | bool]) -> dict[str, float | int | str | bool]:
        if any(not k or len(k) > 40 for k in v):
            raise ValueError("adjustment parameter names must be 1..40 chars")
        if any(isinstance(x, float) and not isfinite(x) for x in v.values()):
            raise ValueError("adjustment numeric parameters must be finite")
        return v

    @field_validator("keyframes")
    @classmethod
    def _keyframe_names(cls, v: dict[str, Prop]) -> dict[str, Prop]:
        if any(not k or len(k) > 40 for k in v):
            raise ValueError("adjustment parameter names must be 1..40 chars")
        return v

    @field_validator("curves")
    @classmethod
    def _curves_ordered(cls, v: dict[str, list[CurvePoint]]) -> dict[str, list[CurvePoint]]:
        for name, pts in v.items():
            if not name or len(name) > 40:
                raise ValueError("curve names must be 1..40 chars")
            if not pts:
                raise ValueError("curves cannot be empty")
            if any(a.x >= b.x for a, b in zip(pts, pts[1:])):
                raise ValueError("curve points must be strictly ordered by x")
        return v

    @model_validator(mode="after")
    def _order(self) -> "AdjustmentItem":
        if self.end_ms <= self.start_ms:
            raise ValueError("adjustment end must be after start")
        return self


TrackItem = Annotated[ClipItem | CaptionItem | GraphicItem | SoundTrackItem | AdjustmentItem, Field(discriminator="item_type")]
TrackKind = Literal["video", "audio", "caption", "graphics", "music", "sfx"]
# Canonical track ids are the names locks already use (schema 1.1), so existing track scopes map onto v3 unchanged.
TRACK_KINDS: dict[str, TrackKind] = {"titles": "graphics", "video": "video", "dialogue": "audio", "captions": "caption", "music": "music", "sfx": "sfx"}


class Track(Strict):
    id: str
    kind: TrackKind
    items: list[TrackItem] = Field(default_factory=list)
    locked: bool = False
    muted: bool = False

    @model_validator(mode="after")
    def _items_fit_kind(self) -> "Track":
        allowed = {
            "video": (ClipItem, AdjustmentItem), "graphics": (GraphicItem, AdjustmentItem), "caption": (CaptionItem,),
            "audio": (SoundTrackItem, AdjustmentItem), "music": (SoundTrackItem, AdjustmentItem), "sfx": (SoundTrackItem, AdjustmentItem),
        }[self.kind]
        for it in self.items:
            if not isinstance(it, allowed):
                raise ValueError(f"{it.item_type} item {it.id} does not belong on a {self.kind} track")
        return self


class Marker(Strict):
    """Timeline marker: AI note, beat, review flag or user marker. t_ms is timeline time."""

    id: str
    t_ms: int = Field(ge=0)
    label: str = Field(default="", max_length=200)
    kind: Literal["ai_note", "beat", "review", "user"] = "user"


def _default_tracks() -> list[Track]:
    return [Track(id=tid, kind=kind) for tid, kind in TRACK_KINDS.items()]


class EditPlanV3(Strict):
    """Data model v3 (plan 5.2 / Appendix C): tracks of typed items, markers, keyframes and per-item provenance.

    Default data model (loaded via Project.plan_v3()); the legacy API/ops see the 1.7 compatibility view. See docs/STATUS.md.
    """

    schema_version: str = SCHEMA_VERSION_V3
    project_id: str
    revision: int = 0
    profile: OutputProfile = Field(default_factory=OutputProfile)
    brief: Brief = Field(default_factory=Brief)
    title: str = ""
    story: list[str] = Field(default_factory=list)
    tracks: list[Track] = Field(default_factory=_default_tracks)
    markers: list[Marker] = Field(default_factory=list)
    captions: CaptionStyle = Field(default_factory=CaptionStyle)
    audio: AudioMix = Field(default_factory=AudioMix)
    locks: list[Lock] = Field(default_factory=list)
    word_fixes: list[WordFix] = Field(default_factory=list)
    provenance: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_ids(self) -> "EditPlanV3":
        tids = [t.id for t in self.tracks]
        if len(set(tids)) != len(tids):
            raise ValueError("duplicate track ids")
        ids = [it.id for t in self.tracks for it in t.items] + [m.id for m in self.markers]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate item or marker ids")
        return self


# ----------------------------------------------------------------------------- QC
class QCCheck(Strict):
    name: str
    status: Literal["passed", "warning", "failed"]
    details: str = ""


class QCReport(Strict):
    render_id: str
    status: Literal["passed", "passed_with_warnings", "failed"]
    checks: list[QCCheck] = Field(default_factory=list)
    suggested_repairs: list[str] = Field(default_factory=list)

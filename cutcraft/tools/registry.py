"""Tool registry (plan 6.5). Typed, schema-validated functions in four families. The ToolBelt is the ONLY way an agent reaches them:
a tool not in the agent's manifest, parameters that fail validation, or an asset outside the project are all refused."""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field

from ..core.contracts import ToolManifest
from ..core.ops import OpError, ToolBeltViolation
from ..core.schemas import AudioStep


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass
class Tool:
    manifest: ToolManifest
    model: type[In]
    fn: Callable[..., Any]


TOOLS: dict[str, Tool] = {}


def tool(name: str, family: str, model: type[In], description: str, *, cpu: str = "low", gpu: str = "none", io: str = "low", timeout_s: int = 60, idempotent: bool = True):
    def deco(fn):
        TOOLS[name] = Tool(ToolManifest(name=name, family=family, description=description, input_schema=model.model_json_schema().get("properties", {}),  # type: ignore[arg-type]
                                        cost={"cpu": cpu, "gpu": gpu, "io": io}, timeout_s=timeout_s, idempotent=idempotent), model, fn)
        return fn
    return deco


class ToolBelt:
    def __init__(self, agent_id: str, allowed: list[str], project: Any, ctx_getter: Callable[[], Any] | None = None):
        self.agent_id, self.allowed, self.project, self._ctx = agent_id, set(allowed), project, ctx_getter

    def call(self, name: str, **params: Any) -> Any:
        if name not in self.allowed:
            raise ToolBeltViolation(f"agent '{self.agent_id}' may not use tool '{name}' (belt: {', '.join(sorted(self.allowed)) or 'empty'})")
        t = TOOLS.get(name)
        if t is None:
            raise ToolBeltViolation(f"unknown tool '{name}'")
        try:
            p = t.model.model_validate(params)
        except Exception as e:
            raise ToolBeltViolation(f"tool '{name}': invalid parameters: {str(e)[:200]}")
        aid = getattr(p, "asset_id", None)
        if aid is not None and aid not in {a.asset_id for a in self.project.assets()}:
            raise ToolBeltViolation(f"tool '{name}': asset '{aid}' is not part of this project")
        ctx = self._ctx() if self._ctx else None
        if ctx is not None:
            ctx.check_cancel()
        return t.fn(self.project, p, ctx)


def catalog() -> list[dict]:
    return [t.manifest.model_dump() for t in TOOLS.values()]


# =============================================================================================== tools
class AssetIn(In):
    asset_id: str


class Empty(In):
    pass


class TranscribeIn(In):
    asset_id: str
    force_fallback: bool = False


class StoryIn(In):
    brief: str = Field(default="", max_length=4000)
    target_duration_s: int | None = Field(default=None, ge=5, le=180)
    aspect: str | None = None


class RenderIn(In):
    kind: str = Field(default="preview", pattern="^(preview|final)$")


class RenderRefIn(In):
    render_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


class ShakeIn(In):
    asset_id: str
    start_ms: int = Field(default=0, ge=0)
    end_ms: int = Field(gt=0)


# ---- media
@tool("derive_media", "media", AssetIn, "Proxy (720p), thumbnail and 16 kHz audio for one asset; cached by content.", cpu="high", io="high", timeout_s=900, idempotent=True)
def _derive(project, p: AssetIn, ctx):
    from ..analysis.pipeline import stage_derive

    a, cached = stage_derive(project, project.asset(p.asset_id))
    return {"cached": cached, "proxy": a.proxy_path, "audio": a.audio_path, "thumb": a.thumb_path}


def _ffprobe_streams(path: Path) -> dict:
    from ..media.ffmpeg import ffprobe_json

    return ffprobe_json(path)


@tool("probe_asset", "media", AssetIn, "Technical facts about an asset: variable frame rate, sample rate, codec, display size.", io="low")
def _probe(project, p: AssetIn, ctx):
    a = project.asset(p.asset_id)
    info = _ffprobe_streams(project.resolve(a.relative_path))
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    au = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    vfr = False
    if v:
        def fr(x):
            n, _, d = (x or "0/1").partition("/")
            return int(n or 0) / (int(d or 1) or 1)
        r, avg = fr(v.get("r_frame_rate")), fr(v.get("avg_frame_rate"))
        vfr = bool(r and avg and abs(r - avg) / max(r, avg) > 0.02)
    return {"vfr": vfr, "fps": a.fps, "sample_rate": a.sample_rate, "channels": a.channels, "video_codec": a.video_codec, "audio_codec": a.audio_codec, "width": a.width, "height": a.height,
            "rotation": a.rotation, "has_audio": a.has_audio, "duration_ms": a.duration_ms, "audio_stream_ok": bool(au) == a.has_audio}


@tool("verify_integrity", "media", AssetIn, "Decode the first and last seconds of the source and report errors.", cpu="medium", io="high", timeout_s=120)
def _integrity(project, p: AssetIn, ctx):
    from ..media.ffmpeg import run
    from ..config import get_settings

    a = project.asset(p.asset_id)
    src = str(project.resolve(a.relative_path))
    errs: list[str] = []
    checked = 0.0
    for ss in (0.0, max(0.0, a.duration_ms / 1000 - 4.0)):
        r = run([get_settings().ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-xerror", "-ss", f"{ss:.2f}", "-t", "4", "-i", src, "-f", "null", "-"], timeout=120)
        checked += 4.0
        if r.returncode != 0:
            errs.append((r.stderr.strip().splitlines() or ["decode error"])[-1][:140])
    return {"ok": not errs, "errors": errs, "checked_s": min(checked, a.duration_ms / 1000)}


@tool("analyse_audio", "media", AssetIn, "Silence map, energy track and waveform for one asset.", cpu="medium", timeout_s=300)
def _audio(project, p: AssetIn, ctx):
    from ..analysis.pipeline import stage_audio

    a = project.asset(p.asset_id)
    cached = stage_audio(project, a)
    return {"cached": cached, "silences": len(project.load_silences(a.asset_id))}


class DialogueIn(In):
    asset_id: str
    start_ms: int = Field(default=0, ge=0)
    end_ms: int = Field(default=0, ge=0)
    steps: list[AudioStep] = Field(default_factory=list, max_length=7)
    gain_db: float = Field(default=0.0, ge=-24, le=12)


@tool("measure_dialogue", "analysis", DialogueIn, "Measured dialogue problems (noise floor, hum, hiss, rumble, clicks, speech level), optionally through a cleanup chain.",
      cpu="medium", timeout_s=300)
def _dialogue(project, p: DialogueIn, ctx):
    from ..media.dialogue import measure_range

    stats = measure_range(project, p.asset_id, p.start_ms, p.end_ms, p.steps, p.gain_db)
    return {"has_audio": stats is not None, **(stats or {})}


class SfxIn(In):
    sound: str = Field(min_length=1, max_length=40)


@tool("make_sfx", "media", SfxIn, "Materialise a built-in synthesised sound effect into the project (idempotent).", cpu="light", timeout_s=120)
def _msfx(project, p: SfxIn, ctx):
    from .. import sfx as sfx_lib

    a = sfx_lib.materialise(project, p.sound)
    return {"asset_id": a.asset_id, "filename": a.original_filename, "duration_ms": a.duration_ms}


@tool("detect_beats", "media", AssetIn, "Beat grid (BPM + beat times) for a music asset, cached.", cpu="medium", timeout_s=300)
def _beats(project, p: AssetIn, ctx):
    from ..analysis.pipeline import stage_beats

    bpm, cached = stage_beats(project, project.asset(p.asset_id))
    g = project.load_beats(p.asset_id)
    return {"cached": cached, "bpm": bpm, "beats": len(g.beats_ms) if g else 0, "provider": g.provider if g else "none"}


@tool("detect_scenes", "media", AssetIn, "Shot boundaries and keyframes for one asset.", cpu="high", timeout_s=600)
def _scenes(project, p: AssetIn, ctx):
    from ..analysis.pipeline import stage_scenes

    a = project.asset(p.asset_id)
    cached = stage_scenes(project, a)
    return {"cached": cached, "scenes": len([s for s in project.load_scenes() if s.asset_id == a.asset_id])}


@tool("detect_faces", "media", AssetIn, "Face/subject tracks for one asset (YuNet when configured, else a motion-centroid fallback).", cpu="high", timeout_s=900)
def _faces(project, p: AssetIn, ctx):
    from ..analysis.pipeline import stage_faces

    a = project.asset(p.asset_id)
    provider, cached = stage_faces(project, a)
    return {"cached": cached, "provider": provider, "tracks": len(project.load_faces(a.asset_id)[1])}


@tool("measure_shots", "media", AssetIn, "Per-shot label (close_up/medium/wide/b_roll) and quality scores (sharpness, exposure, motion, noise), cached.", cpu="medium", timeout_s=600, idempotent=True)
def _shots(project, p: AssetIn, ctx):
    from ..analysis.pipeline import stage_shots

    a = project.asset(p.asset_id)
    provider, cached = stage_shots(project, a)
    return {"cached": cached, "provider": provider, "shots": len(project.load_shots(a.asset_id)[1])}


@tool("measure_colour", "media", AssetIn, "Per-shot colour means (sRGB, luma, saturation) and a skin sample when a face detector ran; cached.", cpu="medium", timeout_s=600, idempotent=True)
def _colour(project, p: AssetIn, ctx):
    from ..analysis.pipeline import stage_colour

    a = project.asset(p.asset_id)
    provider, cached = stage_colour(project, a)
    return {"cached": cached, "provider": provider, "shots": len(project.load_colour(a.asset_id)[1])}


# ---- model
@tool("transcribe", "model", TranscribeIn, "Word-timed transcript (faster-whisper, imported sidecar, or placeholder fallback).", cpu="high", gpu="optional", timeout_s=3600, idempotent=True)
def _asr(project, p: TranscribeIn, ctx):
    from ..analysis.pipeline import stage_asr
    from ..asr.base import get_asr
    from ..asr.mock import SidecarASR
    from ..config import get_settings

    a = project.asset(p.asset_id)
    asr = SidecarASR() if p.force_fallback else get_asr(get_settings())
    cached = stage_asr(project, a, asr, force=False)
    t = project.load_transcript(a.asset_id)
    return {"cached": cached, "provider": asr.name, "model": t.model if t else None, "words": len(t.words) if t else 0, "placeholder": bool(t and t.is_placeholder)}


@tool("diarize", "model", AssetIn, "Speaker turns and per-word speaker labels for an asset, measured from the audio and cached.", cpu="medium", timeout_s=300, idempotent=True)
def _diarize(project, p: AssetIn, ctx):
    from ..analysis.pipeline import stage_diar

    a = project.asset(p.asset_id)
    provider, cached = stage_diar(project, a)
    d = project.load_diarisation(a.asset_id)
    return {"cached": cached, "provider": provider, "speakers": d.speakers if d else [], "turns": len(d.turns) if d else 0}


@tool("plan_story", "model", StoryIn, "Rank candidate moments against the brief and choose the story (model picks ids only; code does all timing).", cpu="low", timeout_s=600)
def _story(project, p: StoryIn, ctx):
    from ..brain.planner import plan_story
    from ..brain.providers.base import get_provider
    from ..config import get_settings

    provider = ctx.provider if ctx is not None and ctx.provider is not None else get_provider(get_settings())
    sp = plan_story(project, p.brief, provider, target_duration_s=p.target_duration_s, aspect=p.aspect,
                    progress=(lambda st, fr, msg: ctx.progress(st, fr, msg)) if ctx is not None else None)
    return {"brief": sp.brief.model_dump(), "clips": [c.model_dump() for c in sp.clips], "title": sp.title, "story": sp.story, "provenance": sp.provenance, "candidate_count": len(sp.candidates)}


# ---- analysis readers
@tool("get_transcript", "analysis", AssetIn, "Read the transcript of an asset.")
def _gt(project, p: AssetIn, ctx):
    t = project.load_transcript(p.asset_id)
    return t.model_dump() if t else None


@tool("get_silences", "analysis", AssetIn, "Read the silence map of an asset.")
def _gs(project, p: AssetIn, ctx):
    return [s.model_dump() for s in project.load_silences(p.asset_id)]


@tool("get_scenes", "analysis", Empty, "Read the scene index of the project.")
def _gsc(project, p: Empty, ctx):
    return [s.model_dump() for s in project.load_scenes()]


@tool("get_faces", "analysis", AssetIn, "Read the subject/face tracks of an asset (provider + tracks).")
def _gf(project, p: AssetIn, ctx):
    provider, tracks = project.load_faces(p.asset_id)
    return {"provider": provider, "tracks": [t.model_dump() for t in tracks]}


@tool("get_shots", "analysis", AssetIn, "Read the shot labels and quality scores of an asset (provider + shots).")
def _gsh(project, p: AssetIn, ctx):
    provider, shots = project.load_shots(p.asset_id)
    return {"provider": provider, "shots": [s.model_dump() for s in shots]}


@tool("get_colour", "analysis", AssetIn, "Read the measured per-shot colour of an asset (provider + shots).")
def _gcol(project, p: AssetIn, ctx):
    provider, shots = project.load_colour(p.asset_id)
    return {"provider": provider, "shots": [s.model_dump() for s in shots]}


@tool("get_brand", "analysis", Empty, "Read the project's brand kit (name, font, colours, title/lower-third sizes) for graphics.")
def _gbrand(project, p: Empty, ctx):
    return project.brand().model_dump()


@tool("get_beat_grid", "analysis", AssetIn, "Read the beat grid of an asset (BPM, beat times, provider).")
def _gb(project, p: AssetIn, ctx):
    g = project.load_beats(p.asset_id)
    return g.model_dump() if g else None


@tool("get_speakers", "analysis", AssetIn, "Read the speaker turns of an asset (provider, speakers, turns).")
def _gsp(project, p: AssetIn, ctx):
    d = project.load_diarisation(p.asset_id)
    return d.model_dump() if d else None


@tool("sync_cameras", "analysis", Empty, "Align multi-camera footage by its audio; returns groups with each camera's offset from the reference clock.", cpu="high", timeout_s=600, idempotent=True)
def _sync(project, p: Empty, ctx):
    from ..analysis.pipeline import stage_multicam

    return {"groups": [g.model_dump() for g in stage_multicam(project)]}


@tool("get_multicam", "analysis", Empty, "Read the measured multi-camera groups and audio offsets.")
def _gmc(project, p: Empty, ctx):
    return {"groups": [g.model_dump() for g in project.load_multicam()]}


@tool("estimate_shake", "analysis", ShakeIn, "Shake/handheld score for a source range, from the measured shot motion (0 = still).", timeout_s=120)
def _shake(project, p: ShakeIn, ctx):
    provider, shots = project.load_shots(p.asset_id)
    hits = [(s, min(s.end_ms, p.end_ms) - max(s.start_ms, p.start_ms)) for s in shots if min(s.end_ms, p.end_ms) > max(s.start_ms, p.start_ms)]
    if not hits:
        return {"shake": 0.0, "source": provider if shots else "none", "shots": 0}
    return {"shake": round(max(s.motion for s, _ms in hits), 4), "source": provider, "shots": len(hits)}


@tool("list_candidates", "analysis", Empty, "Read the ranked candidate moments.")
def _lc(project, p: Empty, ctx):
    return [c.model_dump() for c in project.load_candidates()]


# ---- render / QA media tools
@tool("render_video", "media", RenderIn, "Render the current plan to MP4 (preview = half-size proxy render, final = full quality).", cpu="high", io="high", timeout_s=3600, idempotent=False)
def _render(project, p: RenderIn, ctx):
    from ..render.ffmpeg_renderer import render

    plan = project.plan()
    if plan is None or not plan.clips:
        raise OpError("there is nothing to render yet")
    return render(project, plan, p.kind, (lambda f: ctx.progress("render", f * 0.95, f"encoding {p.kind}")) if ctx else None, cancel=ctx.cancel if ctx else None)


@tool("probe_output", "media", RenderRefIn, "ffprobe the rendered file: size, codecs, stream durations.", io="low")
def _po(project, p: RenderRefIn, ctx):
    from ..media.ffmpeg import ffprobe_json

    man = _manifest(project, p.render_id)
    info = ffprobe_json(project.resolve(man["path"]))
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), {})
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), {})
    rate = (v.get("avg_frame_rate") or "0/1").split("/")
    return {"width": v.get("width"), "height": v.get("height"), "fps": (int(rate[0]) / int(rate[1])) if len(rate) == 2 and int(rate[1]) else 0, "vcodec": v.get("codec_name"), "acodec": a.get("codec_name"),
            "duration_ms": float(info["format"]["duration"]) * 1000, "v_duration_ms": float(v.get("duration") or info["format"]["duration"]) * 1000, "a_duration_ms": float(a.get("duration") or info["format"]["duration"]) * 1000}


@tool("decode_check", "media", RenderRefIn, "Decode the whole rendered file and report any error (playback_complete).", cpu="medium", io="high", timeout_s=600)
def _dc(project, p: RenderRefIn, ctx):
    from ..media.ffmpeg import run
    from ..config import get_settings

    man = _manifest(project, p.render_id)
    r = run([get_settings().ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-xerror", "-i", str(project.resolve(man["path"])), "-f", "null", "-"], timeout=600)
    return {"ok": r.returncode == 0, "error": (r.stderr.strip().splitlines() or [""])[-1][:160]}


@tool("run_technical_qc", "media", RenderRefIn, "Objective QC of a render (black/frozen frames, audio holes, peaks, duration, profile, captions, word cuts).", cpu="medium", io="high", timeout_s=900)
def _qc(project, p: RenderRefIn, ctx):
    from ..qc.checks import run_qc

    plan = project.plan()
    return run_qc(project, plan, _manifest(project, p.render_id)).model_dump()


class QASuiteIn(In):
    render_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    baseline_revision: int | None = Field(default=None, ge=0)
    scope_clip_ids: list[str] = Field(default_factory=list)
    whole: bool = True
    change_types: list[str] = Field(default_factory=list)
    cycle: int = Field(default=0, ge=0, le=5)


@tool("run_qa_suite", "media", QASuiteIn, "Full QA: technical QC + every requirement in the ledger + regression guard against the previous version. Returns the report with a computed verdict and repair suggestions.", cpu="medium", io="high", timeout_s=1200)
def _qa_suite(project, p: QASuiteIn, ctx):
    from ..intent.ledger import load_ledger
    from ..qa.suite import build_baseline, run_qa

    plan = project.plan()
    base = build_baseline(project, p.baseline_revision, p.scope_clip_ids, p.whole, p.change_types)
    return run_qa(project, plan, _manifest(project, p.render_id), load_ledger(project), base, p.cycle).model_dump()


def _manifest(project, render_id: str) -> dict:
    for m in project.renders():
        if m["render_id"] == render_id:
            return m
    raise OpError(f"unknown render {render_id}")

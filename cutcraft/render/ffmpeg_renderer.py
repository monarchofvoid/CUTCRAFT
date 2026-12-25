"""EditPlan -> one FFmpeg filtergraph -> MP4. The plan is validated data; arguments are built as a list (no shell, no LLM text)."""
from __future__ import annotations

import time
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from typing import Callable

from ..core.schemas import AdjustmentItem, Clip, ClipItem, ColorSpec, EditPlan, EditPlanV3, MediaAsset, SoundTrackItem, Transform, Transition
from ..core.store import Project, atomic_write_json, new_id, sha256_file
from ..core.timebase import Placed, clip_length_ms, crop_window, layout, layout_v3, plan_duration_ms, prop_value
from ..media.colour import effective
from ..media.dialogue import chain_filter
from ..media.ffmpeg import detect_hw_encoder, ffmpeg, ffmpeg_with_progress
from ..media.loudness import parse_loudnorm_json
from ..media.hdr import SDR_TAGS, tone_map_filter
from .captions_ass import build_ass, build_ass_v3


@dataclass
class Spec:
    kind: str  # preview | final
    use_proxy: bool
    scale: float
    preset: str
    crf: int


FX = {  # voice chains; each is a plain FFmpeg audio filter string
    "clean_voice": "highpass=f=90,acompressor=threshold=0.125:ratio=3:attack=8:release=120,equalizer=f=3500:t=q:w=1.2:g=2.5",
    "podcast": "highpass=f=70,equalizer=f=120:t=q:w=1:g=2,equalizer=f=4500:t=q:w=1.5:g=2,acompressor=threshold=0.1:ratio=4:attack=5:release=100:makeup=2",
    "radio": "highpass=f=400,lowpass=f=3400,acompressor=threshold=0.1:ratio=6",
    "warm": "equalizer=f=200:t=q:w=1:g=3,equalizer=f=6000:t=q:w=1:g=-2",
    "denoise": "highpass=f=70,afftdn=nr=12:nf=-30",
}

SPECS = {
    "preview": Spec("preview", True, 0.5, "ultrafast", 29),
    "final": Spec("final", False, 1.0, "veryfast", 19),
    # Platform export presets
    "shorts": Spec("shorts", False, 1.0, "slow", 18),   # 9:16 vertical, high quality
    "reels": Spec("reels", False, 1.0, "slow", 18),     # 9:16 vertical
    "tiktok": Spec("tiktok", False, 1.0, "slow", 18),   # 9:16 vertical
    "long_form": Spec("long_form", False, 1.0, "slow", 17),  # 16:9 horizontal, high quality
}


def plan_hash(plan: EditPlan | EditPlanV3) -> str:
    """Hash of everything that affects the pixels/audio (not revision, warnings, provenance)."""
    import hashlib, json

    if isinstance(plan, EditPlanV3):
        d = plan.model_dump(exclude={"revision", "warnings", "provenance", "story", "locks", "title", "markers"})
        for t in d.get("tracks", []):
            t.pop("locked", None)
            for item in t.get("items", []):
                for k in ("id", "candidate_id", "reason", "role", "locked", "provenance"):
                    item.pop(k, None)
        return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:16]
    d = plan.model_dump(exclude={"revision", "warnings", "provenance", "story", "locks", "title"})
    for key in ("clips", "sounds", "overlays"):  # ids are bookkeeping: they never change a single pixel or sample
        for item in d.get(key, []):
            item.pop("id", None)
            item.pop("candidate_id", None)
            item.pop("reason", None)
            item.pop("role", None)
            item.pop("locked", None)
    return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:16]


_FFV: str | None = None


def ffmpeg_version() -> str:
    global _FFV
    if _FFV is None:
        from ..media.ffmpeg import run
        from ..config import get_settings

        r = run([get_settings().ffmpeg, "-version"])
        _FFV = (r.stdout.splitlines()[0] if r.returncode == 0 and r.stdout else "unknown")[:80]
    return _FFV


def _even(v: float) -> int:
    return max(2, int(v) // 2 * 2)


def colour_filters(color, lut_file: str | None = None) -> str:
    """FFmpeg filters for a clip's grade (empty when the clip is ungraded, so old plans render byte-for-byte as before).

    A `.cube` 3D LUT (resolved via `lut_file`) is applied with FFmpeg `lut3d` after the eq/colorbalance chain.
    """
    b, c, s, t = effective(color)
    out = []
    if abs(t) > 1e-4:
        out.append(f"colorbalance=rm={0.12 * t:.3f}:bm={-0.12 * t:.3f}")
    if abs(b) > 1e-4 or abs(c - 1) > 1e-4 or abs(s - 1) > 1e-4:
        out.append(f"eq=brightness={b:.3f}:contrast={c:.3f}:saturation={s:.3f}")
    if lut_file:
        out.append(f"lut3d=file={lut_file}")
    return ",".join(out)


def _colour_filters(c: ClipItem, project=None) -> list[str]:
    """Grade filters for a clip, honouring keyframed `color_keys`.

    Returns one filter string per timeline segment, each wrapped in `enable=between(t,...)`, so keyframed
    exposure/contrast/saturation/temperature/intensity replace the constant `color` grade during their window.
    When no `color_keys` are set, returns the single constant grade (or []), preserving legacy byte-for-byte output.
    Intensity is applied through `effective()` with the clip's constant look; keyframed intensity varies the look
    blend per segment. shortcut: `look` is constant within a clip; per-keyframe look changes are not rendered.
    """
    color_keys = getattr(c, "color_keys", {})
    has_keys = any(isinstance(v, list) and v for v in color_keys.values())
    lut_file = None
    if c.color.lut and project is not None:
        lut_file = str(project.resolve(c.color.lut))
    if not has_keys:
        base = colour_filters(c.color, lut_file)
        return [base] if base else []

    def expr(prop: str, default: float) -> str:
        return _fesc(_prop_expr(color_keys.get(prop, default), "t"))

    b = expr("exposure", c.color.exposure)
    contrast = expr("contrast", c.color.contrast)
    saturation = expr("saturation", c.color.saturation)
    temperature = expr("temperature", c.color.temperature)
    eq = f"eq=brightness={b}:contrast={contrast}:saturation={saturation}:eval=frame"
    bal = f"colorbalance=rm=({temperature})*0.12:bm=({temperature})*-0.12"
    lut = f",lut3d=file={lut_file}" if lut_file else ""
    return [f"{bal},{eq}{lut}"]


def _focus_expr(clip: Clip, axis: str) -> str:
    """Piecewise-linear focus path as an FFmpeg expression in OUTPUT time (crop runs after setpts)."""
    keys = [k for k in clip.crop.path if clip.src_in_ms - 1 <= k.t_ms <= clip.src_out_ms + 1]
    pts = [(max(0.0, (k.t_ms - clip.src_in_ms) / 1000 / clip.speed), getattr(k, f"focus_{axis}")) for k in keys]
    if not pts:
        pts = [(0.0, getattr(clip.crop, f"focus_{axis}"))]
    if pts[0][0] > 0:
        pts.insert(0, (0.0, pts[0][1]))
    expr = f"{pts[-1][1]:.4f}"
    for (t0, v0), (t1, v1) in reversed(list(zip(pts, pts[1:]))):
        seg = f"{v0:.4f}+({v1 - v0:.4f})*(t-{t0:.3f})/{max(0.001, t1 - t0):.3f}"
        expr = f"if(lt(t,{t1:.3f}),{seg},{expr})"
    return expr


def crop_box(iw: int, ih: int, aspect: float, clip: Clip) -> tuple[int, int, int, int]:
    """Largest window of the target aspect inside the frame, optionally zoomed, centred on the focus point (clamped)."""
    cw, ch = crop_window(iw, ih, aspect, clip.crop.zoom)
    cx = int(max(0, min(iw - cw, clip.crop.focus_x * iw - cw / 2)))
    cy = int(max(0, min(ih - ch, clip.crop.focus_y * ih - ch / 2)))
    return cw, ch, cx // 2 * 2, cy // 2 * 2


def _p_clip(p) -> Clip:
    return p.clip if hasattr(p, "clip") else p.item


def _clip_io(project: Project, assets: dict[str, MediaAsset], c: Clip, spec: Spec, out_w: int, out_h: int,
             fps: int, ar: int, inputs: list[str], chains: list[str], k: int, vout: str,
             audio_only: bool = False) -> int:
    """Append one clip's input args and per-clip picture/sound chains (labels [vout] and [a{k}]).
    Returns the number of FFmpeg inputs added (1 normally, 2 when A/V offset correction adds
    a dedicated audio input). Callers must update their input counter by this amount.
    shortcut: if an offset-corrected clip is followed by more clips, subsequent input indices
    assume one input per clip; upgrade by threading a running input counter through callers."""
    a = assets[c.asset_id]
    use_proxy = bool(spec.use_proxy and a.proxy_path)
    rel = a.proxy_path if use_proxy else a.relative_path
    iw, ih = (a.proxy_width, a.proxy_height) if use_proxy else (a.width, a.height)
    tm = tone_map_filter(a, use_proxy=use_proxy)
    tm = f"{tm}," if tm else ""
    # Video is the reference clock. A/V start offset (audio_start - video_start) is corrected on the
    # audio side: pull audio from stream-time src_in_ms - offset so it lines up with video at wall time.
    # (R3.1 intake completion: offset was measured + warned but never corrected in export timing.)
    inputs += ["-ss", f"{c.src_in_ms / 1000:.3f}", "-t", f"{c.source_ms / 1000:.3f}", "-i", str(project.resolve(rel))]
    # Speed (ClipItem.speed_curve) is stored in the plan; per-segment speed rendering
    # is applied via _split_clips_for_speed_curve + _clip_io below.
    speed = c.speed
    if not audio_only:
        aspect = out_w / out_h
        sp = f"{speed:.4f}"
        gf = "".join(f",{g}" for g in _colour_filters(c, project))
        if c.crop.mode == "blur_fit":
            chains.append(
                f"[{k}:v]{tm}setpts=PTS/{sp}{gf},split[bg{k}][fg{k}];"
                f"[bg{k}]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h},boxblur=30:4,setsar=1[bb{k}];"
                f"[fg{k}]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease,setsar=1[ff{k}];"
                f"[bb{k}][ff{k}]overlay=(W-w)/2:(H-h)/2,fps={fps},format=yuv420p[{vout}]")
        else:
            cw, ch, cx, cy = crop_box(iw, ih, aspect, c)
            scale = f"scale={out_w}:{out_h}:flags=bicubic,setsar=1,fps={fps},format=yuv420p[{vout}]"
            if c.crop.path:
                fx = _focus_expr(c, "x").replace(",", r"\,")
                fy = _focus_expr(c, "y").replace(",", r"\,")
                x = f"max(0\\,min({iw - cw}\\,({fx})*{iw}-{cw}/2))"
                y = f"max(0\\,min({ih - ch}\\,({fy})*{ih}-{ch}/2))"
                chains.append(f"[{k}:v]{tm}setpts=PTS/{sp}{gf},crop={cw}:{ch}:{x}:{y},{scale}")
            else:
                chains.append(f"[{k}:v]{tm}setpts=PTS/{sp}{gf},crop={cw}:{ch}:{cx}:{cy},{scale}")
    L = clip_length_ms(c) / 1000
    fi, fo = max(12, c.fade_in_ms) / 1000, max(12, c.fade_out_ms) / 1000
    fade = f"afade=t=in:d={min(fi, L):.3f},afade=t=out:st={max(0.0, L - fo):.3f}:d={min(fo, L):.3f}"
    gain = f",volume={c.gain_db}dB" if c.gain_db else ""
    fx = f",{FX[c.fx]}" if c.fx != "none" else ""
    chain = chain_filter(c.audio_chain)
    fx += f",{chain}" if chain else ""
    mute = ",volume=0" if c.muted else ""
    n_in = 1  # one input added above (video+audio share the same -i)
    if a.has_audio:
        offset_ms = int(a.av_offset_ms or 0)
        if isinstance(c, ClipItem) and isinstance(c.speed_curve, list) and len(c.speed_curve) >= 1:
            # Variable speed: retime audio without pitch change via asetpts + aresample.
            audio_expr = f"PTS/{speed:.4f}"
            audio_in_idx = k + 1 if offset_ms != 0 else k
        else:
            tempo = f",atempo={speed:.4f}" if abs(speed - 1) > 1e-3 else ""
            audio_in_idx = k
        if offset_ms != 0:
            audio_ss = max(0, c.src_in_ms - offset_ms)
            inputs += ["-ss", f"{audio_ss / 1000:.3f}", "-t", f"{c.source_ms / 1000:.3f}", "-i", str(project.resolve(rel))]
            n_in = 2
        if isinstance(c, ClipItem) and isinstance(c.speed_curve, list) and len(c.speed_curve) >= 1:
            chains.append(f"[{audio_in_idx}:a]asetpts={audio_expr},aresample={ar},aformat=channel_layouts=stereo{fx}{gain}{mute},{fade}[a{k}]")
        else:
            chains.append(f"[{audio_in_idx}:a]asetpts=PTS-STARTPTS{tempo},aresample={ar},aformat=channel_layouts=stereo{fx}{gain}{mute},{fade}[a{k}]")
    else:
        chains.append(f"anullsrc=r={ar}:cl=stereo,atrim=duration={L:.3f},asetpts=PTS-STARTPTS[a{k}]")
    return n_in


def _join_sequence(chains: list[str], placed: list, fps: int, vlabels: list[str], alabels: list[str], tag: str = "",
                   vfmt: str = "format=yuv420p", audio_only: bool = False) -> tuple[str, str, int]:
    acc_v, acc_a = ("" if audio_only else vlabels[0]), alabels[0]
    acc_len = clip_length_ms(_p_clip(placed[0]))
    for idx in range(1, len(placed)):
        p = placed[idx]
        ov = p.overlap_ms
        nv, na = f"vx{tag}{idx}", f"ax{tag}{idx}"
        if ov == 0:
            if audio_only:
                chains.append(f"[{acc_a}][{alabels[idx]}]concat=n=2:v=0:a=1[{na}]")
            else:
                chains.append(f"[{acc_v}][{acc_a}][{vlabels[idx]}][{alabels[idx]}]concat=n=2:v=1:a=1[{nv}c][{na}]")
                chains.append(f"[{nv}c]fps={fps},{vfmt}[{nv}]")
            acc_len += clip_length_ms(_p_clip(p))
        else:
            kind = _p_clip(p).transition_in.kind
            if not audio_only:
                chains.append(f"[{acc_v}][{vlabels[idx]}]xfade=transition={kind}:duration={ov / 1000:.3f}:offset={(acc_len - ov) / 1000:.3f},fps={fps},{vfmt}[{nv}]")
            chains.append(f"[{acc_a}][{alabels[idx]}]acrossfade=d={ov / 1000:.3f}[{na}]")
            acc_len += clip_length_ms(_p_clip(p)) - ov
        acc_v, acc_a = nv, na
    return acc_v, acc_a, acc_len


def _prop_expr(prop, tvar: str = "t") -> str:
    """FFmpeg expression in filter time `tvar` (seconds) for a constant or keyframed transform property."""
    if not isinstance(prop, list):
        return f"{float(prop):.6f}"
    keys = sorted(prop, key=lambda k: k.t_ms)

    def seg(a, b) -> str:
        if a.ease == "hold":
            return f"{a.value:.6f}"
        r = f"(({tvar}-{a.t_ms / 1000:.3f})/{max(1, b.t_ms - a.t_ms) / 1000:.3f})"
        if a.ease == "ease_in":
            e = f"({r})*({r})"
        elif a.ease == "ease_out":
            e = f"1-(1-({r}))*(1-({r}))"
        elif a.ease == "ease_in_out":
            e = f"({r})*({r})*(3-2*({r}))"
        else:
            e = r
        return f"{a.value:.6f}+({b.value - a.value:.6f})*({e})"

    expr = f"{keys[-1].value:.6f}"
    for a, b in reversed(list(zip(keys, keys[1:]))):
        expr = f"if(lt({tvar},{b.t_ms / 1000:.3f}),{seg(a, b)},{expr})"
    return f"if(lt({tvar},{keys[0].t_ms / 1000:.3f}),{keys[0].value:.6f},{expr})"


def _fesc(expr: str) -> str:
    return expr.replace(",", r"\,")


def _transform_layer(chains: list[str], src: str, out: str, tr: Transform, out_w: int, out_h: int, fps: int,
                     dur_s: float, transparent: bool) -> None:
    """Scale/rotate/position/opacity one full-canvas clip frame; x/y are normalised canvas positions, rotation in degrees."""
    sc, rot, op = _prop_expr(tr.scale), _prop_expr(tr.rotation), _prop_expr(tr.opacity)
    filters = [f"[{src}]format=rgba",
               f"scale=eval=frame:w={_fesc(f'max(2,round({out_w}*({sc})))')}:h={_fesc(f'max(2,round({out_h}*({sc})))')}"]
    if isinstance(tr.rotation, list) or abs(tr.rotation) > 1e-9:
        box = _fesc("ceil(hypot(iw,ih))")
        filters.append(f"rotate=a={_fesc(f'({rot})*PI/180')}:ow={box}:oh={box}:c=black@0")
    if isinstance(tr.opacity, list):
        op = _prop_expr(tr.opacity, "T")
        filters.append("geq=r=" + _fesc("r(X,Y)") + ":g=" + _fesc("g(X,Y)") + ":b=" + _fesc("b(X,Y)")
                       + ":a=" + _fesc(f"alpha(X,Y)*clip({op},0,1)"))
    elif abs(float(tr.opacity) - 1.0) > 1e-9:
        filters.append(f"colorchannelmixer=aa={float(tr.opacity):.4f}")
    chains.append(",".join(filters) + f"[trl{out}]")
    bg = "black@0" if transparent else "black"
    chains.append(f"color=c={bg}:s={out_w}x{out_h}:r={fps}:d={dur_s:.3f},format=rgba[bg{out}]")
    x = _fesc(f"W*({_prop_expr(tr.x)})-w/2")
    y = _fesc(f"H*({_prop_expr(tr.y)})-h/2")
    post = "format=rgba" if transparent else "format=yuv420p"
    chains.append(f"[bg{out}][trl{out}]overlay=x={x}:y={y}:shortest=1,{post}[{out}]")


def _adjustment_filters(a: AdjustmentItem) -> str:
    if a.effect != "grade":
        raise ValueError(f"unsupported adjustment effect {a.effect!r} in renderer (only 'grade' is rendered)")
    p = a.params
    b, c = float(p.get("exposure", p.get("brightness", 0.0))), float(p.get("contrast", 1.0))
    s, t = float(p.get("saturation", 1.0)), float(p.get("temperature", 0.0))
    parts = []
    if abs(t) > 1e-4:
        parts.append(f"colorbalance=rm={0.12 * t:.3f}:bm={-0.12 * t:.3f}")
    if abs(b) > 1e-4 or abs(c - 1) > 1e-4 or abs(s - 1) > 1e-4:
        parts.append(f"eq=brightness={b:.3f}:contrast={c:.3f}:saturation={s:.3f}")
    if not parts:
        return ""
    en = _fesc(f"between(t,{a.start_ms / 1000:.3f},{a.end_ms / 1000:.3f})")
    return ",".join(f"{x}:enable={en}" for x in parts)


LOUDNESS_TP = -1.5
LOUDNESS_LRA = 11
LIMITER = "alimiter=limit=0.891:level=false"  # brickwall after loudnorm: -1 dBFS sample-peak ceiling


def _loudnorm_chain(loudness_lufs: float, ar: int, mode: str = "fallback", measured: dict | None = None) -> str:
    """Final audio stage. `measure` = loudnorm print_format=json first pass; `two_pass` = linear normalisation from
    the measured values plus the limiter; `silent` = skip loudnorm (it emits NaN on pure silence); `fallback` =
    single-pass dynamic loudnorm."""
    base = f"I={loudness_lufs}:TP={LOUDNESS_TP}:LRA={LOUDNESS_LRA}"
    if mode == "measure":
        return f"loudnorm={base}:print_format=json"
    if mode == "silent":
        return f"aresample={ar}"
    if mode == "two_pass" and measured:
        m = (f"measured_I={measured['input_i']}:measured_TP={measured['input_tp']}:measured_LRA={measured['input_lra']}"
             f":measured_thresh={measured['input_thresh']}:offset={measured['target_offset']}:linear=true")
        return f"loudnorm={base}:{m},{LIMITER},aresample={ar}"
    return f"loudnorm={base},{LIMITER},aresample={ar}"


def _mix_audio(project: Project, au, sound_items: list, inputs: list[str], chains: list[str], acc_a: str, n_in: int,
               total_ms: int, ar: int, dialogue_ms: int, extra_free: list[str] | None = None,
               loudnorm: str = "fallback", measured: dict | None = None) -> None:
    tot_s = total_ms / 1000
    pad = f",apad=whole_dur={tot_s:.3f}" if total_ms > dialogue_ms else ""
    chains.append(f"[{acc_a}]volume={au.dialogue_gain_db}dB{pad}[dlg]")
    duck: list[str] = []  # music-like sources that should dip under speech
    free: list[str] = list(extra_free or [])  # sources that always play at full level (sound effects, overlay audio)
    music = next((a for a in project.assets() if a.asset_id == au.music_asset_id), None)
    if music:
        if au.music_src_in_ms:
            inputs += ["-ss", f"{au.music_src_in_ms / 1000:.3f}"]
        inputs += ["-stream_loop", "-1", "-i", str(project.resolve(music.relative_path))]
        fi = min(au.music_fade_in_ms, int(total_ms * 0.5)) / 1000
        fo = min(au.fade_out_ms, int(total_ms * 0.5)) / 1000
        fade_in = f",afade=t=in:d={fi:.3f}" if fi > 0 else ""
        chains.append(f"[{n_in}:a]aresample={ar},aformat=channel_layouts=stereo,atrim=0:{tot_s:.3f},asetpts=PTS-STARTPTS,volume={au.music_gain_db}dB{fade_in},afade=t=out:st={max(0.0, tot_s - fo):.3f}:d={fo:.3f}[bed]")
        (duck if au.ducking else free).append("bed")
        n_in += 1
    sound_assets = {a.asset_id: a for a in project.assets()}
    for j, x in enumerate(sound_items):
        a = sound_assets.get(x.asset_id)
        if a is None or x.muted or x.start_ms >= total_ms:
            continue
        if x.loop:
            inputs += ["-stream_loop", "-1"]
        inputs += ["-i", str(project.resolve(a.relative_path))]
        d = x.duration_ms / 1000
        fi_, fo_ = min(x.fade_in_ms / 1000, d), min(x.fade_out_ms / 1000, d)
        f = ""
        if fi_ > 0:
            f += f",afade=t=in:d={fi_:.3f}"
        f += f",afade=t=out:st={max(0.0, d - max(fo_, 0.01)):.3f}:d={max(fo_, 0.01):.3f}"
        lab = f"snd{j}"
        chains.append(f"[{n_in}:a]atrim=start={x.src_in_ms / 1000:.3f}:duration={d:.3f},asetpts=PTS-STARTPTS,aresample={ar},aformat=channel_layouts=stereo,volume={x.gain_db}dB{f},adelay={x.start_ms}|{x.start_ms}[{lab}]")
        (duck if (x.ducking and x.kind == "music") else free).append(lab)
        n_in += 1
    srcs = ["dlg"]
    if duck:
        if len(duck) > 1:
            chains.append("".join(f"[{d}]" for d in duck) + f"amix=inputs={len(duck)}:duration=longest:normalize=0[duckbus]")
            dsrc = "duckbus"
        else:
            dsrc = duck[0]
        chains.append("[dlg]asplit=2[dmix][dsc]")
        chains.append(f"[{dsrc}][dsc]sidechaincompress=threshold=0.03:ratio=10:attack=15:release=350[ducked]")
        srcs = ["dmix", "ducked"]
    srcs += free
    ln = _loudnorm_chain(au.loudness_lufs, ar, loudnorm, measured)
    if len(srcs) > 1:
        chains.append("".join(f"[{x}]" for x in srcs) + f"amix=inputs={len(srcs)}:duration=first:normalize=0[mixed]")
        chains.append(f"[mixed]{ln}[aout]")
    else:
        chains.append(f"[dlg]{ln}[aout]")


def build_graph(project: Project, plan: EditPlan | EditPlanV3, spec: Spec, out_w: int, out_h: int, ass_name: str | None,
                *, audio_only: bool = False, loudnorm: str = "fallback", measured: dict | None = None) -> tuple[list[str], str, int]:
    """Returns (input args, filtergraph text, total_ms). `audio_only` builds the sound path only (for the loudnorm
    measurement pass); `loudnorm`/`measured` choose the final audio stage."""
    if isinstance(plan, EditPlanV3):
        return _build_graph_v3(project, plan, spec, out_w, out_h, ass_name, audio_only=audio_only, loudnorm=loudnorm, measured=measured)
    fps, ar = plan.profile.fps, plan.profile.audio_rate
    placed = layout(plan)
    total_ms = placed[-1].tl_end_ms
    assets: dict[str, MediaAsset] = {a.asset_id: a for a in project.assets()}
    inputs: list[str] = []
    chains: list[str] = []
    n_in = 0
    for label_idx, p in enumerate(placed):
        c = p.clip
        n_in += _clip_io(project, assets, c, spec, out_w, out_h, fps, ar, inputs, chains, n_in, f"v{label_idx}", audio_only=audio_only)
    acc_v, acc_a, acc_len = _join_sequence(chains, placed, fps, [f"v{k}" for k in range(len(placed))],
                                          [f"a{k}" for k in range(len(placed))], audio_only=audio_only)
    if not audio_only:
        if ass_name:
            chains.append(f"[{acc_v}]ass={ass_name}[vout]")
        else:
            chains.append(f"[{acc_v}]null[vout]")
    _mix_audio(project, plan.audio, plan.sounds, inputs, chains, acc_a, len(placed), total_ms, ar, acc_len,
               loudnorm=loudnorm, measured=measured)
    return inputs, ";\n".join(chains), total_ms


def _split_clips_for_speed_curve(plan: EditPlanV3) -> EditPlanV3:
    """Split clips with speed_curve containing >2 keyframes into segments at keyframe times.
    Each segment gets a 2-keyframe speed_curve for linear interpolation within the segment.
    This avoids commas in setpts expressions (which FFmpeg's filtergraph parser can't handle)."""
    new_tracks = []
    for track in plan.tracks:
        new_items = []
        for item in track.items:
            if isinstance(item, ClipItem) and isinstance(item.speed_curve, list) and len(item.speed_curve) > 2:
                keys = sorted(item.speed_curve, key=lambda k: k.t_ms)
                for i in range(len(keys) - 1):
                    k0, k1 = keys[i], keys[i + 1]
                    seg_clip = item.model_copy(update={
                        "id": new_id("clip"),
                        "src_in_ms": k0.t_ms,
                        "src_out_ms": k1.t_ms,
                        "speed_curve": [k0, k1],
                        "transition_in": item.transition_in if i == 0 else Transition(),
                    })
                    new_items.append(seg_clip)
            else:
                new_items.append(item)
        new_tracks.append(track.model_copy(update={"items": new_items}))
    return plan.model_copy(update={"tracks": new_tracks})


def _build_graph_v3(project: Project, plan: EditPlanV3, spec: Spec, out_w: int, out_h: int, ass_name: str | None,
                    *, audio_only: bool = False, loudnorm: str = "fallback", measured: dict | None = None) -> tuple[list[str], str, int]:
    """Per-track compositor: main video track ripples like v1.7; extra video tracks are composited on top; sounds and
    the plan-level music bed mix as before; captions/graphics come from build_ass_v3. Migrated 1.7 plans give the same
    graph as build_graph()."""
    fps, ar = plan.profile.fps, plan.profile.audio_rate
    # Split clips with multi-keyframe speed_curve into segments so each segment has a simple
    # linear speed expression (no commas) for setpts.
    plan = _split_clips_for_speed_curve(plan)
    total_ms = plan_duration_ms(plan)
    assets: dict[str, MediaAsset] = {a.asset_id: a for a in project.assets()}
    inputs: list[str] = []
    chains: list[str] = []
    placed_all = layout_v3(plan)
    video_tracks = [t for t in plan.tracks if t.kind == "video"]
    main = next((t for t in video_tracks if t.id == "video"), video_tracks[0] if video_tracks else None)
    n_in = 0

    main_placed = [p for p in placed_all if main is not None and p.track_id == main.id and isinstance(p.item, ClipItem)] if (main and not main.muted) else []
    vlabels: list[str] = []
    alabels: list[str] = []
    for p in main_placed:
        c = p.item
        k = n_in
        if audio_only or c.transform == Transform():
            n_in += _clip_io(project, assets, c, spec, out_w, out_h, fps, ar, inputs, chains, k, f"v{k}", audio_only=audio_only)
        else:
            n_in += _clip_io(project, assets, c, spec, out_w, out_h, fps, ar, inputs, chains, k, f"vr{k}")
            _transform_layer(chains, f"vr{k}", f"v{k}", c.transform, out_w, out_h, fps, clip_length_ms(c) / 1000, False)
        if not audio_only:
            vlabels.append(f"v{k}")
        alabels.append(f"a{k}")
    if main_placed:
        acc_v, acc_a, dialogue_ms = _join_sequence(chains, main_placed, fps, vlabels, alabels, audio_only=audio_only)
    else:
        if not audio_only:
            chains.append(f"color=c=black:s={out_w}x{out_h}:r={fps}:d={total_ms / 1000:.3f},format=yuv420p[vblack]")
        chains.append(f"anullsrc=r={ar}:cl=stereo,atrim=duration={total_ms / 1000:.3f},asetpts=PTS-STARTPTS[adlg]")
        acc_v, acc_a, dialogue_ms = "vblack", "adlg", total_ms
    if not audio_only and dialogue_ms < total_ms:
        chains.append(f"[{acc_v}]tpad=stop_mode=add:stop_duration={(total_ms - dialogue_ms) / 1000:.3f}:color=black[vpad]")
        acc_v = "vpad"

    extra_free: list[str] = []
    for ti, t in enumerate(plan.tracks):
        if t.kind != "video" or t.id == main.id or t.muted:
            continue
        eplaced = [p for p in placed_all if p.track_id == t.id and isinstance(p.item, ClipItem)]
        if not eplaced:
            continue
        ev: list[str] = []
        ea: list[str] = []
        for p in eplaced:
            c = p.item
            k = n_in
            if audio_only:
                n_in += _clip_io(project, assets, c, spec, out_w, out_h, fps, ar, inputs, chains, k, f"v{k}", audio_only=True)
            elif c.transform == Transform():
                n_in += _clip_io(project, assets, c, spec, out_w, out_h, fps, ar, inputs, chains, k, f"v{k}")
                chains.append(f"[v{k}]format=rgba[vt{k}]")
                ev.append(f"vt{k}")
            else:
                n_in += _clip_io(project, assets, c, spec, out_w, out_h, fps, ar, inputs, chains, k, f"vr{k}")
                _transform_layer(chains, f"vr{k}", f"vt{k}", c.transform, out_w, out_h, fps, clip_length_ms(c) / 1000, True)
                ev.append(f"vt{k}")
            ea.append(f"a{k}")
        lv, la, _ = _join_sequence(chains, eplaced, fps, ev, ea, tag=f"t{ti}_", vfmt="format=rgba", audio_only=audio_only)
        if not audio_only:
            lay = f"vlay{ti}"
            chains.append(f"[{acc_v}][{lv}]overlay=eof_action=pass:shortest=0:format=auto,format=yuv420p[{lay}]")
            acc_v = lay
        extra_free.append(la)

    if not audio_only:
        adjustments: list[AdjustmentItem] = []
        for t in plan.tracks:
            if t.muted:
                continue
            for it in t.items:
                if isinstance(it, AdjustmentItem):
                    if t.kind not in ("video", "graphics"):
                        raise ValueError("audio adjustments are not rendered yet")
                    adjustments.append(it)
        for j, a in enumerate(sorted(adjustments, key=lambda x: (x.start_ms, x.end_ms, x.id))):
            filt = _adjustment_filters(a)
            if not filt:
                continue
            nxt = f"vadj{j}"
            chains.append(f"[{acc_v}]{filt}[{nxt}]")
            acc_v = nxt
        if ass_name:
            chains.append(f"[{acc_v}]ass={ass_name}[vout]")
        else:
            chains.append(f"[{acc_v}]null[vout]")

    sounds = []
    for t in plan.tracks:
        if t.muted or t.kind not in ("audio", "music", "sfx"):
            continue
        for it in t.items:
            if isinstance(it, SoundTrackItem):
                sounds.append(it.model_copy(update={"kind": "music"}) if t.kind == "music" else it)
    _mix_audio(project, plan.audio, sounds, inputs, chains, acc_a, n_in, total_ms, ar, dialogue_ms, extra_free,
               loudnorm=loudnorm, measured=measured)
    return inputs, ";\n".join(chains), total_ms


def measure_loudness(project: Project, plan: EditPlan | EditPlanV3, spec: Spec, out_w: int, out_h: int) -> tuple[dict | None, str, str]:
    """First pass of two-pass loudnorm: run the audio-only graph in measure mode. Returns (measurement, mode, error)
    where mode is 'two_pass' (finite values), 'silent' (non-finite: skip loudnorm, which emits NaN on silence) or
    'fallback' (measurement failed: single-pass loudnorm)."""
    m_inputs, m_graph, _ = build_graph(project, plan, spec, out_w, out_h, None, audio_only=True, loudnorm="measure")
    try:
        r = ffmpeg([*m_inputs, "-filter_complex", m_graph, "-map", "[aout]", "-f", "null", "-"])
        vals = parse_loudnorm_json(r.stderr)
    except Exception as e:  # noqa: BLE001 - a failed measurement degrades to single-pass loudnorm
        return None, "fallback", f"{type(e).__name__}: {str(e)[:160]}"
    if vals is None:
        return None, "fallback", "no loudnorm measurement in FFmpeg output"
    if not all(isfinite(v) for v in vals.values()):
        return None, "silent", "non-finite loudness measurement (silent audio): loudnorm skipped"
    return vals, "two_pass", ""


def render(project: Project, plan: EditPlan | EditPlanV3, kind: str, on_progress: Callable[[float], None] | None = None, cancel=None,
           start_ms: int = 0, end_ms: int | None = None, platform: str | None = None) -> dict:
    """Render the whole plan, or a timeline range (range renders trim the finished filtergraph, so the full graph is encoded)."""
    if plan_duration_ms(plan) <= 0:
        raise ValueError("the timeline is empty")
    # Platform presets override kind-based specs
    platform_key = platform if platform and platform in SPECS else None
    spec = SPECS[platform_key] if platform_key else SPECS["final" if kind == "final" else "preview"]
    out_w, out_h = _even(plan.profile.width * spec.scale), _even(plan.profile.height * spec.scale)
    rid = new_id("render")
    outdir = project.render_dir(spec.kind)
    work = outdir / f".work_{rid}"
    work.mkdir(parents=True, exist_ok=True)
    ass = (build_ass_v3 if isinstance(plan, EditPlanV3) else build_ass)(plan, project.transcripts(), out_w, out_h)
    if ass:
        (work / "captions.ass").write_text(ass, encoding="utf-8")
    measured, loud_mode, loud_error = measure_loudness(project, plan, spec, out_w, out_h)
    # Remotion captions/titles (P5.5): transparent overlay clip composited over [vout];
    # any failure keeps the ASS path below untouched.
    overlay_webm = None
    captions_renderer = "ass"
    try:
        from ..config import get_settings

        mode = get_settings().captions_renderer
    except Exception:
        mode = "ass"
    if ass and mode in ("remotion", "auto"):
        from . import remotion as remotion_mod

        if mode == "remotion" or remotion_mod.available():
            try:
                overlay_webm = remotion_mod.render_overlay(project, plan, plan.profile.fps, out_w, out_h, work)
            except Exception:
                overlay_webm = None
            if overlay_webm is not None:
                captions_renderer = "remotion"
    inputs, graph, total_ms = build_graph(project, plan, spec, out_w, out_h,
                                          None if overlay_webm is not None else ("captions.ass" if ass else None),
                                          loudnorm=loud_mode, measured=measured)
    map_v = "[vout]"
    if overlay_webm is not None:
        idx = inputs.count("-i")  # the overlay becomes the next input after the graph's own inputs
        inputs = [*inputs, "-c:v", "libvpx-vp9", "-i", overlay_webm.name]  # libvpx keeps the WebM alpha (native vp9 decoder drops it)
        graph = graph + f";[vout][{idx}:v]overlay=0:0:format=auto:shortest=1[vom]"
        map_v = "[vom]"
    (work / "filter.txt").write_text(graph, encoding="utf-8")  # kept for debugging only; passed inline because -filter_complex_script was removed in FFmpeg 8
    lo = max(0, min(int(start_ms or 0), total_ms - 1))
    hi = total_ms if end_ms is None else max(lo + 1, min(int(end_ms), total_ms))
    out = outdir / f"{rid}.mp4"
    tmp = outdir / f"{rid}.part.mp4"
    hw_enc = detect_hw_encoder()
    vcodec = ["-c:v", hw_enc] if hw_enc else ["-c:v", "libx264"]
    vquality = ["-qp", str(spec.crf)] if hw_enc else ["-crf", str(spec.crf)]
    args = [*inputs, "-filter_complex", graph, "-map", map_v, "-map", "[aout]", "-ss", f"{lo / 1000:.3f}", "-t", f"{(hi - lo) / 1000:.3f}",
            *vcodec, "-preset", spec.preset, *vquality,
            "-pix_fmt", "yuv420p", *SDR_TAGS, "-r", str(plan.profile.fps), "-c:a", "aac", "-b:a", "192k", "-ar", str(plan.profile.audio_rate),
            "-movflags", "+faststart", "-y", str(tmp)]
    t0 = time.time()
    try:
        ffmpeg_with_progress(args, hi - lo, on_progress, cwd=work, cancel=cancel)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(out)
    manifest = {"render_id": rid, "kind": spec.kind, "plan_revision": plan.revision, "path": project.rel(out), "sha256": sha256_file(out), "expected_ms": hi - lo, "start_ms": lo, "end_ms": hi, "full": lo == 0 and hi == total_ms, "width": out_w, "height": out_h,
                "fps": plan.profile.fps, "captions": bool(ass), "captions_renderer": captions_renderer, "seconds_to_render": round(time.time() - t0, 1), "created": time.time(), "graph": project.rel(work / "filter.txt"), "plan_hash": plan_hash(plan), "ffmpeg": ffmpeg_version(),
                "loudness": {"mode": loud_mode, "target_lufs": plan.audio.loudness_lufs, "measured": measured, "error": loud_error}}
    atomic_write_json(outdir / f"{rid}.json".replace(f"{rid}.json", f"render_{rid}.json"), manifest)
    return manifest

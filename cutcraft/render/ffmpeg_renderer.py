"""EditPlan -> one FFmpeg filtergraph -> MP4. The plan is validated data; arguments are built as a list (no shell, no LLM text)."""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..core.schemas import Clip, EditPlan, MediaAsset
from ..core.store import Project, atomic_write_json, new_id, sha256_file
from ..core.timebase import Placed, clip_length_ms, crop_window, layout, plan_duration_ms
from ..media.colour import effective
from ..media.dialogue import chain_filter
from ..media.ffmpeg import ffmpeg_with_progress
from .captions_ass import build_ass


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
}


def plan_hash(plan: EditPlan) -> str:
    """Hash of everything that affects the pixels/audio (not revision, warnings, provenance)."""
    import hashlib, json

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


def colour_filters(color) -> str:
    """FFmpeg filters for a clip's grade (empty when the clip is ungraded, so old plans render byte-for-byte as before)."""
    b, c, s, t = effective(color)
    out = []
    if abs(t) > 1e-4:
        out.append(f"colorbalance=rm={0.12 * t:.3f}:bm={-0.12 * t:.3f}")
    if abs(b) > 1e-4 or abs(c - 1) > 1e-4 or abs(s - 1) > 1e-4:
        out.append(f"eq=brightness={b:.3f}:contrast={c:.3f}:saturation={s:.3f}")
    return ",".join(out)


def crop_window(iw: int, ih: int, aspect: float, zoom: float) -> tuple[int, int]:
    """Largest even window of the target aspect inside the frame, divided by the zoom."""
    base_w = min(float(iw), ih * aspect)
    cw, ch = _even(base_w / zoom), _even(base_w / aspect / zoom)
    return min(cw, _even(iw)), min(ch, _even(ih))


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


def build_graph(project: Project, plan: EditPlan, spec: Spec, out_w: int, out_h: int, ass_name: str | None) -> tuple[list[str], str, int]:
    """Returns (input args, filtergraph text, total_ms)."""
    fps, ar = plan.profile.fps, plan.profile.audio_rate
    placed = layout(plan)
    total_ms = placed[-1].tl_end_ms
    assets: dict[str, MediaAsset] = {a.asset_id: a for a in project.assets()}
    inputs: list[str] = []
    chains: list[str] = []
    aspect = out_w / out_h

    for k, p in enumerate(placed):
        c, a = p.clip, assets[p.clip.asset_id]
        rel = a.proxy_path if (spec.use_proxy and a.proxy_path) else a.relative_path
        iw, ih = (a.proxy_width, a.proxy_height) if (spec.use_proxy and a.proxy_path) else (a.width, a.height)
        inputs += ["-ss", f"{c.src_in_ms / 1000:.3f}", "-t", f"{c.source_ms / 1000:.3f}", "-i", str(project.resolve(rel))]
        sp = f"{c.speed:.4f}"
        grade = colour_filters(c.color)
        grade = f",{grade}" if grade else ""
        if c.crop.mode == "blur_fit":
            chains.append(
                f"[{k}:v]setpts=(PTS-STARTPTS)/{sp}{grade},split[bg{k}][fg{k}];"
                f"[bg{k}]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h},boxblur=30:4,setsar=1[bb{k}];"
                f"[fg{k}]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease,setsar=1[ff{k}];"
                f"[bb{k}][ff{k}]overlay=(W-w)/2:(H-h)/2,fps={fps},format=yuv420p[v{k}]")
        else:
            cw, ch, cx, cy = crop_box(iw, ih, aspect, c)
            scale = f"scale={out_w}:{out_h}:flags=bicubic,setsar=1,fps={fps},format=yuv420p[v{k}]"
            if c.crop.path:
                fx = _focus_expr(c, "x").replace(",", r"\,")
                fy = _focus_expr(c, "y").replace(",", r"\,")
                x = f"max(0\\,min({iw - cw}\\,({fx})*{iw}-{cw}/2))"
                y = f"max(0\\,min({ih - ch}\\,({fy})*{ih}-{ch}/2))"
                chains.append(f"[{k}:v]setpts=(PTS-STARTPTS)/{sp}{grade},crop={cw}:{ch}:{x}:{y},{scale}")
            else:
                chains.append(f"[{k}:v]setpts=(PTS-STARTPTS)/{sp}{grade},crop={cw}:{ch}:{cx}:{cy},{scale}")
        L = clip_length_ms(c) / 1000
        fi, fo = max(12, c.fade_in_ms) / 1000, max(12, c.fade_out_ms) / 1000
        fade = f"afade=t=in:d={min(fi, L):.3f},afade=t=out:st={max(0.0, L - fo):.3f}:d={min(fo, L):.3f}"
        gain = f",volume={c.gain_db}dB" if c.gain_db else ""
        fx = f",{FX[c.fx]}" if c.fx != "none" else ""
        chain = chain_filter(c.audio_chain)
        fx += f",{chain}" if chain else ""
        mute = ",volume=0" if c.muted else ""
        if a.has_audio:
            tempo = f",atempo={c.speed:.4f}" if abs(c.speed - 1) > 1e-3 else ""
            chains.append(f"[{k}:a]asetpts=PTS-STARTPTS{tempo},aresample={ar},aformat=channel_layouts=stereo{fx}{gain}{mute},{fade}[a{k}]")
        else:
            chains.append(f"anullsrc=r={ar}:cl=stereo,atrim=duration={L:.3f},asetpts=PTS-STARTPTS[a{k}]")

    acc_v, acc_a, acc_len = "v0", "a0", clip_length_ms(placed[0].clip)
    for k in range(1, len(placed)):
        p = placed[k]
        ov = p.overlap_ms
        nv, na = f"vx{k}", f"ax{k}"
        if ov == 0:
            chains.append(f"[{acc_v}][{acc_a}][v{k}][a{k}]concat=n=2:v=1:a=1[{nv}c][{na}]")
            chains.append(f"[{nv}c]fps={fps},format=yuv420p[{nv}]")
            acc_len += clip_length_ms(p.clip)
        else:
            kind = p.clip.transition_in.kind
            chains.append(f"[{acc_v}][v{k}]xfade=transition={kind}:duration={ov / 1000:.3f}:offset={(acc_len - ov) / 1000:.3f},fps={fps},format=yuv420p[{nv}]")
            chains.append(f"[{acc_a}][a{k}]acrossfade=d={ov / 1000:.3f}[{na}]")
            acc_len += clip_length_ms(p.clip) - ov
        acc_v, acc_a = nv, na

    if ass_name:
        chains.append(f"[{acc_v}]ass={ass_name}[vout]")
    else:
        chains.append(f"[{acc_v}]null[vout]")

    au, tot_s = plan.audio, total_ms / 1000
    chains.append(f"[{acc_a}]volume={au.dialogue_gain_db}dB[dlg]")
    duck: list[str] = []  # music-like sources that should dip under speech
    free: list[str] = []  # sources that always play at full level (sound effects)
    n_in = len(placed)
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
    for j, x in enumerate(plan.sounds):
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
    n_side = 1 if duck else 0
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
    if len(srcs) > 1:
        chains.append("".join(f"[{x}]" for x in srcs) + f"amix=inputs={len(srcs)}:duration=first:normalize=0[mixed]")
        chains.append(f"[mixed]loudnorm=I={au.loudness_lufs}:TP=-1.5:LRA=11,aresample={ar}[aout]")
    else:
        chains.append(f"[dlg]loudnorm=I={au.loudness_lufs}:TP=-1.5:LRA=11,aresample={ar}[aout]")
    return inputs, ";\n".join(chains), total_ms


def render(project: Project, plan: EditPlan, kind: str, on_progress: Callable[[float], None] | None = None, cancel=None,
           start_ms: int = 0, end_ms: int | None = None) -> dict:
    """Render the whole plan, or a timeline range (range renders trim the finished filtergraph, so the full graph is encoded)."""
    if not plan.clips:
        raise ValueError("the timeline is empty")
    spec = SPECS["final" if kind == "final" else "preview"]
    out_w, out_h = _even(plan.profile.width * spec.scale), _even(plan.profile.height * spec.scale)
    rid = new_id("render")
    outdir = project.render_dir(spec.kind)
    work = outdir / f".work_{rid}"
    work.mkdir(parents=True, exist_ok=True)
    ass = build_ass(plan, project.transcripts(), out_w, out_h)
    if ass:
        (work / "captions.ass").write_text(ass, encoding="utf-8")
    inputs, graph, total_ms = build_graph(project, plan, spec, out_w, out_h, "captions.ass" if ass else None)
    (work / "filter.txt").write_text(graph, encoding="utf-8")  # kept for debugging only; passed inline because -filter_complex_script was removed in FFmpeg 8
    lo = max(0, min(int(start_ms), total_ms - 1))
    hi = total_ms if end_ms is None else max(lo + 1, min(int(end_ms), total_ms))
    out = outdir / f"{rid}.mp4"
    tmp = outdir / f"{rid}.part.mp4"
    args = [*inputs, "-filter_complex", graph, "-map", "[vout]", "-map", "[aout]", "-ss", f"{lo / 1000:.3f}", "-t", f"{(hi - lo) / 1000:.3f}",
            "-c:v", "libx264", "-preset", spec.preset, "-crf", str(spec.crf),
            "-pix_fmt", "yuv420p", "-r", str(plan.profile.fps), "-c:a", "aac", "-b:a", "192k", "-ar", str(plan.profile.audio_rate),
            "-movflags", "+faststart", "-y", str(tmp)]
    t0 = time.time()
    try:
        ffmpeg_with_progress(args, hi - lo, on_progress, cwd=work, cancel=cancel)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(out)
    manifest = {"render_id": rid, "kind": spec.kind, "plan_revision": plan.revision, "path": project.rel(out), "sha256": sha256_file(out), "expected_ms": hi - lo, "start_ms": lo, "end_ms": hi, "full": lo == 0 and hi == total_ms, "width": out_w, "height": out_h,
                "fps": plan.profile.fps, "captions": bool(ass), "seconds_to_render": round(time.time() - t0, 1), "created": time.time(), "graph": project.rel(work / "filter.txt"), "plan_hash": plan_hash(plan), "ffmpeg": ffmpeg_version()}
    atomic_write_json(outdir / f"{rid}.json".replace(f"{rid}.json", f"render_{rid}.json"), manifest)
    return manifest

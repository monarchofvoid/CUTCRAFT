"""Remotion caption/title overlay rendering (plan P5.5).

Renders the plan's caption groups + overlays as a transparent video clip with
Remotion (React), which the FFmpeg renderer composites over the picture.
Any failure (no Node, deps not installed, render error) returns None and the
caller falls back to the proven ASS path — Remotion must never break a render.
Enable with CUTCRAFT_CAPTIONS=remotion (or auto when the deps are installed).
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from ..core.schemas import CaptionItem, EditPlan, EditPlanV3, GraphicItem
from ..core.timebase import plan_duration_ms, timeline_words, timeline_words_v3
from .captions_ass import _group, _setup

PKG_DIR = Path(__file__).resolve().parent.parent / "remotion"


_decoder_ok: bool | None = None


def _has_vp9_alpha_decoder() -> bool:
    """FFmpeg's native VP9 decoder drops WebM alpha; libvpx-vp9 preserves it."""
    global _decoder_ok
    if _decoder_ok is None:
        try:
            from ..config import get_settings
            from ..media.ffmpeg import run as _ffmpeg_run

            out = _ffmpeg_run([get_settings().ffmpeg, "-hide_banner", "-decoders"], timeout=30).stdout
            _decoder_ok = "libvpx-vp9" in out
        except Exception:
            _decoder_ok = False
    return _decoder_ok


def available() -> bool:
    """Remotion CLI installed (node_modules present), Node on PATH, alpha-capable decode."""
    return bool(shutil.which("node") and shutil.which("npx") and (PKG_DIR / "node_modules" / ".bin" / "remotion").exists()
                and _has_vp9_alpha_decoder())


def _npx_cmd(args: list[str]) -> list[str]:
    """npx invocation that also works on Windows, where npx is a .cmd shim."""
    npx = shutil.which("npx") or "npx"
    if Path(npx).suffix.lower() == ".cmd":
        return ["cmd", "/c", npx, *args]
    return [npx, *args]


def _style_dict(cs, plan, out_w, out_h, tw):
    scale, _styles, _t, _l = _setup(cs, plan.profile.width, out_w, out_h, tw)
    return {
        "font": cs.font,
        "sizePx": max(16, round(cs.size * scale)),
        "color": cs.color,
        "highlight": cs.highlight,
        "preset": cs.preset,
        "position": cs.position,
        "safeBottomPx": int(out_h * (0.22 if out_h > out_w else 0.08)) if cs.position == "bottom" else 0,
        "safeSidePx": int(out_w * 0.08),
    }


def _word_groups(tw, cs) -> list[dict]:
    groups = []
    grouped = _group(tw, cs.max_words)
    for gi, g in enumerate(grouped):
        g_end = g[-1][2] + 120
        if gi + 1 < len(grouped):
            g_end = min(g_end, grouped[gi + 1][0][1])
        groups.append({
            "startMs": g[0][1], "endMs": g_end,
            "words": [{"text": w.text, "startMs": s, "endMs": e} for w, s, e, _ci in g],
        })
    return groups


def build_props(plan, transcripts, out_w: int, out_h: int, fps: int) -> dict | None:
    """Remotion inputProps mirroring build_ass_v3's events; None when there is nothing to burn in."""
    cs = plan.captions
    v3 = isinstance(plan, EditPlanV3)
    tw = []
    if cs.enabled:
        tw = (timeline_words_v3 if v3 else timeline_words)(plan, transcripts)
        if any(t.is_placeholder for t in transcripts.values()):
            tw = []
        tw = [x for x in tw if x[0].text.strip()]

    groups: list[dict] = []
    caps_all = []
    if v3:
        caps_all = [it for t in plan.tracks if t.kind == "caption" for it in t.items if isinstance(it, CaptionItem)]
    if caps_all:
        caps = sorted((it for t in plan.tracks if t.kind == "caption" and not t.muted
                       for it in t.items if isinstance(it, CaptionItem)), key=lambda it: (it.start_ms, it.end_ms, it.id))
        for it in caps:
            style = _style_dict(it.style or cs, plan, out_w, out_h, tw)
            if it.words:
                words = [{"text": w.text, "startMs": it.start_ms + w.start_ms, "endMs": it.start_ms + w.end_ms}
                         for w in it.words if w.text.strip()]
                if words:
                    groups.append({"startMs": words[0]["startMs"], "endMs": words[-1]["endMs"] + 120, "words": words, "style": style})
            elif it.text.strip():
                groups.append({"startMs": it.start_ms, "endMs": it.end_ms, "words": [{"text": it.text, "startMs": it.start_ms, "endMs": it.end_ms}], "style": style})
    elif cs.enabled and tw:
        style = _style_dict(cs, plan, out_w, out_h, tw)
        for g in _word_groups(tw, cs):
            groups.append({**g, "style": style})

    overlays: list[dict] = []
    raw_overlays = list(plan.overlays) if not v3 else []
    if v3:
        for t in plan.tracks:
            if t.kind == "graphics" and not t.muted:
                raw_overlays += [it for it in t.items if isinstance(it, GraphicItem)]
    scale = out_w / plan.profile.width
    for o in raw_overlays:
        overlays.append({
            "text": o.text, "kind": o.kind, "startMs": o.start_ms, "endMs": o.end_ms,
            "position": o.position, "sizePx": max(12, round(o.size * scale)) if o.size else None,
            "color": o.color, "font": o.font, "animation": o.animation, "animationMs": o.animation_ms,
        })

    if not groups and not overlays:
        return None
    return {
        "width": out_w, "height": out_h, "fps": fps,
        "durationMs": plan_duration_ms(plan),
        "style": _style_dict(cs, plan, out_w, out_h, tw),
        "groups": groups,
        "overlays": overlays,
    }


def render_overlay(project, plan, spec_fps: int, out_w: int, out_h: int, work: Path) -> Path | None:
    """Render the transparent overlay clip into work/overlay.webm; None on any failure."""
    if not available():
        return None
    props = build_props(plan, project.transcripts(), out_w, out_h, spec_fps)
    if props is None:
        return None
    props_path = work / "remotion_props.json"
    props_path.write_text(json.dumps(props), encoding="utf-8")
    out = work / "overlay.webm"
    try:
        # Transparent VP9 WebM (yuva420p carries the alpha channel); FFmpeg composites it.
        r = subprocess.run(
            _npx_cmd(["remotion", "render", "src/index.ts", "CutCraftCaptions", str(out),
                      f"--props={props_path}", "--codec=vp9", "--pixel-format=yuva420p", "--image-format=png", "--overwrite", "--quiet"]),
            cwd=str(PKG_DIR), capture_output=True, text=True, timeout=1800,
        )
        if r.returncode != 0:
            return None
        return out if out.exists() and out.stat().st_size > 0 else None
    except Exception:
        return None

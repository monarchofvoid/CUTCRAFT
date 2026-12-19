"""Automatic golden-set metrics (v0.5 R0.3, plan section 7).

Every function measures from persisted data or a real render; none calls a model. Seeded-defect tests live in
`tests/test_r03_golden_metrics.py`: each metric must catch a deliberately broken render/clip.
"""
from __future__ import annotations

import re
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

from ..core.schemas import EditPlan, EditPlanV3
from ..core.store import Project
from ..core.timebase import layout, plan_duration_ms, timeline_words, timeline_words_v3, words_for_clip
from ..media.ffmpeg import ffmpeg, ffprobe_json
from ..media.loudness import measure as measure_loudness_file
from ..render.captions_ass import (
    SAFE_BOTTOM_LANDSCAPE, SAFE_BOTTOM_PORTRAIT, SAFE_SIDE, SAFE_TOP_LANDSCAPE, SAFE_TOP_PORTRAIT, build_ass, build_ass_v3,
)

CLICK_MIN_STEP = 0.15
CLICK_RATIO = 4.0
CLICK_WINDOW_MS = 20
CLICK_BASELINE_MS = 200
SAFE_MARGIN = 0.04


# ----------------------------------------------------------------------------- editing metrics
def mid_word_cuts(plan, transcripts) -> dict:
    """Cuts inside a word (source boundaries of every clip)."""
    hits = []
    for cl in plan.clips:
        t = transcripts.get(cl.asset_id)
        if not t or getattr(t, "is_placeholder", False):
            continue
        for w in t.words:
            if w.start_ms < cl.src_in_ms < w.end_ms or w.start_ms < cl.src_out_ms < w.end_ms:
                hits.append(f"{cl.id}@{w.text}")
    return {"count": len(hits), "hits": hits}


def longest_silence_ms(plan, transcripts, duration_ms: int | None = None) -> dict:
    """Longest gap with no word across the timeline (including head/tail)."""
    total = duration_ms if duration_ms is not None else plan_duration_ms(plan)
    if total <= 0:
        return {"longest_silence_ms": 0, "silences_ms": []}
    tw = timeline_words_v3(plan, transcripts) if isinstance(plan, EditPlanV3) else timeline_words(plan, transcripts)
    spans = sorted((max(0, s), min(total, e)) for _w, s, e, _i in tw if e > s)
    merged: list[list[int]] = []
    for s, e in spans:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    gaps, cur = [], 0
    for s, e in merged:
        if s > cur:
            gaps.append(s - cur)
        cur = max(cur, e)
    if cur < total:
        gaps.append(total - cur)
    return {"longest_silence_ms": max(gaps, default=total), "silences_ms": gaps}


def jump_cut_rate(plan, duration_ms: int | None = None, gap_min_ms: int = 120) -> dict:
    """Undisguised jump cuts: same-asset adjacent hard cuts that removed source gap, default framing, not locked."""
    total = duration_ms if duration_ms is not None else plan_duration_ms(plan)
    placed = layout(plan)
    pairs = bad = 0
    for p, nxt in zip(placed, placed[1:]):
        a, b = p.clip, nxt.clip
        if a.asset_id != b.asset_id or b.transition_in.kind != "cut":
            continue
        if b.src_in_ms - a.src_out_ms <= gap_min_ms:
            continue
        if b.locked or b.crop.mode != "fill" or a.crop.path or b.crop.path:
            continue
        pairs += 1
        if abs(a.crop.zoom - b.crop.zoom) <= 1e-6 and abs(b.crop.zoom - 1.0) <= 1e-6:
            bad += 1
    minutes = total / 60_000 if total > 0 else 0.0
    return {"undisguised": bad, "jump_cut_pairs": pairs, "per_minute": round(bad / minutes, 2) if minutes else 0.0}


def face_in_frame_share(project: Project, plan, margin: float = 0.0) -> dict:
    """Share of synthetic/measured face samples whose centre stays inside the output frame (and optional safe margin)."""
    from ..qa.perceptual import _out_xy

    samples = inside = safe = 0
    for clip in plan.clips:
        _provider, tracks = project.load_faces(clip.asset_id)
        for tr in tracks:
            for box in tr.boxes:
                if not (clip.src_in_ms <= box.t_ms <= clip.src_out_ms):
                    continue
                samples += 1
                pos = _out_xy(project, plan, clip, box.t_ms, box.x, box.y)
                if pos and 0.0 <= pos[0] <= 1.0 and 0.0 <= pos[1] <= 1.0:
                    inside += 1
                    if margin <= pos[0] <= 1.0 - margin and margin <= pos[1] <= 1.0 - margin:
                        safe += 1
    return {"samples": samples, "in_frame": inside, "share": round(inside / samples, 4) if samples else None,
            "safe_share": round(safe / samples, 4) if samples else None, "margin": margin}


# ----------------------------------------------------------------------------- rendered media metrics
def _pcm_mono(path: Path, sr: int = 16000):
    import numpy as np

    with tempfile.TemporaryDirectory(prefix="cutcraft_pcm_") as td:
        wav = Path(td) / "a.wav"
        ffmpeg(["-y", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-c:a", "pcm_s16le", str(wav)])
        with wave.open(str(wav), "rb") as w:
            raw = w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0, sr


def click_detector(path: Path, cut_times_ms: list[int] | None = None) -> dict:
    """Cut-boundary click/step detector: sample jumps at cut points compared with the local baseline."""
    import numpy as np

    x, sr = _pcm_mono(path)
    if x.size < 4:
        return {"clicks": 0, "click_times_ms": [], "max_step": 0.0}
    diff = np.abs(np.diff(x))
    win = max(1, round(CLICK_WINDOW_MS * sr / 1000))
    base_win = max(win, round(CLICK_BASELINE_MS * sr / 1000))
    cuts = [int(t) for t in (cut_times_ms or [])]
    bad, max_step_seen = [], 0.0
    for t_ms in cuts:
        idx = int(round(t_ms * sr / 1000))
        lo, hi = max(0, idx - win), min(diff.size, idx + win)
        if hi <= lo:
            continue
        loc = diff[lo:hi]
        step = float(loc.max())
        max_step_seen = max(max_step_seen, step)
        blo, bhi = max(0, idx - base_win), min(diff.size, idx + base_win)
        base = np.concatenate([diff[blo:max(blo, lo - win)], diff[min(bhi, hi + win):bhi]]) if bhi > blo else diff
        baseline = float(np.percentile(base, 95)) if base.size else 0.0
        if step > max(CLICK_MIN_STEP, CLICK_RATIO * baseline):
            bad.append(t_ms)
    return {"clicks": len(bad), "click_times_ms": bad, "max_step": round(max_step_seen, 4)}


def av_sync_error_ms(path: Path) -> dict:
    """A/V stream start offset measured by ffprobe; both clocks should start together (target <= 40 ms)."""
    info = ffprobe_json(path)
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    try:
        off = int(round((float(a.get("start_time") or 0) - float(v.get("start_time") or 0)) * 1000)) if v and a else 0
    except (TypeError, ValueError):
        off = 0
    return {"offset_ms": off, "error_ms": abs(off)}


def loudness_metrics(path: Path, target_lufs: float = -14.0, tolerance_lu: float = 0.5,
                     max_true_peak: float = -1.0) -> dict:
    m = measure_loudness_file(path)
    lufs, tp = m.get("lufs"), m.get("true_peak")
    err = round(abs(lufs - target_lufs), 3) if lufs is not None else None
    return {
        "lufs": lufs, "true_peak": tp, "lra": m.get("lra"), "target_lufs": target_lufs,
        "error_lu": err, "loudness_ok": err is not None and err <= tolerance_lu,
        "true_peak_ok": tp is not None and tp <= max_true_peak, "max_true_peak": max_true_peak,
    }


def render_time_metrics(render_manifest: dict) -> dict:
    sec = float(render_manifest.get("seconds_to_render") or 0.0)
    out_ms = int(render_manifest.get("expected_ms") or 0)
    dur_s = out_ms / 1000 if out_ms > 0 else 0.0
    return {"seconds_to_render": sec, "output_ms": out_ms, "rtf": round(sec / dur_s, 4) if dur_s else None}


# ----------------------------------------------------------------------------- caption metrics
_ASS_COLOR = re.compile(r"&H([0-9A-Fa-f]{2})?([0-9A-Fa-f]{6})")
_PUA = re.compile(r"[\uE000-\uF8FF\uFFFD]")


def _ass_rgb(value: str) -> tuple[float, float, float]:
    m = _ASS_COLOR.match(value.strip())
    if not m:
        return (1.0, 1.0, 1.0)
    bgr = m.group(2)
    return tuple(int(bgr[i:i + 2], 16) / 255.0 for i in (4, 2, 0))  # type: ignore[return-value]


@lru_cache(maxsize=64)
def _font_cmap(path: str) -> dict | None:
    """Unicode coverage of one font file (fontTools is optional tooling, not a project dependency)."""
    from fontTools.ttLib import TTFont  # optional

    try:
        return TTFont(path, fontNumber=0, lazy=True).getBestCmap() or {}
    except Exception:  # noqa: BLE001
        return None


_FALLBACK_FONTS = [
    "C:/Windows/Fonts/Nirmala.ttc", "C:/Windows/Fonts/mangal.ttf", "C:/Windows/Fonts/arialuni.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansDevanagari-Regular.otf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
]


def _font_files(font: str) -> list[Path]:
    """Configured font first, then common fallback families libass can substitute for missing scripts."""
    out: list[Path] = []
    for cand in (Path(font), Path(f"{font}.ttf"), Path(f"{font}.ttc"),
                 Path("C:/Windows/Fonts") / f"{font}.ttf", Path("C:/Windows/Fonts") / f"{font}.ttc",
                 Path("/usr/share/fonts/truetype/dejavu") / f"{font}.ttf"):
        if cand.is_file() and cand not in out:
            out.append(cand)
    for raw in _FALLBACK_FONTS:
        p = Path(raw)
        if p.is_file() and p not in out:
            out.append(p)
    return out


def _font_missing_chars(font: str, chars: set[str]) -> set[str]:
    """Characters no available fallback font can draw. Uses fontTools cmaps when available; otherwise catches PUA/controls."""
    if not chars:
        return set()
    try:
        import fontTools  # noqa: F401
    except Exception:  # noqa: BLE001
        return {c for c in chars if _PUA.match(c) or ord(c) < 32}
    cmaps: list[dict] = []
    for p in _font_files(font):
        cm = _font_cmap(str(p))
        if cm:
            cmaps.append(cm)
    if not cmaps:
        return {c for c in chars if _PUA.match(c) or ord(c) < 32}
    return {c for c in chars if all(ord(c) not in cm for cm in cmaps)}


def _parse_ts(s: str) -> int:
    h, m, rest = s.strip().split(":")
    sec, cs = rest.split(".") if "." in rest else (rest, "0")
    return ((int(h) * 60 + int(m)) * 60 + int(sec)) * 1000 + int(cs.ljust(2, "0")[:2]) * 10


def caption_metrics(plan, transcripts, out_w: int | None = None, out_h: int | None = None,
                    ass_text: str | None = None) -> dict:
    """Parse the actual ASS captions for safe zone, font legibility, CPS readability, contrast and missing glyphs."""
    from ..media.colour import hex_rgb, contrast_ratio

    out_w = out_w or plan.profile.width
    out_h = out_h or plan.profile.height
    if ass_text is None:
        ass_text = (build_ass_v3 if isinstance(plan, EditPlanV3) else build_ass)(plan, transcripts, out_w, out_h)
    if not ass_text:
        return {"enabled": False, "events": 0, "safe_zone_violations": 0, "min_font_px_at_1080": None,
                "max_cps": 0.0, "high_cps": 0, "min_contrast_ratio": None, "missing_glyph_count": 0,
                "missing_chars": [], "violations": []}
    style_fmt, styles, events, extra_style = None, {}, [], {}
    in_styles = in_events = False
    play_w, play_h = out_w, out_h
    for raw in ass_text.splitlines():
        line = raw.strip()
        if line.startswith("PlayResX:"):
            play_w = float(line.split(":", 1)[1])
        elif line.startswith("PlayResY:"):
            play_h = float(line.split(":", 1)[1])
        elif line.startswith("Format:") and in_styles:
            style_fmt = [x.strip() for x in line.split(":", 1)[1].split(",")]
        elif line.startswith("Format:") and in_events:
            continue
        elif line == "[V4+ Styles]":
            in_styles, in_events = True, False
        elif line == "[Events]":
            in_events, in_styles = True, False
        elif line.startswith("Style:") and style_fmt:
            vals = [x.strip() for x in line.split(":", 1)[1].split(",")]
            d = dict(zip(style_fmt, vals))
            styles[d.get("Name", "")] = d
        elif line.startswith("Style:") and not style_fmt:
            pass
        elif line.startswith("Dialogue:"):
            parts = line.split(":", 1)[1].split(",", 9)
            if len(parts) < 10:
                continue
            events.append({"start": _parse_ts(parts[1]), "end": _parse_ts(parts[2]), "style": parts[3].strip(),
                           "text": re.sub(r"\{[^}]*\}", "", parts[9]).strip()})
    caption_styles = {k: v for k, v in styles.items() if k.startswith("Cap")}
    cap_events = [e for e in events if e["style"] in caption_styles]
    if not cap_events:
        return {"enabled": False, "events": 0, "safe_zone_violations": 0, "min_font_px_at_1080": None,
                "max_cps": 0.0, "high_cps": 0, "min_contrast_ratio": None, "missing_glyph_count": 0,
                "missing_chars": [], "violations": []}

    portrait = play_h > play_w
    sb = SAFE_BOTTOM_PORTRAIT if portrait else SAFE_BOTTOM_LANDSCAPE
    st = SAFE_TOP_PORTRAIT if portrait else SAFE_TOP_LANDSCAPE
    # merge consecutive identical group events (pop/karaoke style) into the visible phrase
    phrases = []
    for e in sorted(cap_events, key=lambda x: (x["start"], x["end"])):
        if phrases and phrases[-1]["text"] == e["text"] and phrases[-1]["style"] == e["style"] and e["start"] <= phrases[-1]["end"] + 80:
            phrases[-1]["end"] = max(phrases[-1]["end"], e["end"])
        else:
            phrases.append(dict(e))
    violations: list[str] = []
    safe_zone_violations = 0
    font_px, contrasts, cps = [], [], []
    missing: set[str] = set()
    for phrase in phrases:
        stl = caption_styles[phrase["style"]]
        try:
            fs = float(stl.get("Fontsize") or 0)
            ml, mr, mv = float(stl.get("MarginL") or 0), float(stl.get("MarginR") or 0), float(stl.get("MarginV") or 0)
            align = int(float(stl.get("Alignment") or 2))
        except ValueError:
            fs, ml, mr, mv, align = 0, 0, 0, 0, 2
        # legibility normalized to a 1080-pixel short edge
        norm_px = fs * 1080.0 / max(1.0, min(play_w, play_h))
        font_px.append(norm_px)
        if norm_px < 40:
            violations.append(f"font {norm_px:.0f}px < 40px")
        # safe zone: bottom / top alignment margins and side margins (1 px tolerance for integer ASS margins)
        before = len(violations)
        if ml < int(out_w * SAFE_SIDE) - 0.5 or mr < int(out_w * SAFE_SIDE) - 0.5:
            violations.append(f"side margin {ml:.0f}/{mr:.0f} < {int(out_w * SAFE_SIDE)}")
        if align in (1, 2, 3) and mv < int(sb * out_h) - 0.5:
            violations.append(f"bottom margin {mv:.0f} < {int(sb * out_h)}")
        if align in (7, 8, 9) and mv < int(st * out_h) - 0.5:
            violations.append(f"top margin {mv:.0f} < {int(st * out_h)}")
        safe_zone_violations += len(violations) - before
        # contrast: primary vs outline (fall back to back colour)
        prim = _ass_rgb(stl.get("PrimaryColour", ""))
        outl = _ass_rgb(stl.get("OutlineColour", ""))
        back = _ass_rgb(stl.get("BackColour", ""))
        ratio = contrast_ratio(prim, outl if stl.get("OutlineColour") else back)
        contrasts.append(ratio)
        if ratio < 4.5:
            violations.append(f"contrast {ratio:.2f} < 4.5")
        # reading speed
        dur_s = max(0.001, (phrase["end"] - phrase["start"]) / 1000)
        c = len(phrase["text"]) / dur_s
        cps.append(c)
        if c > 20.0:
            violations.append(f"cps {c:.1f} > 20")
        # glyph coverage
        chars = {ch for ch in phrase["text"] if not ch.isspace()}
        missing |= _font_missing_chars(stl.get("Fontname", "Arial"), chars)
    return {
        "enabled": True, "events": len(phrases),
        "safe_zone_violations": safe_zone_violations,
        "min_font_px_at_1080": round(min(font_px), 1) if font_px else None,
        "max_cps": round(max(cps), 1) if cps else 0.0,
        "high_cps": sum(1 for c in cps if c > 20.0),
        "min_contrast_ratio": min(contrasts) if contrasts else None,
        "missing_glyph_count": len(missing), "missing_chars": sorted(missing),
        "violations": violations,
    }


# ----------------------------------------------------------------------------- LLM usage and tuning effort
def llm_usage_metrics(calls: list[dict]) -> dict:
    calls = [c for c in (calls or []) if isinstance(c, dict)]
    cost = sum(float(c.get("cost_usd") or 0.0) for c in calls)
    lat = [float(c.get("latency_ms") or 0.0) for c in calls]
    pt = sum(int(c.get("prompt_tokens") or 0) for c in calls)
    ct = sum(int(c.get("completion_tokens") or 0) for c in calls)
    tt = sum(int(c.get("total_tokens") or 0) for c in calls)
    return {
        "calls": len(calls), "cost_usd": round(cost, 6), "latency_ms": round(sum(lat), 1),
        "max_latency_ms": round(max(lat), 1) if lat else 0.0,
        "avg_latency_ms": round(sum(lat) / len(lat), 1) if lat else 0.0,
        "prompt_tokens": pt, "completion_tokens": ct, "total_tokens": tt,
        "estimated_calls": sum(1 for c in calls if c.get("estimated_tokens")),
    }


def tuning_effort(project: Project) -> dict:
    """Human tuning effort: revisions/ops after the AI's first draft, and op-level plan diffs by actor."""
    from ..core.txn import plan_diff
    from ..learning import _oplog

    entries = project.history().get("entries", [])
    ops = {rev: line for rev, line in _oplog(project).items() if rev in {e.get("rev") for e in entries}}
    first_ai = next((i for i, e in enumerate(entries) if e.get("actor") == "ai"), None)
    user_after = [e for e in entries[first_ai + 1:] if e.get("actor") == "user"] if first_ai is not None else []
    revert_labels = ("Reverted",)
    restore_labels = ("Restored", "restore checkpoint")
    reverts = sum(1 for e in entries if e.get("actor") == "ai" and str(e.get("label", "")).startswith(revert_labels))
    restores = sum(1 for e in entries if e.get("actor") == "user" and str(e.get("label", "")).startswith(restore_labels))
    ops_by_actor: dict[str, int] = {}
    for line in ops.values():
        actor = "user" if line.get("actor") == "user" else str(line.get("actor") or "unknown")
        ops_by_actor[actor] = ops_by_actor.get(actor, 0) + 1
    diffs_by_actor: dict[str, int] = {}
    clips_by_actor: dict[str, int] = {}
    for prev, cur in zip(entries, entries[1:]):
        if not cur.get("actor"):
            continue
        old, new = project.revision_plan(prev.get("rev")), project.revision_plan(cur.get("rev"))
        if isinstance(old, EditPlan) and isinstance(new, EditPlan):
            lines = plan_diff(old, new)
            actor = str(cur.get("actor"))
            diffs_by_actor[actor] = diffs_by_actor.get(actor, 0) + len(lines)
            clips_by_actor[actor] = clips_by_actor.get(actor, 0) + len({c.id for c in old.clips} ^ {c.id for c in new.clips})
    return {
        "revisions": len(entries), "ai_revisions": sum(1 for e in entries if e.get("actor") == "ai"),
        "human_edits": sum(1 for e in entries if e.get("actor") == "user" and not str(e.get("label", "")).startswith(restore_labels)),
        "reverts": reverts, "restores": restores,
        "human_revisions_after_ai": len(user_after), "human_ops_after_ai": sum(
            1 for e in user_after if e.get("rev") in ops and not str(e.get("label", "")).startswith(restore_labels)),
        "ops_by_actor": ops_by_actor, "diff_lines_by_actor": diffs_by_actor, "changed_clips_by_actor": clips_by_actor,
        "human_tuning_effort": len(user_after) + reverts,
    }

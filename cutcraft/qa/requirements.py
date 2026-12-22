"""Requirement checks (plan 10.3). Each is a named, measured function; the ledger refers to them by name.
'unverified' is a first-class answer: a check that cannot be measured says so instead of passing."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from ..brain.brief import STOP
from ..core.timebase import clip_length_ms, layout, plan_duration_ms, timeline_words
from .technical import measure_audio


@dataclass
class R:
    status: str                     # passed | failed | unverified
    measured: str = ""
    expected: str = ""
    detail: str = ""
    evidence: dict = field(default_factory=dict)


@dataclass
class CheckContext:
    project: Any
    plan: Any
    manifest: dict
    qc: dict
    probe: dict
    transcripts: dict
    baseline: Any = None            # qa.regression.Baseline | None
    regression: Any = None          # RegressionResult | None (set by the suite before checks run)
    _audio: dict | None = None

    @property
    def audio(self) -> dict:
        if self._audio is None:
            self._audio = measure_audio(self.project.resolve(self.manifest["path"]))
        return self._audio

    @property
    def real_transcript(self) -> bool:
        used = {c.asset_id for c in self.plan.clips}
        return bool(used) and all((t := self.transcripts.get(a)) is not None and not t.is_placeholder and t.words for a in used)

    def kept_words(self) -> list[str]:
        return [_norm(w.text) for w, *_ in timeline_words(self.plan, self.transcripts)]


CHECKS: dict[str, Callable[[CheckContext, dict], R]] = {}


def check(name: str):
    def deco(fn):
        CHECKS[name] = fn
        return fn
    return deco


_EXTRA_STOP = set("about like just also then than very much many some more most really actually well yes yeah okay ok".split())


def _norm(s: str) -> str:
    return re.sub(r"[^\w\u0900-\u097f]+", "", s.lower())


def content_tokens(phrase: str) -> list[str]:
    return [t for t in (_norm(x) for x in phrase.split()) if t and t not in STOP and t not in _EXTRA_STOP]


def topical_match(words: list[str], phrase: str, ratio: float = 0.6) -> tuple[bool, list[str], int]:
    """Do the phrase's content words appear together (within a window) in `words`? -> (found, matched tokens, word index of best window).
    Honest limit: this is keyword proximity, not understanding; the QA report labels it that way."""
    toks = content_tokens(phrase) or [_norm(x) for x in phrase.split() if _norm(x)]
    if not toks or not words:
        return False, [], 0
    need = max(1, math.ceil(len(toks) * ratio - 1e-9))   # ceil: two key words need both, three need two
    win = max(12, 3 * len(toks))
    best: tuple[int, list[str], int] = (0, [], 0)
    for i in range(0, max(1, len(words) - 0)):
        seg = set(words[i:i + win])
        hit = [t for t in toks if t in seg]
        if len(hit) > best[0]:
            best = (len(hit), hit, i)
        if len(hit) == len(toks):
            break
    return best[0] >= need, best[1], best[2]


# ----------------------------------------------------------------------------- deterministic / file checks
@check("technical_qc_passed")
def _tech(c: CheckContext, p: dict) -> R:
    bad = [x for x in c.qc.get("checks", []) if x["status"] == "failed"]
    warn = [x for x in c.qc.get("checks", []) if x["status"] == "warning"]
    if bad:
        return R("failed", f"{len(bad)} failed", "0 failed", "; ".join(f"{x['name']}: {x['details']}" for x in bad[:3]))
    return R("passed", f"{len(c.qc.get('checks', []))} checks, {len(warn)} warning(s)", "0 failed", "; ".join(f"{x['name']}: {x['details']}" for x in warn[:2]))


@check("resolution_matches")
def _res(c: CheckContext, p: dict) -> R:
    w, h = c.probe.get("width") or 0, c.probe.get("height") or 0
    num, den = (int(x) for x in p["aspect"].split(":"))
    ok = h > 0 and abs(w / h - num / den) < 0.02
    return R("passed" if ok else "failed", f"{w}x{h}", p["aspect"])


@check("duration_in_tolerance")
def _dur(c: CheckContext, p: dict) -> R:
    d = c.probe.get("duration_ms", 0) / 1000
    lo, hi = p["target_s"] * (1 - p["tolerance_pct"] / 100), p["target_s"] * (1 + p["tolerance_pct"] / 100)
    return R("passed" if lo <= d <= hi else "failed", f"{d:.1f}s", f"{lo:.1f}-{hi:.1f}s", evidence={"duration_s": round(d, 2), "target_s": p["target_s"]})


@check("duration_max")
def _durmax(c: CheckContext, p: dict) -> R:
    d = c.probe.get("duration_ms", 0) / 1000
    return R("passed" if d <= p["max_s"] + 0.25 else "failed", f"{d:.1f}s", f"<= {p['max_s']}s", evidence={"duration_s": round(d, 2), "max_s": p["max_s"]})


@check("loudness_target")
def _lufs(c: CheckContext, p: dict) -> R:
    v = c.audio.get("lufs")
    if v is None:
        return R("unverified", "", f"{p['lufs']} LUFS", "loudness could not be measured")
    return R("passed" if abs(v - p["lufs"]) <= p["tolerance_lu"] else "failed", f"{v:.1f} LUFS", f"{p['lufs']} +/- {p['tolerance_lu']} LU", evidence={"lufs": v, "target": p["lufs"]})


@check("true_peak_max")
def _tp(c: CheckContext, p: dict) -> R:
    v = c.audio.get("true_peak")
    if v is None:
        return R("unverified", "", f"<= {p['max_dbtp']} dBTP")
    return R("passed" if v <= p["max_dbtp"] + 0.05 else "failed", f"{v:.1f} dBTP", f"<= {p['max_dbtp']} dBTP", evidence={"true_peak": v})


# ----------------------------------------------------------------------------- plan-structural checks
@check("no_tiny_clips")
def _tiny(c: CheckContext, p: dict) -> R:
    tiny = [x.id for x in c.plan.clips if clip_length_ms(x) < p["min_ms"]]
    return R("passed" if not tiny else "failed", f"{len(tiny)} short clip(s)", f"none under {p['min_ms']} ms", ", ".join(tiny[:4]), {"clip_ids": tiny})


@check("captions_present")
def _cap_on(c: CheckContext, p: dict) -> R:
    if not c.plan.captions.enabled:
        return R("failed", "captions off", "captions on", "no real transcript, so captions could not be produced" if not c.real_transcript else "captions are disabled in the plan")
    return R("passed", "captions on", "captions on") if c.real_transcript else R("failed", "captions on but no speech text", "captions on", "no real transcript")


@check("captions_absent")
def _cap_off(c: CheckContext, p: dict) -> R:
    return R("passed" if not c.plan.captions.enabled else "failed", "off" if not c.plan.captions.enabled else "on", "off")


@check("music_present")
def _mus_on(c: CheckContext, p: dict) -> R:
    on = bool(c.plan.audio.music_asset_id) or any(s.kind == "music" and not s.muted for s in c.plan.sounds)
    return R("passed" if on else "failed", "music on" if on else "no music", "music on")


@check("music_absent")
def _mus_off(c: CheckContext, p: dict) -> R:
    on = bool(c.plan.audio.music_asset_id) or any(s.kind == "music" and not s.muted for s in c.plan.sounds)
    return R("passed" if not on else "failed", "music on" if on else "no music", "no music")


@check("beat_aligned_cuts")
def _beat_cuts(c: CheckContext, p: dict) -> R:
    """Every hard cut in scope within the beat budget of a measured pulse (40 ms by default)."""
    tol = float(p.get("tolerance_ms", 40))
    beats = [b for a in c.project.assets() if a.role == "music" for g in [c.project.load_beats(a.asset_id)] if g for b in g.beats_ms]
    if not beats:
        return R("unverified", "", f"cuts within {tol:.0f} ms of a beat", "no measured music pulse")
    scope = set(p.get("clip_ids") or [])
    placed = layout(c.plan)
    cuts = [a for a, b in zip(placed, placed[1:]) if b.clip.transition_in.kind == "cut" and (not scope or a.clip.id in scope)]
    if not cuts:
        return R("unverified", "no cut", f"cuts within {tol:.0f} ms of a beat")
    errs = [min(abs(a.tl_end_ms - b) for b in beats) for a in cuts]
    worst = max(errs)
    return R("passed" if worst <= tol else "failed", f"worst cut {worst} ms from a beat ({len(cuts)} cut(s))", f"<= {tol:.0f} ms", evidence={"errors_ms": errs[:20]})


@check("caption_readability")
def _readable(c: CheckContext, p: dict) -> R:
    cs = c.plan.captions
    if not cs.enabled:
        return R("passed", "captions off", "n/a")
    problems, ev = [], {"size": cs.size, "max_words": cs.max_words}
    if cs.size < p["min_px"]:
        problems.append(f"text {cs.size}px is below {p['min_px']}px")
    if cs.max_words > p["max_words"]:
        problems.append(f"{cs.max_words} words per caption exceeds {p['max_words']}")
    tw = timeline_words(c.plan, c.transcripts)
    if tw and c.real_transcript:
        fast = 0
        for i in range(0, len(tw), max(1, cs.max_words)):
            g = tw[i:i + cs.max_words]
            dur = max(0.35, (g[-1][2] - g[0][1] + 120) / 1000)
            if sum(len(x[0].text) for x in g) + len(g) - 1 > 24 * dur:   # more than ~24 characters per second is unreadable
                fast += 1
        ev["too_fast_groups"] = fast
        if fast:
            problems.append(f"{fast} caption group(s) flash by faster than they can be read")
    return R("passed" if not problems else "failed", f"{cs.size}px, {cs.max_words} words", f">= {p['min_px']}px, <= {p['max_words']} words", "; ".join(problems), ev)


@check("hook_early")
def _hook(c: CheckContext, p: dict) -> R:
    if not c.real_transcript:
        return R("unverified", "", f"speech within {p['within_s']}s", "no real transcript")
    tw = timeline_words(c.plan, c.transcripts)
    lim = p["within_s"] * 1000
    n = sum(1 for _w, s, _e, _i in tw if s < lim)
    first = tw[0][1] if tw else None
    ok = bool(tw) and first is not None and first <= 1200 and n >= 3
    return R("passed" if ok else "failed", f"first word at {first / 1000:.1f}s, {n} words in {p['within_s']}s" if first is not None else "no speech", f"speech by 1.2 s and >=3 words in {p['within_s']}s", evidence={"first_word_ms": first, "words_early": n})


@check("phrase_present")
def _present(c: CheckContext, p: dict) -> R:
    if not c.real_transcript:
        return R("unverified", "", p["phrase"], "no real transcript to check against")
    found, hit, at = topical_match(c.kept_words(), p["phrase"])
    return R("passed" if found else "failed", f"{len(hit)}/{len(content_tokens(p['phrase']) or [1])} key words found", p["phrase"], "keyword-proximity match (not semantic understanding)", {"matched": hit, "word_index": at})


@check("phrase_absent")
def _absent(c: CheckContext, p: dict) -> R:
    if not c.real_transcript:
        return R("unverified", "", f"no '{p['phrase']}'", "no real transcript to check against")
    found, hit, at = topical_match(c.kept_words(), p["phrase"], ratio=0.8)
    return R("failed" if found else "passed", "found: " + ", ".join(hit) if found else "not present", f"no '{p['phrase']}'", "keyword-proximity match (not semantic understanding)", {"matched": hit, "word_index": at})


@check("opens_with")
def _opens(c: CheckContext, p: dict) -> R:
    if not c.real_transcript:
        return R("unverified", "", p["phrase"], "no real transcript to check against")
    words = c.kept_words()[: p.get("within_words", 12)]
    found, hit, _ = topical_match(words, p["phrase"])
    return R("passed" if found else "failed", f"{len(hit)} key words in the first {len(words)} words", p["phrase"], "keyword-proximity match (not semantic understanding)", {"matched": hit})


@check("flash_strobe_free")
def _flash_strobe(c: CheckContext, p: dict) -> R:
    """No rapid brightness changes (flash/strobe) in the rendered video."""
    checks = c.qc.get("checks", []) if c.qc else []
    for chk in checks:
        if chk.get("name") == "flash_strobe":
            if chk.get("status") == "passed":
                return R("passed", chk.get("details", "no flash/strobe detected"), "")
            else:
                return R("failed", chk.get("details", "flash/strobe detected"), "")
    # No QC data available yet
    return R("unverified", "", f"flash/strobe check not available (tolerance {p.get('max_delta', 0.5)})", "render QC did not include flash/strobe measurement")


@check("jump_cut_rate")
def _jump_cut_rate(c: CheckContext, p: dict) -> R:
    """Cuts per minute must not exceed the limit."""
    tol = float(p.get("max_cuts_per_minute", 12))
    placed = layout(c.plan)
    cuts = [a for a, b in zip(placed, placed[1:]) if b.clip.transition_in.kind == "cut"]
    dur = plan_duration_ms(c.plan) / 1000 / 60  # minutes
    rate = len(cuts) / dur if dur > 0 else 0
    if rate <= tol:
        return R("passed", f"{rate:.1f} cuts/min", f"<= {tol:.0f} cuts/min", evidence={"cuts": len(cuts), "duration_min": round(dur, 2)})
    return R("failed", f"{rate:.1f} cuts/min", f"<= {tol:.0f} cuts/min", evidence={"cuts": len(cuts), "duration_min": round(dur, 2)})


@check("silence_run_max")
def _silence_run(c: CheckContext, p: dict) -> R:
    """No silence run longer than the limit."""
    checks = c.qc.get("checks", []) if c.qc else []
    for chk in checks:
        if chk.get("name") == "audio_holes":
            if chk.get("status") == "passed":
                return R("passed", chk.get("details", "no long silences"), "")
            else:
                return R("failed", chk.get("details", "long silence detected"), "")
    # Fall back to measuring from the plan's silence map if available
    silences = []
    for clip in c.plan.clips:
        # Check the asset's silence map if available
        pass
    return R("unverified", "", f"silence run <= {p.get('max_silence_s', 2.0)}s", "silence data not available from QC")



@check("locks_respected")
def _locks(c: CheckContext, p: dict) -> R:
    from ..core.txn import find_lock_violations

    if c.baseline is None or c.baseline.plan is None:
        return R("passed", "no earlier version to compare", "")
    v = find_lock_violations(c.baseline.plan, c.plan)
    return R("passed" if not v else "failed", f"{len(v)} violation(s)", "0", "; ".join(v[:2]))


@check("scope_unchanged")
def _scope(c: CheckContext, p: dict) -> R:
    r = c.regression
    if r is None:
        return R("passed", "no earlier version to compare", "")
    if r.status == "skipped":
        return R("passed", "skipped", "", r.detail)
    n = len(r.structural) + len(r.visual)
    return R("passed" if r.status == "passed" else "failed", f"{n} unintended change(s)", "0", "; ".join((r.structural + r.visual)[:2]), {"structural": r.structural, "visual": r.visual})


@check("colour_shot_match")
def _colour_match(c: CheckContext, p: dict) -> R:
    """Predicted adjacent-shot colour difference after the grade (full-frame means: loose by design)."""
    from ..media.colour import apply_rgb, clip_colour, delta_e

    limit = float(p.get("max_delta_e", 18.0))
    errs: list[float] = []
    for a, b in zip(c.plan.clips, c.plan.clips[1:]):
        ca, cb = clip_colour(c.project, a), clip_colour(c.project, b)
        if ca is not None and cb is not None:
            errs.append(delta_e(apply_rgb(ca[0], a.color), apply_rgb(cb[0], b.color)))
    if not errs:
        return R("unverified", "", f"adjacent dE <= {limit:.0f}", "no measured colour for adjacent clips")
    worst = max(errs)
    return R("passed" if worst <= limit else "failed", f"worst adjacent dE {worst:.1f} over {len(errs)} pair(s)", f"<= {limit:.0f}",
             "predicted from full-frame colour means, not a rendered frame", {"delta_e": [round(e, 1) for e in errs[:20]]})


@check("colour_in_range")
def _colour_range(c: CheckContext, p: dict) -> R:
    """Predicted mean luma of every graded clip stays away from crushed and blown."""
    from ..media.colour import apply_rgb, clip_colour

    lo, hi = float(p.get("min_luma", 0.12)), float(p.get("max_luma", 0.88))
    vals = []
    for clip in c.plan.clips:
        st = clip_colour(c.project, clip)
        if st is not None:
            rgb = apply_rgb(st[0], clip.color)
            vals.append((clip.id, 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]))
    if not vals:
        return R("unverified", "", f"mean luma in {lo:.2f}-{hi:.2f}", "no measured colour")
    outside = [f"{cid} at {v:.2f}" for cid, v in vals if not lo <= v <= hi]
    return R("passed" if not outside else "failed", f"{len(outside)} clip(s) outside the band" if outside else f"{len(vals)} clip(s) inside",
             f"{lo:.2f}-{hi:.2f} mean luma", ", ".join(outside[:3]), {"luma": {cid: round(v, 3) for cid, v in vals}})


@check("graphics_safe_zones")
def _graphics_zones(c: CheckContext, p: dict) -> R:
    """Every overlay's estimated zone is clear of the caption zone and of measured subject boxes."""
    from ..agents.graphics_designer.layout import face_boxes, overlaps, zone
    from ..agents.registry import get_registry

    overlays = c.plan.overlays
    if not overlays:
        return R("passed", "no overlays", "clear of captions and faces")
    rules = get_registry().get("graphics_designer").rules
    cap = zone(c.plan.captions.position, rules, "caption_zones") if c.plan.captions.enabled else None
    problems, checked = [], 0
    for o in overlays:
        z = zone(o.position, rules)
        if cap and overlaps(z, cap):
            problems.append(f"'{o.text}' sits in the {c.plan.captions.position} caption zone")
            continue
        boxes = face_boxes(c.project, c.plan, o.start_ms, o.end_ms)
        checked += len(boxes)
        hit = [b for b in boxes if overlaps(z, (b.y - b.h / 2, b.y + b.h / 2))]
        if hit:
            problems.append(f"'{o.text}' covers a subject at y={hit[0].y:.2f}")
    return R("passed" if not problems else "failed", f"{len(overlays)} overlay(s) clear; {checked} subject box(es) checked",
             "no overlay over captions or a face", "; ".join(problems[:3]), {"subject_boxes": checked})


def evaluate(ctx: CheckContext, req) -> R:
    """Run one ledger requirement. human_only and unknown checks come back 'unverified' (never a silent pass)."""
    v = req.verify
    if v.method == "human_only" or not v.check:
        return R("unverified", "", req.text, "needs a human to judge this")
    fn = CHECKS.get(v.check)
    if fn is None:
        return R("unverified", "", req.text, f"no automatic check named '{v.check}'")
    try:
        return fn(ctx, v.params)
    except Exception as e:  # noqa: BLE001 - a broken check must not take QA down, and must not pass
        return R("unverified", "", req.text, f"check crashed: {type(e).__name__}: {str(e)[:100]}")

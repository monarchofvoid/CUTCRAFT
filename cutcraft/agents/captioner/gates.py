from __future__ import annotations

import shutil
import subprocess

from ...core.timebase import timeline_words
from ...render.captions_ass import MAX_CHARS, PAUSE_MS, _group
from ..gates import GateContext, bad, gate, ok, skip


def _placeholder(c: GateContext) -> bool:
    return any((c.transcripts.get(a) is None) or c.transcripts[a].is_placeholder for a in {x.asset_id for x in c.plan_after.clips})


@gate("placeholder_handled")
def placeholder_handled(c: GateContext):
    if not _placeholder(c):
        return ok("placeholder_handled", "real transcript")
    return ok("placeholder_handled", "captions off", "off when placeholder") if not c.plan_after.captions.enabled else bad("placeholder_handled", "captions on", "off", "would burn placeholder text")


@gate("caption_coverage")
def caption_coverage(c: GateContext):
    p = c.plan_after
    if not p.captions.enabled or _placeholder(c):
        return skip("caption_coverage", "captions off")
    tw = timeline_words(p, c.transcripts)
    shown = sum(len(g) for g in _group(tw, p.captions.max_words))
    return ok("caption_coverage", f"{shown}/{len(tw)} words", "100%") if shown == len(tw) else bad("caption_coverage", f"{shown}/{len(tw)} words", "100%")


@gate("readability_ok")
def readability_ok(c: GateContext):
    p = c.plan_after
    if not p.captions.enabled or _placeholder(c):
        return skip("readability_ok", "captions off")
    worst_cps, short = 0.0, 0
    for g in _group(timeline_words(p, c.transcripts), p.captions.max_words):
        dur = max(1, g[-1][2] - g[0][1] + 120) / 1000
        worst_cps = max(worst_cps, sum(len(x[0].text) + 1 for x in g) / dur)
        short += 1 if dur * 1000 < c.rules["min_group_ms"] else 0
    lim = c.rules["max_cps"]
    return ok("readability_ok", f"max {worst_cps:.1f} chars/s", f"<= {lim}") if worst_cps <= lim and short == 0 else bad("readability_ok", f"max {worst_cps:.1f} chars/s, {short} short caption(s)", f"<= {lim} chars/s", "captions flash by too quickly")


@gate("safe_area_ok")
def safe_area_ok(c: GateContext):
    from ...render import captions_ass as ca

    p = c.plan_after
    portrait = p.profile.height > p.profile.width
    r = c.rules
    want_b, want_t = (r["safe_bottom_portrait"], r["safe_top_portrait"]) if portrait else (r["safe_bottom_landscape"], r["safe_top_landscape"])
    have_b, have_t = (ca.SAFE_BOTTOM_PORTRAIT, ca.SAFE_TOP_PORTRAIT) if portrait else (ca.SAFE_BOTTOM_LANDSCAPE, ca.SAFE_TOP_LANDSCAPE)
    pos = p.captions.position
    margin = {"bottom": have_b, "top": have_t, "center": 0.0}[pos]
    need = {"bottom": want_b, "top": want_t, "center": 0.0}[pos]
    block = p.captions.size * 1.2 * r["text_block_lines"] / p.profile.height
    room = 1.0 - (have_b if pos == "bottom" else 0) - (have_t if pos == "top" else 0)
    if margin + 1e-9 < need or ca.SAFE_SIDE + 1e-9 < r["safe_side"]:
        return bad("safe_area_ok", f"{pos} margin {margin:.0%}, side {ca.SAFE_SIDE:.0%}", f">= {need:.0%} / {r['safe_side']:.0%}", "captions would sit under platform buttons")
    return ok("safe_area_ok", f"{pos} margin {margin:.0%}, text block {block:.0%} of height", f">= {need:.0%}") if block <= room else bad("safe_area_ok", f"text block {block:.0%} of height", f"<= {room:.0%}", "font size too large for the safe area")


@gate("font_glyph_coverage_ok")
def font_glyph_coverage_ok(c: GateContext):
    p = c.plan_after
    if not p.captions.enabled or _placeholder(c):
        return skip("font_glyph_coverage_ok", "captions off")
    needs_deva = any("\u0900" <= ch <= "\u097F" for t in c.transcripts.values() for w in t.words for ch in w.text)
    if not needs_deva:
        return ok("font_glyph_coverage_ok", "Latin text only")
    fc = shutil.which("fc-list")
    if not fc:
        return skip("font_glyph_coverage_ok", "Devanagari text found but font coverage cannot be verified here (no fontconfig)")
    out = subprocess.run([fc, ":lang=hi", "family"], capture_output=True, text=True).stdout.strip()
    return ok("font_glyph_coverage_ok", f"{len(out.splitlines())} Devanagari-capable font(s)") if out else bad("font_glyph_coverage_ok", "no Devanagari font", ">= 1", "install a font such as Noto Sans Devanagari")

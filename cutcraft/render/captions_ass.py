"""Word timings -> burned-in ASS (libass) captions + overlays.

From AutoClip (MIT): per-word highlight is done with one Dialogue event per word showing the whole group with the active
word overridden - libass has no per-glyph timeline. From MakeMyClip: keep captions out of the area that vertical feeds
cover with buttons/captions (bottom ~22%, sides ~8%).
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from ..core.schemas import CaptionItem, CaptionStyle, EditPlan, EditPlanV3, GraphicItem, Overlay, Transcript
from ..core.timebase import timeline_words, timeline_words_v3

PAUSE_MS = 700
MAX_CHARS = 26
SAFE_BOTTOM_PORTRAIT, SAFE_BOTTOM_LANDSCAPE, SAFE_TOP_PORTRAIT, SAFE_TOP_LANDSCAPE, SAFE_SIDE = 0.22, 0.08, 0.12, 0.06, 0.08

# Fallback fonts for Indic scripts when the requested font lacks Devanagari glyphs
_INDIC_FONTS = [
    "C:/Windows/Fonts/Nirmala.ttc",
    "C:/Windows/Fonts/mangal.ttf",
    "C:/Windows/Fonts/arialuni.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansDevanagari-Regular.otf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
]


def _font_has_devanagari(path: str | Path) -> bool:
    """Best-effort check: does the font file contain Devanagari glyphs? Uses fc-list if available,
    otherwise assumes True for common Indic font names."""
    p = Path(path)
    if not p.is_file():
        return False
    name = p.name.lower()
    if any(k in name for k in ("notosansdevanagari", "lohit-devanagari", "mangal", "nirmala", "arialuni")):
        return True
    fc = shutil.which("fc-list")
    if fc:
        try:
            out = subprocess.run([fc, "list", ":family", str(p)], capture_output=True, text=True, timeout=5).stdout
            return "devanagari" in out.lower() or "noto sans devanagari" in out.lower() or "lohit devanagari" in out.lower()
        except Exception:  # noqa: BLE001
            return False
    return False


def _font_for_text(font: str, text: str) -> str:
    """Return the requested font, or a Devanagari-capable fallback if the text contains
    Indic characters and the requested font may not cover them."""
    needs_deva = any("\u0900" <= ch <= "\u097F" for ch in text)
    if not needs_deva:
        return font
    if _font_has_devanagari(font):
        return font
    for cand in _INDIC_FONTS:
        if _font_has_devanagari(cand):
            return cand
    return font   # last resort: hope libass does fallback


def _ass_color(hexrgb: str, alpha: int = 0) -> str:
    r, g, b = hexrgb[1:3], hexrgb[3:5], hexrgb[5:7]
    return f"&H{alpha:02X}{b}{g}{r}"


def _ts(ms: int) -> str:
    cs = max(0, round(ms / 10))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def _clean(t: str) -> str:
    return re.sub(r"[{}\\]", "", t).replace("\n", " ").strip()


def _group(tw: list, max_words: int) -> list[list]:
    """Group words into caption groups using linguistic phrase breaks rather than character-count
    wrapping alone. Breaks occur at sentence-ending punctuation, commas, conjunctions, and
    other natural pause points, plus max_words, pause duration, clip changes, and char limit."""
    groups, cur = [], []
    for item in tw:
        w, s, e, ci = item
        if cur:
            prev = cur[-1]
            chars = sum(len(x[0].text) + 1 for x in cur) + len(w.text)
            prev_text = prev[0].text.strip()
            phrase_break = bool(re.search(r"[.!?\u0964,;:]\s*$", prev_text))
            conj_break = bool(re.match(r"^(and|but|or|so|because|although|while|when|if|then|therefore|however|moreover|furthermore|nonetheless|consequently|meanwhile|accordingly|hence|thus)\b", w.text, re.IGNORECASE))
            if (len(cur) >= max_words or s - prev[2] > PAUSE_MS or ci != prev[3] or chars > MAX_CHARS or phrase_break or conj_break):
                groups.append(cur)
                cur = []
        cur.append(item)
    if cur:
        groups.append(cur)
    return groups


def _setup(cs: CaptionStyle, profile_width: int, out_w: int, out_h: int, tw: list | None = None):
    scale = out_w / profile_width
    portrait = out_h > out_w
    size = max(16, round(cs.size * scale))
    align = {"bottom": 2, "center": 5, "top": 8}[cs.position]
    mv = {"bottom": SAFE_BOTTOM_PORTRAIT if portrait else SAFE_BOTTOM_LANDSCAPE, "center": 0.0, "top": SAFE_TOP_PORTRAIT if portrait else SAFE_TOP_LANDSCAPE}[cs.position]
    margin_v, margin_lr = int(out_h * mv), int(out_w * SAFE_SIDE)
    font = _font_for_text(cs.font, " ".join(w[0].text for w in tw) if tw else "")
    col, hi = _ass_color(cs.color), _ass_color(cs.highlight)
    black, soft = _ass_color("#000000"), _ass_color("#000000", 0x66)

    def style(name, fs, bold, border, outline, shadow, primary, outline_col, back, al=align, mv_=margin_v):
        return f"Style: {name},{cs.font},{fs},{primary},&H000000FF,{outline_col},{back},{bold},0,0,0,100,100,0,0,{border},{outline},{shadow},{al},{margin_lr},{margin_lr},{mv_},1"

    styles = {
        "clean": style("Cap", size, -1, 1, max(2, round(5 * scale)), max(1, round(2 * scale)), col, black, black),
        "pop": style("Cap", size, -1, 1, max(2, round(6 * scale)), 0, col, black, black),
        "boxed": style("Cap", size, -1, 3, max(4, round(16 * scale)), 0, col, soft, soft),
        "minimal": style("Cap", round(size * 0.78), 0, 1, max(1, round(3 * scale)), max(1, round(2 * scale)), col, black, soft),
    }
    tstyle = style("Title", round(size * 1.15), -1, 1, max(2, round(6 * scale)), 0, col, black, black, 8, int(out_h * 0.1))
    lstyle = style("Lower", round(size * 0.7), -1, 3, max(3, round(12 * scale)), 0, col, soft, soft, 2, int(out_h * 0.2))
    return scale, styles, tstyle, lstyle


def _ass_head(cs: CaptionStyle, styles: dict, tstyle: str, lstyle: str, out_w: int, out_h: int, extra: list[str] | None = None) -> str:
    style_lines = [styles[cs.preset], tstyle, lstyle, *(extra or [])]
    return (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {out_w}\nPlayResY: {out_h}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
            "[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n"
            + "\n".join(style_lines) + "\n\n[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n")


def _word_events(tw: list, cs: CaptionStyle) -> list[str]:
    events: list[str] = []
    hi = _ass_color(cs.highlight)
    groups = _group(tw, cs.max_words)
    for gi, g in enumerate(groups):
        g_end = g[-1][2] + 120
        if gi + 1 < len(groups):
            g_end = min(g_end, groups[gi + 1][0][1])
        texts = [_clean(x[0].text) for x in g]
        if cs.preset in ("clean", "minimal"):
            events.append(f"Dialogue: 0,{_ts(g[0][1])},{_ts(g_end)},Cap,,0,0,0,,{' '.join(texts)}")
            continue
        for k, (_w, s, e, _ci) in enumerate(g):
            end = g[k + 1][1] if k + 1 < len(g) else g_end
            end = max(end, s + 60)
            line = " ".join((f"{{\\c{hi}\\fscx110\\fscy110}}{t}{{\\r}}" if j == k else t) for j, t in enumerate(texts))
            events.append(f"Dialogue: 0,{_ts(s)},{_ts(end)},Cap,,0,0,0,,{line}")
    return events


def _caption_word_events(it: CaptionItem, cs: CaptionStyle) -> list[str]:
    """Karaoke events for an explicit CaptionItem: each `Word` highlighted in turn.
    Word times are item-local milliseconds (0 = the caption item starts); they are shifted onto the timeline
    by the item's start_ms. Grouping follows the given style's preset/max_words like transcript captions.
    """
    tw = [(w, it.start_ms + w.start_ms, it.start_ms + w.end_ms, 0) for w in it.words]
    tw = [x for x in tw if x[0].text.strip()]
    return _word_events(tw, cs)


def _overlay_event(o: Overlay | GraphicItem, scale: float, out_w: int, out_h: int) -> str:
    stl = "Title" if o.kind == "title" else "Lower"
    al = {"top": 8, "center": 5, "bottom": 2}[o.position]
    anchor_y = {"top": 0.10, "center": 0.50, "bottom": 0.68}[o.position]
    tags = f"\\an{al}\\pos({round(out_w / 2)},{round(out_h * anchor_y)})"
    if o.size:
        tags += f"\\fs{max(12, round(o.size * scale))}"
    if o.color:
        tags += f"\\c{_ass_color(o.color)}"
    if o.font:
        tags += f"\\fn{re.sub(r'[{}\\\\,]', '', o.font)}"
    if o.animation == "fade" and o.animation_ms:
        tags += f"\\fad({o.animation_ms},{o.animation_ms})"
    elif o.animation == "pop" and o.animation_ms:
        tags += f"\\fad({o.animation_ms // 3},{o.animation_ms // 3})\\fscx80\\fscy80\\t(0,{o.animation_ms},\\fscx100\\fscy100)"
    return f"Dialogue: 1,{_ts(o.start_ms)},{_ts(o.end_ms)},{stl},,0,0,0,,{{{tags}}}{_clean(o.text)}"


def build_ass(plan: EditPlan, transcripts: dict[str, Transcript], out_w: int, out_h: int) -> str | None:
    cs = plan.captions
    tw = []
    if cs.enabled:
        tw = timeline_words(plan, transcripts)
        if any(t.is_placeholder for t in transcripts.values()):
            tw = []
        tw = [x for x in tw if x[0].text.strip()]
    scale, styles, tstyle, lstyle = _setup(cs, plan.profile.width, out_w, out_h, tw)
    events: list[str] = []
    if cs.enabled:
        events += _word_events(tw, cs)
    for o in plan.overlays:
        events.append(_overlay_event(o, scale, out_w, out_h))
    if not events:
        return None
    return _ass_head(cs, styles, tstyle, lstyle, out_w, out_h) + "\n".join(events) + "\n"


def build_ass_v3(plan: EditPlanV3, transcripts: dict[str, Transcript], out_w: int, out_h: int) -> str | None:
    """ASS for a v3 plan: explicit caption items (on caption tracks) or transcript captions from the video track, plus
    every graphic item on non-muted graphics tracks. A caption item's `style` gets its own full ASS style line.
    Migrated 1.7 plans produce the same ASS as build_ass()."""
    cs = plan.captions
    tw = timeline_words_v3(plan, transcripts) if cs.enabled else []
    if any(t.is_placeholder for t in transcripts.values()):
        tw = []
    tw = [x for x in tw if x[0].text.strip()]
    scale, styles, tstyle, lstyle = _setup(cs, plan.profile.width, out_w, out_h, tw)
    events: list[str] = []
    extra: list[str] = []
    video_tracks = [t for t in plan.tracks if t.kind == "video"]
    main = next((t for t in video_tracks if t.id == "video"), video_tracks[0] if video_tracks else None)
    caps_all = [it for t in plan.tracks if t.kind == "caption" for it in t.items if isinstance(it, CaptionItem)]
    if caps_all:
        caps = sorted((it for t in plan.tracks if t.kind == "caption" and not t.muted
                       for it in t.items if isinstance(it, CaptionItem)), key=lambda it: (it.start_ms, it.end_ms, it.id))
        for idx, it in enumerate(caps):
            stl = "Cap"
            if it.style is not None:
                stl = f"Cap{idx}"
                st_styles = _setup(it.style, plan.profile.width, out_w, out_h)[1]
                extra.append(st_styles[it.style.preset].replace("Style: Cap,", f"Style: {stl},", 1))
            if it.words:
                events += _caption_word_events(it, it.style or cs)
            else:
                events.append(f"Dialogue: 0,{_ts(it.start_ms)},{_ts(it.end_ms)},{stl},,0,0,0,,{_clean(it.text)}")
    elif cs.enabled and not (any(t.kind == "caption" for t in plan.tracks)
                             and all(t.muted for t in plan.tracks if t.kind == "caption")):
        events += _word_events(tw, cs)
    for t in plan.tracks:
        if t.kind != "graphics" or t.muted:
            continue
        for it in t.items:
            if isinstance(it, GraphicItem):
                events.append(_overlay_event(it, scale, out_w, out_h))
    if not events:
        return None
    return _ass_head(cs, styles, tstyle, lstyle, out_w, out_h, extra) + "\n".join(events) + "\n"

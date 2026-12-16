"""Word timings -> burned-in ASS (libass) captions + overlays.

From AutoClip (MIT): per-word highlight is done with one Dialogue event per word showing the whole group with the active
word overridden - libass has no per-glyph timeline. From MakeMyClip: keep captions out of the area that vertical feeds
cover with buttons/captions (bottom ~22%, sides ~8%).
"""
from __future__ import annotations

import re

from ..core.schemas import EditPlan, Transcript
from ..core.timebase import timeline_words

PAUSE_MS = 700
MAX_CHARS = 26
SAFE_BOTTOM_PORTRAIT, SAFE_BOTTOM_LANDSCAPE, SAFE_TOP_PORTRAIT, SAFE_TOP_LANDSCAPE, SAFE_SIDE = 0.22, 0.08, 0.12, 0.06, 0.08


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
    groups, cur = [], []
    for item in tw:
        w, s, e, ci = item
        if cur:
            prev = cur[-1]
            chars = sum(len(x[0].text) + 1 for x in cur) + len(w.text)
            if len(cur) >= max_words or s - prev[2] > PAUSE_MS or ci != prev[3] or chars > MAX_CHARS or re.search(r"[.!?\u0964]$", prev[0].text):
                groups.append(cur)
                cur = []
        cur.append(item)
    if cur:
        groups.append(cur)
    return groups


def build_ass(plan: EditPlan, transcripts: dict[str, Transcript], out_w: int, out_h: int) -> str | None:
    scale = out_w / plan.profile.width
    cs = plan.captions
    portrait = out_h > out_w
    size = max(16, round(cs.size * scale))
    align = {"bottom": 2, "center": 5, "top": 8}[cs.position]
    mv = {"bottom": SAFE_BOTTOM_PORTRAIT if portrait else SAFE_BOTTOM_LANDSCAPE, "center": 0.0, "top": SAFE_TOP_PORTRAIT if portrait else SAFE_TOP_LANDSCAPE}[cs.position]
    margin_v, margin_lr = int(out_h * mv), int(out_w * SAFE_SIDE)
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
    tstyle = style("Title", round(size * 1.15), -1, 1, max(2, round(6 * scale)), 0, col, black, black, 8 if True else 8, int(out_h * 0.1))
    lstyle = style("Lower", round(size * 0.7), -1, 3, max(3, round(12 * scale)), 0, col, soft, soft, 2, int(out_h * 0.2))
    events: list[str] = []

    if cs.enabled:
        tw = timeline_words(plan, transcripts)
        if any(t.is_placeholder for t in transcripts.values()):
            tw = []
        tw = [x for x in tw if x[0].text.strip()]   # words hidden by a caption correction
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
    for o in plan.overlays:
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
        events.append(f"Dialogue: 1,{_ts(o.start_ms)},{_ts(o.end_ms)},{stl},,0,0,0,,{{{tags}}}{_clean(o.text)}")
    if not events:
        return None
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {out_w}\nPlayResY: {out_h}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
            "[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n"
            f"{styles[cs.preset]}\n{tstyle}\n{lstyle}\n\n[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n")
    return head + "\n".join(events) + "\n"

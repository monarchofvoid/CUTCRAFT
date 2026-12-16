"""Three clocks, one mapping layer.

Idea taken from TranscriptCut (MIT): *source time* (original footage, where transcripts and analysis live),
*timeline time* (what plays, after cuts/speed/transitions). The plan is the only place they meet.
All integer milliseconds.
"""
from __future__ import annotations

from dataclasses import dataclass

from .schemas import Clip, EditPlan, Transcript, Word


@dataclass(frozen=True)
class Placed:
    clip: Clip
    index: int
    tl_start_ms: int
    tl_end_ms: int
    overlap_ms: int  # how much of this clip's head overlaps the previous clip (transition)

    @property
    def length_ms(self) -> int:
        return self.tl_end_ms - self.tl_start_ms


def clip_length_ms(clip: Clip) -> int:
    return max(1, round(clip.source_ms / clip.speed))


def effective_overlap(prev: Clip | None, clip: Clip) -> int:
    """Transition overlap, bounded so it never swallows either neighbour."""
    if prev is None or clip.transition_in.kind == "cut" or clip.transition_in.duration_ms <= 0:
        return 0
    limit = min(clip_length_ms(prev), clip_length_ms(clip)) // 2
    return max(0, min(clip.transition_in.duration_ms, limit))


def layout(plan: EditPlan) -> list[Placed]:
    placed: list[Placed] = []
    cursor = 0
    prev: Clip | None = None
    for i, clip in enumerate(plan.clips):
        ov = effective_overlap(prev, clip)
        start = max(0, cursor - ov)
        end = start + clip_length_ms(clip)
        placed.append(Placed(clip, i, start, end, ov))
        cursor = end
        prev = clip
    return placed


def plan_duration_ms(plan: EditPlan) -> int:
    pl = layout(plan)
    return pl[-1].tl_end_ms if pl else 0


def source_to_timeline(p: Placed, src_ms: int) -> int:
    return p.tl_start_ms + round((src_ms - p.clip.src_in_ms) / p.clip.speed)


def timeline_to_source(p: Placed, tl_ms: int) -> int:
    return p.clip.src_in_ms + round((tl_ms - p.tl_start_ms) * p.clip.speed)


def crop_window(iw: int, ih: int, aspect: float, zoom: float) -> tuple[int, int]:
    """Largest even window of the target aspect inside the frame, divided by the zoom."""
    base_w = min(float(iw), ih * aspect)
    cw, ch = max(2, int(base_w / zoom) // 2 * 2), max(2, int(base_w / aspect / zoom) // 2 * 2)
    return min(cw, max(2, iw // 2 * 2)), min(ch, max(2, ih // 2 * 2))


def focus_at(crop, src_ms: int) -> tuple[float, float]:
    """Focus point at a source time: the static point, or linear interpolation along the crop path."""
    if not crop.path:
        return crop.focus_x, crop.focus_y
    keys = crop.path
    if src_ms <= keys[0].t_ms:
        return keys[0].focus_x, keys[0].focus_y
    if src_ms >= keys[-1].t_ms:
        return keys[-1].focus_x, keys[-1].focus_y
    for a, b in zip(keys, keys[1:]):
        if a.t_ms <= src_ms <= b.t_ms:
            r = (src_ms - a.t_ms) / max(1, b.t_ms - a.t_ms)
            return a.focus_x + (b.focus_x - a.focus_x) * r, a.focus_y + (b.focus_y - a.focus_y) * r
    return crop.focus_x, crop.focus_y


def words_for_clip(clip: Clip, transcript: Transcript | None) -> list[Word]:
    """Words whose midpoint falls inside the clip's source range (never half a word at an edge)."""
    if transcript is None:
        return []
    out = []
    for w in transcript.words:
        mid = (w.start_ms + w.end_ms) // 2
        if clip.src_in_ms <= mid < clip.src_out_ms:
            out.append(w)
    return out


def timeline_words(plan: EditPlan, transcripts: dict[str, Transcript]) -> list[tuple[Word, int, int, int]]:
    """(word, tl_start_ms, tl_end_ms, clip_index) for every spoken word that survives the edit."""
    out: list[tuple[Word, int, int, int]] = []
    fixes = {(f.asset_id, f.start_ms): f.text for f in getattr(plan, "word_fixes", [])}
    for p in layout(plan):
        for w in words_for_clip(p.clip, transcripts.get(p.clip.asset_id)):
            if fixes and (p.clip.asset_id, w.start_ms) in fixes:
                w = w.model_copy(update={"text": fixes[(p.clip.asset_id, w.start_ms)]})
            s = max(p.tl_start_ms, source_to_timeline(p, max(w.start_ms, p.clip.src_in_ms)))
            e = min(p.tl_end_ms, source_to_timeline(p, min(w.end_ms, p.clip.src_out_ms)))
            if e > s:
                out.append((w, s, e, p.index))
    return out

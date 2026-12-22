"""Three clocks, one mapping layer.

Idea taken from TranscriptCut (MIT): *source time* (original footage, where transcripts and analysis live),
*timeline time* (what plays, after cuts/speed/transitions). The plan is the only place they meet.
All integer milliseconds.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Union

from .schemas import (
    AdjustmentItem, CaptionItem, Clip, ClipItem, EditPlan, EditPlanV3, GraphicItem, Keyframe, SoundTrackItem,
    Transcript, Word,
)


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
    speed = clip.speed
    if speed <= 0:
        # freeze frame: the whole source range is held at one frame
        return max(1, clip.source_ms)
    return max(1, round(clip.source_ms / speed))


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


def plan_duration_ms(plan: Union[EditPlan, EditPlanV3]) -> int:
    if isinstance(plan, EditPlanV3):
        return max((p.tl_end_ms for p in layout_v3(plan)), default=0)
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


# ----------------------------------------------------------------------------- data model v3 placement (plan section 5)
@dataclass(frozen=True)
class PlacedItem:
    track_id: str
    track_kind: str
    item: object  # one of the typed track items in core/schemas.py
    index: int  # position inside its track
    tl_start_ms: int
    tl_end_ms: int
    overlap_ms: int = 0  # video transitions only; how much of the item's head overlaps the previous clip

    @property
    def length_ms(self) -> int:
        return self.tl_end_ms - self.tl_start_ms


def _explicit_span(item) -> tuple[int, int]:
    if isinstance(item, SoundTrackItem):
        return item.start_ms, item.start_ms + item.duration_ms
    return item.start_ms, item.end_ms


def layout_v3(plan: EditPlanV3) -> list[PlacedItem]:
    """Per-track placement for v3 plans, in track order then item order.

    The video track ripples like v1.7 `layout()` (clips back to back, transition overlap bounded by both
    neighbours). Items that carry their own timeline times (captions, graphics, sounds, adjustments) are placed as
    given. Video-track adjustments do not move the ripple cursor.
    """
    out: list[PlacedItem] = []
    for track in plan.tracks:
        cursor, prev = 0, None
        for i, item in enumerate(track.items):
            if track.kind == "video" and isinstance(item, ClipItem):
                ov = effective_overlap(prev, item)
                start = max(0, cursor - ov)
                end = start + clip_length_ms(item)
                out.append(PlacedItem(track.id, track.kind, item, i, start, end, ov))
                cursor, prev = end, item
            else:
                start, end = _explicit_span(item)
                out.append(PlacedItem(track.id, track.kind, item, i, start, end))
    return out


def prop_value(prop: Union[float, list[Keyframe]], t_ms: int) -> float:
    """Value of a transform/keyframe property at item-local time `t_ms`. A keyframe's ease shapes the segment that
    starts on it; `hold` keeps the left value until the next keyframe."""
    if not isinstance(prop, list):
        return float(prop)
    keys = sorted(prop, key=lambda k: k.t_ms)
    if t_ms <= keys[0].t_ms:
        return keys[0].value
    if t_ms >= keys[-1].t_ms:
        return keys[-1].value
    for a, b in zip(keys, keys[1:]):
        if a.t_ms <= t_ms <= b.t_ms:
            r = (t_ms - a.t_ms) / max(1, b.t_ms - a.t_ms)
            if a.ease == "hold":
                return a.value
            if a.ease == "ease_in":
                r = r * r
            elif a.ease == "ease_out":
                r = 1.0 - (1.0 - r) ** 2
            elif a.ease == "ease_in_out":
                r = r * r * (3.0 - 2.0 * r)
            return a.value + (b.value - a.value) * r
    return keys[-1].value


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


def timeline_words_v3(plan: EditPlanV3, transcripts: dict[str, Transcript]) -> list[tuple[Word, int, int, int]]:
    """v3 counterpart of timeline_words: uses the clips placed on video tracks (source time maps through the same
    frame-accurate rounding as the legacy layout)."""
    out: list[tuple[Word, int, int, int]] = []
    fixes = {(f.asset_id, f.start_ms): f.text for f in getattr(plan, "word_fixes", [])}
    video_tracks = [t for t in plan.tracks if t.kind == "video"]
    main = next((t for t in video_tracks if t.id == "video"), video_tracks[0] if video_tracks else None)
    ci = 0
    for p in layout_v3(plan):
        if main is None or p.track_id != main.id or not isinstance(p.item, ClipItem):
            continue
        clip = p.item
        for w in words_for_clip(clip, transcripts.get(clip.asset_id)):
            if fixes and (clip.asset_id, w.start_ms) in fixes:
                w = w.model_copy(update={"text": fixes[(clip.asset_id, w.start_ms)]})
            s = max(p.tl_start_ms, p.tl_start_ms + round((max(w.start_ms, clip.src_in_ms) - clip.src_in_ms) / clip.speed))
            e = min(p.tl_end_ms, p.tl_start_ms + round((min(w.end_ms, clip.src_out_ms) - clip.src_in_ms) / clip.speed))
            if e > s:
                out.append((w, s, e, ci))
        ci += 1
    return out

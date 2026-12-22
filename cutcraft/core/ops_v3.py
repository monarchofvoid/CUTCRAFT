"""Track-aware editing ops for data model v3 (plan section 5.2 'Ops').

v3 is the default data model; legacy ops reach v3 plans through a lossless bridge.
The same strict, typed params and same rule apply: the model requests an op,
deterministic code validates and applies it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Literal, Optional

from pydantic import Field

from .ops import OpContext, OpError, P
from .schemas import (
    AdjustmentItem, CaptionItem, CaptionStyle, ClipItem, EditPlanV3, GraphicItem, Keyframe, Lock, Marker, ScopeRef,
    SoundTrackItem, Track, TrackKind, Transform, Word,
)
from .store import new_id
from .timebase import layout_v3, plan_duration_ms
from .txn import find_lock_violations_v3, find_soft_lock_violations_v3, _v3_lookup


@dataclass
class ToolV3:
    name: str
    params: type[P]
    fn: Callable[[EditPlanV3, P, OpContext], str]
    doc: str
    targets: Callable[[P], list[str]] = lambda p: []


V3_REGISTRY: dict[str, ToolV3] = {}


def tool_v3(name: str, params: type[P], doc: str, targets: Callable[[P], list[str]] | None = None):
    def deco(fn):
        V3_REGISTRY[name] = ToolV3(name, params, fn, doc, targets or (lambda p: []))
        return fn
    return deco


_FIT: dict[str, tuple[type, ...]] = {
    "video": (ClipItem, AdjustmentItem),
    "graphics": (GraphicItem, AdjustmentItem),
    "caption": (CaptionItem,),
    "audio": (SoundTrackItem, AdjustmentItem),
    "music": (SoundTrackItem, AdjustmentItem),
    "sfx": (SoundTrackItem, AdjustmentItem),
}


def _find(plan: EditPlanV3, item_id: str) -> tuple[int, int, Track, object]:
    for ti, t in enumerate(plan.tracks):
        for ii, it in enumerate(t.items):
            if it.id == item_id:
                return ti, ii, t, it
    raise OpError(f"no item with id {item_id}")


def _asset(ctx: OpContext, asset_id: str):
    a = ctx.assets.get(asset_id)
    if not a:
        raise OpError(f"unknown asset {asset_id}")
    return a


def _explicit(item, delta: int):
    """Shift an explicitly-timed item; clips have no explicit time and never shift."""
    if isinstance(item, ClipItem) or delta == 0:
        return item
    start = max(0, item.start_ms + delta)
    d = start - item.start_ms
    if isinstance(item, SoundTrackItem):
        return item.model_copy(update={"start_ms": start})
    return item.model_copy(update={"start_ms": start, "end_ms": item.end_ms + d})


class AddTrack(P):
    id: str = Field(min_length=1, max_length=40)
    kind: TrackKind
    at: Optional[int] = Field(default=None, ge=0)


class MoveItem(P):
    item_id: str
    to_track: str
    to_index: Optional[int] = Field(default=None, ge=0)


class RippleDelete(P):
    item_id: str


class RollEdit(P):
    """Move the cut after `clip_id` by `delta_ms` (positive = left clip longer, right clip shorter)."""

    clip_id: str
    delta_ms: int = Field(ge=-600_000, le=600_000)


class SlipClip(P):
    """Change the source range a clip shows without moving it or changing its length."""

    clip_id: str
    delta_ms: int = Field(ge=-600_000, le=600_000)


class SlideClip(P):
    """Move a clip in the timeline by trimming its two neighbours; total duration is unchanged."""

    clip_id: str
    delta_ms: int = Field(ge=-600_000, le=600_000)


class SetKeyframe(P):
    clip_id: str
    property: Literal["speed", "x", "y", "scale", "rotation", "opacity"]
    t_ms: int = Field(ge=0)
    value: Optional[float] = None  # None removes the keyframe at t_ms
    ease: Literal["linear", "ease_in", "ease_out", "ease_in_out", "hold"] = "linear"


class SetTransform(P):
    clip_id: str
    x: Optional[float | list[Keyframe]] = None
    y: Optional[float | list[Keyframe]] = None
    scale: Optional[float | list[Keyframe]] = None
    rotation: Optional[float | list[Keyframe]] = None
    opacity: Optional[float | list[Keyframe]] = None


class AddGraphic(P):
    text: str = Field(min_length=1, max_length=120)
    kind: Literal["title", "lower_third"] = "title"
    start_ms: int = Field(ge=0)
    duration_ms: int = Field(ge=100, le=15_000)
    position: Optional[Literal["top", "center", "bottom"]] = None
    size: int = Field(default=0, ge=0, le=240)
    color: Optional[str] = None
    font: Optional[str] = Field(default=None, max_length=40)
    animation: Literal["none", "fade", "pop"] = "fade"
    animation_ms: int = Field(default=180, ge=0, le=1500)
    track_id: str = "titles"


class AddCaptionItem(P):
    text: str = Field(min_length=1, max_length=500)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    words: list[Word] = Field(default_factory=list)
    style: Optional[CaptionStyle] = None
    track_id: str = "captions"


class AddMarker(P):
    t_ms: int = Field(ge=0)
    label: str = Field(default="", max_length=200)
    kind: Literal["ai_note", "beat", "review", "user"] = "user"


class RemoveMarker(P):
    marker_id: str


class AddLockV3(P):
    scope: dict
    reason: str = Field(default="", max_length=120)


class RemoveLockV3(P):
    lock_id: str


def _p_add_lock_v3(plan: EditPlanV3, p: AddLockV3, ctx: OpContext) -> str:
    try:
        sc = ScopeRef.model_validate(p.scope)
    except Exception as e:
        from .ops import _short
        raise OpError(f"bad scope: {_short(e)}") from e
    if sc.kind not in ("whole", "time_range", "clip", "track", "element"):
        raise OpError(f"a lock cannot cover a '{sc.kind}' scope")
    plan.locks.append(Lock(id=new_id("lock"), scope=sc, reason=p.reason, created=__import__("time").time()))
    return f"locked {sc.label()} for AI"


def _p_remove_lock_v3(plan: EditPlanV3, p: RemoveLockV3, ctx: OpContext) -> str:
    n = len(plan.locks)
    plan.locks = [x for x in plan.locks if x.id != p.lock_id]
    if len(plan.locks) == n:
        raise OpError(f"no lock {p.lock_id}")
    return "lock removed"


def _mark_provenance_v3(old: EditPlanV3, new: EditPlanV3, ctx: OpContext) -> EditPlanV3:
    """Record who touched each changed item (user_touched on human ops; actor/agent/run_id on AI ops).
    Enforcement of these soft locks happens in R1.6; this only records the provenance."""
    actor = ctx.actor
    touched = actor == "user"
    oi = _v3_lookup(old)
    new_tracks = []
    for t in new.tracks:
        items = []
        old_track = next((ot for ot in old.tracks if ot.id == t.id), None)
        old_order = [it.id for it in old_track.items] if old_track else []
        for new_idx, it in enumerate(t.items):
            prov = getattr(it, "provenance", None)
            if prov is None:
                items.append(it)
                continue
            prev = oi.get(it.id)
            changed = prev is None or prev[0] != t.id or prev[1].model_dump() != it.model_dump()
            # also detect reordering within the track (item moved to a different position)
            if not changed and old_track is not None:
                try:
                    old_idx = old_order.index(it.id)
                except ValueError:
                    old_idx = -1
                if old_idx != new_idx:
                    changed = True
            if changed:
                prov = prov.model_copy(update={"actor": "user" if actor == "user" else "ai",
                                               "user_touched": touched})
                if actor == "ai":
                    if ctx.agent_id:
                        prov = prov.model_copy(update={"agent": ctx.agent_id})
                    if ctx.run_id:
                        prov = prov.model_copy(update={"run_id": ctx.run_id})
                it = it.model_copy(update={"provenance": prov})
            items.append(it)
        new_tracks.append(t.model_copy(update={"items": items}))
    return new.model_copy(update={"tracks": new_tracks})


def _p_add_track(plan: EditPlanV3, p: AddTrack, ctx: OpContext) -> str:
    if not p.id.replace("_", "").isalnum() or not (p.id[0].isalpha() or p.id[0] == "_"):
        raise OpError("track id must start with a letter or underscore and use letters, digits or _")
    if any(t.id == p.id for t in plan.tracks):
        raise OpError(f"track {p.id} already exists")
    tr = Track(id=p.id, kind=p.kind)
    at = len(plan.tracks) if p.at is None else min(p.at, len(plan.tracks))
    plan.tracks = plan.tracks[:at] + [tr] + plan.tracks[at:]
    return f"added {p.kind} track {p.id}"


def _p_move_item(plan: EditPlanV3, p: MoveItem, ctx: OpContext) -> str:
    ti, ii, t, it = _find(plan, p.item_id)
    dest = next((x for x in plan.tracks if x.id == p.to_track), None)
    if dest is None:
        raise OpError(f"no track with id {p.to_track}")
    if not isinstance(it, _FIT[dest.kind]):
        raise OpError(f"{getattr(it, 'item_type', 'item')} {it.id} cannot go on a {dest.kind} track")
    if dest.id == t.id:
        rest = [x for x in t.items if x.id != it.id]
        at = len(rest) if p.to_index is None else min(p.to_index, len(rest))
        plan.tracks[ti] = t.model_copy(update={"items": rest[:at] + [it] + rest[at:]})
        return f"moved item {it.id[-6:]} within track {dest.id}"
    plan.tracks[ti] = t.model_copy(update={"items": [x for x in t.items if x.id != it.id]})
    di = next(i for i, x in enumerate(plan.tracks) if x.id == dest.id)
    new_items = list(plan.tracks[di].items)
    at = len(new_items) if p.to_index is None else min(p.to_index, len(new_items))
    new_items.insert(at, it)
    plan.tracks[di] = plan.tracks[di].model_copy(update={"items": new_items})
    return f"moved item {it.id[-6:]} to track {dest.id}"


def _p_ripple_delete(plan: EditPlanV3, p: RippleDelete, ctx: OpContext) -> str:
    placed = next((x for x in layout_v3(plan) if x.item.id == p.item_id), None)
    if placed is None:
        raise OpError(f"no item with id {p.item_id}")
    ti, ii, t, it = _find(plan, p.item_id)
    rest: list = []
    for i, x in enumerate(t.items):
        if i == ii:
            continue
        if not isinstance(x, ClipItem) and x.start_ms >= placed.tl_end_ms:
            x = _explicit(x, -placed.length_ms)
        rest.append(x)
    plan.tracks[ti] = t.model_copy(update={"items": rest})
    return f"ripple-deleted {placed.item.item_type} {p.item_id[-6:]} ({placed.length_ms} ms)"


def _clip_pair(plan: EditPlanV3, clip_id: str) -> tuple[int, int, Track, ClipItem]:
    ti, ii, t, it = _find(plan, clip_id)
    if t.kind != "video" or not isinstance(it, ClipItem):
        raise OpError(f"{clip_id} is not a clip on a video track")
    return ti, ii, t, it


def _next_clip(track: Track, after: int) -> tuple[int, ClipItem] | None:
    for i in range(after + 1, len(track.items)):
        if isinstance(track.items[i], ClipItem):
            return i, track.items[i]
    return None


def _prev_clip(track: Track, before: int) -> tuple[int, ClipItem] | None:
    for i in range(before - 1, -1, -1):
        if isinstance(track.items[i], ClipItem):
            return i, track.items[i]
    return None


def _p_roll_edit(plan: EditPlanV3, p: RollEdit, ctx: OpContext) -> str:
    if p.delta_ms == 0:
        raise OpError("delta_ms must not be 0")
    ti, ii, t, left = _clip_pair(plan, p.clip_id)
    nxt = _next_clip(t, ii)
    if nxt is None:
        raise OpError(f"clip {p.clip_id} has no following clip to roll against")
    ni, right = nxt
    items = list(t.items)
    items[ii] = left.model_copy(update={"src_out_ms": left.src_out_ms + p.delta_ms})
    items[ni] = right.model_copy(update={"src_in_ms": right.src_in_ms + p.delta_ms})
    plan.tracks[ti] = t.model_copy(update={"items": items})
    return f"rolled cut after {p.clip_id[-6:]} by {p.delta_ms:+d} ms"


def _p_slip_clip(plan: EditPlanV3, p: SlipClip, ctx: OpContext) -> str:
    ti, ii, t, c = _clip_pair(plan, p.clip_id)
    a = _asset(ctx, c.asset_id)
    new_in, new_out = c.src_in_ms + p.delta_ms, c.src_out_ms + p.delta_ms
    if new_in < 0 or new_out > a.duration_ms:
        raise OpError(f"slip would leave the source ({new_in}..{new_out} ms, source is {a.duration_ms} ms)")
    items = list(t.items)
    items[ii] = c.model_copy(update={"src_in_ms": new_in, "src_out_ms": new_out})
    plan.tracks[ti] = t.model_copy(update={"items": items})
    return f"slipped clip {p.clip_id[-6:]} by {p.delta_ms:+d} ms"


def _p_slide_clip(plan: EditPlanV3, p: SlideClip, ctx: OpContext) -> str:
    if p.delta_ms == 0:
        raise OpError("delta_ms must not be 0")
    ti, ii, t, c = _clip_pair(plan, p.clip_id)
    prev, nxt = _prev_clip(t, ii), _next_clip(t, ii)
    if prev is None or nxt is None:
        raise OpError(f"clip {p.clip_id} needs a clip on both sides to slide")
    pi, pc = prev
    ni, nc = nxt
    items = list(t.items)
    items[pi] = pc.model_copy(update={"src_out_ms": pc.src_out_ms + p.delta_ms})
    items[ni] = nc.model_copy(update={"src_in_ms": nc.src_in_ms + p.delta_ms})
    plan.tracks[ti] = t.model_copy(update={"items": items})
    return f"slid clip {p.clip_id[-6:]} by {p.delta_ms:+d} ms"


def _p_set_keyframe(plan: EditPlanV3, p: SetKeyframe, ctx: OpContext) -> str:
    ti, ii, t, c = _clip_pair(plan, p.clip_id)
    if p.property == "speed":
        keys: list[Keyframe] = []
        if c.speed_curve is None:
            keys.append(Keyframe(t_ms=0, value=float(c.speed), ease="linear"))
        elif isinstance(c.speed_curve, list):
            keys = [Keyframe.model_validate(k) for k in c.speed_curve]
        else:
            keys.append(Keyframe(t_ms=0, value=float(c.speed_curve), ease="linear"))
        if p.value is None:
            before = len(keys)
            keys = [k for k in keys if k.t_ms != p.t_ms]
            if len(keys) == before:
                raise OpError(f"no speed keyframe at {p.t_ms} ms")
            if not keys:
                raise OpError("cannot remove the last speed keyframe; set a constant speed with set_speed")
        else:
            if not math.isfinite(p.value):
                raise OpError("keyframe value must be finite")
            v = max(0.001, min(4.0, float(p.value)))
            keys = [k for k in keys if k.t_ms != p.t_ms]
            keys.append(Keyframe(t_ms=p.t_ms, value=v, ease=p.ease))
            keys.sort(key=lambda k: k.t_ms)
        items = list(t.items)
        items[ii] = c.model_copy(update={"speed_curve": keys})
        plan.tracks[ti] = t.model_copy(update={"items": items})
        return (f"removed speed keyframe at {p.t_ms} ms from clip {p.clip_id[-6:]}" if p.value is None
                else f"set speed keyframe at {p.t_ms} ms to {v if p.value is not None else p.value:g} on clip {p.clip_id[-6:]}")
    cur = getattr(c.transform, p.property)
    if p.value is None:
        if not isinstance(cur, list):
            raise OpError(f"{p.property} has no keyframes")
        keys = [k for k in cur if k.t_ms != p.t_ms]
        if len(keys) == len(cur):
            raise OpError(f"no keyframe on {p.property} at {p.t_ms} ms")
        if not keys:
            raise OpError("cannot remove the last keyframe; set a constant value with set_transform")
    else:
        if not math.isfinite(p.value):
            raise OpError("keyframe value must be finite")
        if isinstance(cur, list):
            keys = [k for k in cur if k.t_ms != p.t_ms]
        elif p.t_ms == 0:
            keys = []
        else:
            keys = [Keyframe(t_ms=0, value=float(cur))]
        keys.append(Keyframe(t_ms=p.t_ms, value=p.value, ease=p.ease))
        keys.sort(key=lambda k: k.t_ms)
    tr = Transform.model_validate({**c.transform.model_dump(), p.property: keys})
    items = list(t.items)
    items[ii] = c.model_copy(update={"transform": tr})
    plan.tracks[ti] = t.model_copy(update={"items": items})
    return (f"removed {p.property} keyframe at {p.t_ms} ms from clip {p.clip_id[-6:]}" if p.value is None
            else f"set {p.property} keyframe at {p.t_ms} ms to {p.value:g} on clip {p.clip_id[-6:]}")


def _p_set_transform(plan: EditPlanV3, p: SetTransform, ctx: OpContext) -> str:
    ti, ii, t, c = _clip_pair(plan, p.clip_id)
    upd = {k: getattr(p, k) for k in ("x", "y", "scale", "rotation", "opacity") if getattr(p, k) is not None}
    if not upd:
        raise OpError("nothing to set")
    tr = Transform.model_validate({**c.transform.model_dump(), **upd})
    items = list(t.items)
    items[ii] = c.model_copy(update={"transform": tr})
    plan.tracks[ti] = t.model_copy(update={"items": items})
    return f"set transform on clip {p.clip_id[-6:]}: {', '.join(sorted(upd))}"


def _graphic_track(plan: EditPlanV3, track_id: str) -> tuple[int, Track]:
    i = next((i for i, t in enumerate(plan.tracks) if t.id == track_id), None)
    if i is None:
        raise OpError(f"no track with id {track_id}")
    if plan.tracks[i].kind != "graphics":
        raise OpError(f"track {track_id} is not a graphics track")
    return i, plan.tracks[i]


def _p_add_graphic(plan: EditPlanV3, p: AddGraphic, ctx: OpContext) -> str:
    ti, t = _graphic_track(plan, p.track_id)
    if p.duration_ms < 1:
        raise OpError("duration_ms must be positive")
    item = GraphicItem(id=new_id("ov"), kind=p.kind, text=p.text, start_ms=p.start_ms, end_ms=p.start_ms + p.duration_ms,
                       position=p.position or ("bottom" if p.kind == "lower_third" else "top"), size=p.size, color=p.color,
                       font=p.font, animation=p.animation, animation_ms=p.animation_ms)
    items = sorted([*t.items, item], key=lambda x: x.start_ms)
    plan.tracks[ti] = t.model_copy(update={"items": items})
    return f"added {p.kind} '{p.text[:30]}' at {p.start_ms / 1000:.1f}s"


def _p_add_caption_item(plan: EditPlanV3, p: AddCaptionItem, ctx: OpContext) -> str:
    i = next((i for i, t in enumerate(plan.tracks) if t.id == p.track_id), None)
    if i is None:
        raise OpError(f"no track with id {p.track_id}")
    t = plan.tracks[i]
    if t.kind != "caption":
        raise OpError(f"track {p.track_id} is not a caption track")
    if p.end_ms <= p.start_ms:
        raise OpError("end_ms must be after start_ms")
    item = CaptionItem(id=new_id("cap"), text=p.text, start_ms=p.start_ms, end_ms=p.end_ms, words=p.words or [],
                       style=p.style)
    items = sorted([*t.items, item], key=lambda x: x.start_ms)
    plan.tracks[i] = t.model_copy(update={"items": items})
    return f"added caption '{p.text[:30]}' at {p.start_ms / 1000:.1f}s"


def _p_add_marker(plan: EditPlanV3, p: AddMarker, ctx: OpContext) -> str:
    if p.t_ms < 0:
        raise OpError("t_ms must be >= 0")
    m = Marker(id=new_id("mk"), t_ms=p.t_ms, label=p.label, kind=p.kind)
    plan.markers = sorted([*plan.markers, m], key=lambda x: x.t_ms)
    return f"added {p.kind} marker at {p.t_ms / 1000:.1f}s"


def _p_remove_marker(plan: EditPlanV3, p: RemoveMarker, ctx: OpContext) -> str:
    n = len(plan.markers)
    plan.markers = [m for m in plan.markers if m.id != p.marker_id]
    if len(plan.markers) == n:
        raise OpError(f"no marker {p.marker_id}")
    return "marker removed"


for _name, _params, _fn, _doc, _targets in [
    ("add_track", AddTrack, _p_add_track, "Add an empty track (video, audio, caption, graphics, music or sfx).", lambda p: []),
    ("move_item", MoveItem, _p_move_item, "Move an item to a track and position", lambda p: [p.item_id]),
    ("ripple_delete", RippleDelete, _p_ripple_delete, "Delete an item and close the gap on its track", lambda p: [p.item_id]),
    ("roll_edit", RollEdit, _p_roll_edit, "Move a cut between adjacent clips, keeping the left clip's head and right clip's tail", lambda p: [p.clip_id]),
    ("slip_clip", SlipClip, _p_slip_clip, "Change which source range a clip shows without moving it", lambda p: [p.clip_id]),
    ("slide_clip", SlideClip, _p_slide_clip, "Move a clip in the timeline by trimming its neighbours", lambda p: [p.clip_id]),
    ("set_keyframe", SetKeyframe, _p_set_keyframe, "Set or remove a transform keyframe (item-local ms) on a clip", lambda p: [p.clip_id]),
    ("set_transform", SetTransform, _p_set_transform, "Set a clip's transform constants or keyframed properties", lambda p: [p.clip_id]),
    ("add_graphic", AddGraphic, _p_add_graphic, "Add a title or lower third to a graphics track", lambda p: []),
    ("add_caption_item", AddCaptionItem, _p_add_caption_item, "Add a caption item to a caption track", lambda p: []),
    ("add_marker", AddMarker, _p_add_marker, "Add a timeline marker (note, beat, review flag or user marker)", lambda p: []),
    ("remove_marker", RemoveMarker, _p_remove_marker, "Remove a timeline marker by its id.", lambda p: []),
    ("add_lock", AddLockV3, _p_add_lock_v3, "Lock a scope (clip, time range, track, element or whole plan) for AI.", lambda p: []),
    ("remove_lock", RemoveLockV3, _p_remove_lock_v3, "Remove a lock by its id.", lambda p: []),
]:
    V3_REGISTRY[_name] = ToolV3(_name, _params, _fn, _doc, _targets)


# ----------------------------------------------------------------------------- validation / execution
def validate_plan_v3(plan: EditPlanV3, ctx: OpContext) -> list[str]:
    warnings: list[str] = []
    clips: list[ClipItem] = []
    for t in plan.tracks:
        for it in t.items:
            if isinstance(it, ClipItem):
                clips.append(it)
            if isinstance(it, (ClipItem, SoundTrackItem)):
                a = ctx.assets.get(it.asset_id)
                if a is None:
                    raise OpError(f"item {it.id} references unknown asset {it.asset_id}")
                if isinstance(it, ClipItem) and it.src_out_ms > a.duration_ms + 50:
                    raise OpError(f"clip {it.id} runs past the end of its source ({it.src_out_ms} > {a.duration_ms} ms)")
    if plan.audio.music_asset_id and plan.audio.music_asset_id not in ctx.assets:
        raise OpError("music asset missing")
    if clips and any(t.is_placeholder for t in ctx.transcripts.values()):
        warnings.append("No real transcript: clips were chosen from audio energy only. Install faster-whisper or import a transcript for story-aware edits.")
    dur = plan_duration_ms(plan)
    if clips and not (3_000 <= dur <= 185_000):
        warnings.append(f"output length {dur / 1000:.1f}s is outside the usual 3-180 s short-form range")
    target = plan.brief.target_duration_s * 1000
    if clips and abs(dur - target) > max(5000, target * 0.35):
        warnings.append(f"output length {dur / 1000:.1f}s is far from the {plan.brief.target_duration_s}s target")
    return warnings


def catalog_v3() -> list[dict]:
    return [{"tool": t.name, "description": t.doc, "params": t.params.model_json_schema().get("properties", {})} for t in V3_REGISTRY.values()]


def execute_v3(plan: EditPlanV3, name: str, params: dict, ctx: OpContext) -> tuple[EditPlanV3, str, list[str]]:
    t = V3_REGISTRY.get(name)
    if not t:
        raise OpError(f"unknown tool '{name}'. Available: {', '.join(sorted(V3_REGISTRY))}")
    try:
        p = t.params.model_validate(params)
    except Exception as e:
        from .ops import _short
        raise OpError(f"bad parameters for {name}: {_short(e)}") from e
    new = plan.model_copy(deep=True)
    msg = t.fn(new, p, ctx)
    if ctx.actor == "ai":
        # Soft locks: AI cannot modify items the user has touched (user_touched provenance).
        soft = find_soft_lock_violations_v3(plan, new, ctx.actor)
        if soft:
            raise OpError("; ".join(soft[:3]))
        # Hard locks: user-set locks via add_lock/remove_lock.
        bad = find_lock_violations_v3(plan, new)
        if bad:
            raise OpError("; ".join(bad[:3]))
    new = _mark_provenance_v3(plan, new, ctx)
    try:
        new = EditPlanV3.model_validate(new.model_dump())
    except Exception as e:
        from .ops import _short
        raise OpError(f"{name} produced an invalid plan: {_short(e)}") from e
    warnings = validate_plan_v3(new, ctx)
    new.warnings = warnings
    return new, msg, warnings

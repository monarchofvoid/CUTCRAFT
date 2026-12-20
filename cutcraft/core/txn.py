"""Atomic op batches for agents (plan 6.1).

  * all-or-nothing: a batch is applied to a COPY; nothing is persisted unless every op validates;
  * proposal mode: the same function is the dry run - `plan_diff()` turns old/new into a reviewable summary;
  * tool belt: an agent may only call ops listed in its manifest;
  * scope-aware locks: whatever a lock covers must come out of the batch byte-for-byte unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import ops
from .contracts import AppliedOp
from .migrations import legacy_from_v3, migrate_plan_v3
from .ops import OpContext, OpError, ToolBeltViolation
from .schemas import EditPlan, EditPlanV3
from .timebase import layout, layout_v3


class LockViolation(OpError):
    """A batch would change something the user locked."""


class BatchError(OpError):
    def __init__(self, index: int, tool: str, message: str):
        super().__init__(f"op {index + 1} ({tool}) rejected: {message}")
        self.index, self.tool, self.reason = index, tool, message


@dataclass
class BatchResult:
    plan: EditPlan | EditPlanV3
    applied: list[AppliedOp] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    diff: list[str] = field(default_factory=list)


# ----------------------------------------------------------------------------- unified dispatch
def execute_one(plan, name: str, params: dict, ctx: OpContext):
    """Apply one named op to a copy of the plan. Legacy plans use ops.execute; v3 plans route v3 ops
    through execute_v3 and legacy ops through a lossless bridge (v3-only content is preserved for
    plans that can be represented in 1.7; otherwise an OpError is raised)."""
    if isinstance(plan, EditPlanV3):
        from .ops_v3 import V3_REGISTRY, execute_v3
        if name in V3_REGISTRY:
            return execute_v3(plan, name, params, ctx)
        return _legacy_op_on_v3(plan, name, params, ctx)
    return ops.execute(plan, name, params, ctx)


def _legacy_op_on_v3(plan: EditPlanV3, name: str, params: dict, ctx: OpContext):
    """Bridge a legacy op onto a v3 plan via the 1.7 compatibility view. Lossless for plans whose
    v3-only fields are all default (migrated 1.7 plans); refuses plans with real v3-only content so
    nothing is silently dropped."""
    try:
        legacy = EditPlan.model_validate(legacy_from_v3(plan.model_dump()))
    except ValueError as e:
        raise OpError(f"legacy op '{name}' cannot run on this v3 plan: {e}") from e
    new_legacy, msg, warnings = ops.execute(legacy, name, params, ctx)
    v3_dict, _ = migrate_plan_v3(new_legacy.model_dump())
    new = EditPlanV3.model_validate(v3_dict)
    if ctx.actor == "ai":
        soft = find_soft_lock_violations_v3(plan, new, ctx.actor)
        if soft:
            raise OpError("; ".join(soft[:3]))
    from .ops_v3 import _mark_provenance_v3
    new = _mark_provenance_v3(plan, new, ctx)
    new.warnings = warnings
    return new, msg, warnings


# ------------------------------------------------------------------ diff
def _by_id(items) -> dict:
    return {x.id: x for x in items}


def changed_ids(old, new: EditPlan) -> list[str]:
    """Ids of clips / sounds / overlays added, removed or modified (position changes of clips count)."""
    if isinstance(new, EditPlanV3):
        return changed_ids_v3(old, new)
    out: list[str] = []
    for a, b in ((old.clips, new.clips), (old.sounds, new.sounds), (old.overlays, new.overlays)):
        oa, nb = _by_id(a), _by_id(b)
        out += [i for i in nb if i not in oa or nb[i].model_dump() != oa[i].model_dump()]
        out += [i for i in oa if i not in nb]
    if [c.id for c in old.clips] != [c.id for c in new.clips]:
        out += [c.id for c in new.clips if c.id in {x.id for x in old.clips}]  # reordered
    return list(dict.fromkeys(out))


def plan_diff(old, new: EditPlan) -> list[str]:
    """Human-readable summary of what a batch would change (shown to the user in review_before mode)."""
    if isinstance(new, EditPlanV3):
        return plan_diff_v3(old, new)
    lines: list[str] = []
    oc, nc = _by_id(old.clips), _by_id(new.clips)
    added, removed = [i for i in nc if i not in oc], [i for i in oc if i not in nc]
    if added:
        lines.append(f"adds {len(added)} clip{'s' if len(added) != 1 else ''}")
    if removed:
        lines.append(f"removes {len(removed)} clip{'s' if len(removed) != 1 else ''}")
    for i, c in nc.items():
        if i in oc and c.model_dump() != oc[i].model_dump():
            o = oc[i]
            what = [k for k in ("src_in_ms", "src_out_ms", "speed", "fx", "gain_db", "muted", "fade_in_ms", "fade_out_ms") if getattr(o, k) != getattr(c, k)]
            if o.crop != c.crop:
                what.append("framing")
            if o.transition_in != c.transition_in:
                what.append("transition")
            lines.append(f"changes clip {i[-4:]}: {', '.join(what) or 'details'}")
    ids_old, ids_new = [c.id for c in old.clips if c.id in nc], [c.id for c in new.clips if c.id in oc]
    if ids_old != ids_new:
        lines.append("reorders clips")
    if old.captions != new.captions:
        lines.append("changes caption style")
    if old.audio != new.audio:
        lines.append("changes the audio mix")
    if len(new.sounds) != len(old.sounds):
        lines.append(f"{'adds' if len(new.sounds) > len(old.sounds) else 'removes'} {abs(len(new.sounds) - len(old.sounds))} sound(s)")
    if len(new.overlays) != len(old.overlays):
        lines.append(f"{'adds' if len(new.overlays) > len(old.overlays) else 'removes'} {abs(len(new.overlays) - len(old.overlays))} title(s)")
    if old.title != new.title:
        lines.append(f"sets the title to '{new.title}'")
    if old.brief != new.brief:
        lines.append("sets a new brief")
    return lines


def changed_ids_v3(old: EditPlanV3, new: EditPlanV3) -> list[str]:
    oi, ni = _v3_lookup(old), _v3_lookup(new)
    out: list[str] = []
    for iid in ni:
        if iid not in oi or oi[iid][0] != ni[iid][0] or oi[iid][1].model_dump() != ni[iid][1].model_dump():
            out.append(iid)
    for iid in oi:
        if iid not in ni:
            out.append(iid)
    if [t.id for t in old.tracks] != [t.id for t in new.tracks]:
        out += [t.id for t in new.tracks]
    return list(dict.fromkeys(out))


def plan_diff_v3(old: EditPlanV3, new: EditPlanV3) -> list[str]:
    oi, ni = _v3_lookup(old), _v3_lookup(new)
    op_, np_ = _v3_placed(old), _v3_placed(new)
    lines: list[str] = []
    added = [i for i in ni if i not in oi]
    removed = [i for i in oi if i not in ni]
    if added:
        lines.append(f"adds {len(added)} item{'s' if len(added) != 1 else ''}")
    if removed:
        lines.append(f"removes {len(removed)} item{'s' if len(removed) != 1 else ''}")
    for iid, (tid, it) in ni.items():
        if iid in oi and oi[iid][1].model_dump() != it.model_dump():
            lines.append(f"changes item {iid[-4:]} on track {tid}")
    if old.markers != new.markers:
        lines.append("changes markers")
    if old.captions != new.captions:
        lines.append("changes caption style")
    if old.audio != new.audio:
        lines.append("changes the audio mix")
    if old.title != new.title:
        lines.append(f"sets the title to '{new.title}'")
    if old.locks != new.locks:
        lines.append("changes locks")
    return lines


# ------------------------------------------------------------------ locks
def _locked_clip_ids(plan: EditPlan) -> set[str]:
    locked = {c.id for c in plan.clips if c.locked}
    placed = layout(plan)
    for lk in plan.locks:
        s = lk.scope
        if s.kind == "whole":
            locked |= {c.id for c in plan.clips}
        elif s.kind == "clip":
            locked |= set(s.clip_ids)
        elif s.kind == "time_range":
            locked |= {it.clip.id for it in placed if it.tl_start_ms < (s.end_ms or 0) and it.tl_end_ms > (s.start_ms or 0)}
    return locked


def _music_view(p: EditPlan) -> tuple:
    a = p.audio
    return (a.music_asset_id, a.music_gain_db, a.ducking, a.fade_out_ms, [x.model_dump() for x in p.sounds if x.kind == "music"])


def _dialogue_view(p: EditPlan) -> tuple:
    return (p.audio.dialogue_gain_db, [(c.id, c.fx, c.gain_db, c.fade_in_ms, c.fade_out_ms, c.muted) for c in p.clips])


def find_lock_violations(old: EditPlan, new: EditPlan) -> list[str]:
    """Empty list = every locked region came through unchanged. Evaluated against the locks of the BASE plan."""
    bad: list[str] = []
    oc, nc = _by_id(old.clips), _by_id(new.clips)
    for cid in _locked_clip_ids(old):
        if cid not in oc:
            continue
        if cid not in nc:
            bad.append(f"locked clip {cid[-6:]} would be removed")
        elif nc[cid].model_dump() != oc[cid].model_dump():
            bad.append(f"locked clip {cid[-6:]} would be changed")
    whole = any(l.scope.kind == "whole" for l in old.locks)
    tracks = {l.scope.track for l in old.locks if l.scope.kind == "track"}
    if whole:
        tracks |= {"titles", "video", "dialogue", "captions", "music", "sfx"}
        if old.model_dump(exclude={"revision", "warnings", "locks"}) != new.model_dump(exclude={"revision", "warnings", "locks"}):
            bad.append("the whole project is locked")
    if "captions" in tracks and old.captions != new.captions:
        bad.append("the captions track is locked")
    if "music" in tracks and _music_view(old) != _music_view(new):
        bad.append("the music track is locked")
    if "sfx" in tracks and [x.model_dump() for x in old.sounds if x.kind == "sfx"] != [x.model_dump() for x in new.sounds if x.kind == "sfx"]:
        bad.append("the sound-effects track is locked")
    if "titles" in tracks and old.overlays != new.overlays:
        bad.append("the titles track is locked")
    if "video" in tracks and [c.model_dump() for c in old.clips] != [c.model_dump() for c in new.clips]:
        bad.append("the video track is locked")
    if "dialogue" in tracks and _dialogue_view(old) != _dialogue_view(new):
        bad.append("the dialogue audio is locked")
    for lk in old.locks:
        s = lk.scope
        if s.kind != "element":
            continue
        coll = {"sound": (old.sounds, new.sounds), "overlay": (old.overlays, new.overlays)}.get(s.element_type or "")
        if coll:
            o_, n_ = _by_id(coll[0]).get(s.element_id), _by_id(coll[1]).get(s.element_id)
            if o_ is not None and (n_ is None or n_.model_dump() != o_.model_dump()):
                bad.append(f"locked {s.element_type} {str(s.element_id)[-6:]} would be changed")
    return bad


# ------------------------------------------------------------------ locks (data model v3)
def _v3_track(plan: EditPlanV3, tid: str):
    return next((t for t in plan.tracks if t.id == tid), None)


def _v3_lookup(plan: EditPlanV3) -> dict[str, tuple[str, object]]:
    return {it.id: (t.id, it) for t in plan.tracks for it in t.items}


def _v3_placed(plan: EditPlanV3) -> dict[str, tuple[int, int]]:
    return {p.item.id: (p.tl_start_ms, p.tl_end_ms) for p in layout_v3(plan)}


def find_lock_violations_v3(old: EditPlanV3, new: EditPlanV3) -> list[str]:
    """Data model v3 counterpart of find_lock_violations: clips, tracks, elements, time ranges and whole plan."""
    bad: list[str] = []
    oi, ni = _v3_lookup(old), _v3_lookup(new)
    op, np_ = _v3_placed(old), _v3_placed(new)

    def _changed(item_id: str, with_place: bool) -> bool:
        cur = ni.get(item_id)
        prev = oi.get(item_id)
        if prev is None or cur is None or cur[0] != prev[0] or cur[1].model_dump() != prev[1].model_dump():
            return True
        return with_place and op.get(item_id) != np_.get(item_id)

    # clip.locked is per ClipItem on the video track
    locked_clips = {it.id for t in old.tracks for it in t.items if getattr(it, "locked", False)}
    for lk in old.locks:
        s = lk.scope
        if s.kind == "clip":
            locked_clips |= set(s.clip_ids)
    for cid in locked_clips:
        if cid in oi and _changed(cid, True):
            bad.append(f"locked clip {cid[-6:]} would be changed")

    if any(l.scope.kind == "whole" for l in old.locks):
        if old.model_dump(exclude={"revision", "warnings", "locks"}) != new.model_dump(exclude={"revision", "warnings", "locks"}):
            bad.append("the whole project is locked")

    for lk in old.locks:
        if lk.scope.kind != "track" or not lk.scope.track:
            continue
        tid = lk.scope.track
        if _v3_track(old, tid) != _v3_track(new, tid):
            bad.append(f"the {tid} track is locked")
        if tid == "captions" and old.captions != new.captions:
            bad.append("the captions track is locked")
        if tid == "music":
            a, b = old.audio, new.audio
            if (a.music_asset_id, a.music_gain_db, a.music_src_in_ms, a.music_fade_in_ms, a.fade_out_ms, a.ducking) != (
                b.music_asset_id, b.music_gain_db, b.music_src_in_ms, b.music_fade_in_ms, b.fade_out_ms, b.ducking
            ):
                bad.append("the music track is locked")
        if tid == "dialogue" and old.audio.dialogue_gain_db != new.audio.dialogue_gain_db:
            bad.append("the dialogue track is locked")

    for lk in old.locks:
        s = lk.scope
        if s.kind != "element":
            continue
        et, eid = s.element_type, s.element_id
        if et == "marker":
            o_ = next((m for m in old.markers if m.id == eid), None)
            n_ = next((m for m in new.markers if m.id == eid), None)
            if o_ is not None and (n_ is None or n_.model_dump() != o_.model_dump()):
                bad.append(f"locked marker {str(eid)[-6:]} would be changed")
        elif eid in oi:
            want = {"overlay": "graphic", "sound": "sound", "caption": "caption", "adjustment": "adjustment"}.get(et or "")
            if oi[eid][1].item_type == want and _changed(eid, False):
                bad.append(f"locked {et} {str(eid)[-6:]} would be changed")

    for lk in old.locks:
        s = lk.scope
        if s.kind != "time_range":
            continue
        lo, hi = s.start_ms or 0, s.end_ms or 0
        placed = dict(op)
        placed.update(np_)  # newly placed items in the range count too
        for iid, (st, en) in placed.items():
            if st < hi and en > lo and _changed(iid, True):
                bad.append(f"locked range {lo / 1000:.1f}-{hi / 1000:.1f}s would change item {iid[-6:]}")
                break
    return bad


def find_soft_lock_violations_v3(old: EditPlanV3, new: EditPlanV3, actor: str) -> list[str]:
    """Soft locks: AI cannot modify items the user has touched (Provenance.user_touched=True).
    Human ops always pass. Checks the OLD plan's provenance so it isn't masked by the new marking."""
    if actor != "ai":
        return []
    oi, ni = _v3_lookup(old), _v3_lookup(new)
    bad: list[str] = []
    for iid, (tid, it) in ni.items():
        if iid not in oi:
            continue  # brand-new item, not a modification of a user-touched item
        prev_tid, prev_it = oi[iid]
        # compare item content excluding provenance (legacy bridge strips/restores it)
        prev_dump = prev_it.model_dump(exclude={"provenance"})
        cur_dump = it.model_dump(exclude={"provenance"})
        if prev_tid != tid or prev_dump != cur_dump:
            prov = getattr(prev_it, "provenance", None)
            if prov is not None and prov.user_touched:
                bad.append(f"AI cannot modify user-touched item {iid[-6:]} (soft-locked by human)")
    return bad


# ------------------------------------------------------------------ batch
def _targets(old: EditPlan, new: EditPlan) -> list[str]:
    return changed_ids(old, new)


def execute_batch(plan, batch: list[dict], ctx: OpContext, *, allowed_ops: set[str] | None = None, enforce_locks: bool | None = None) -> BatchResult:
    """Apply `batch` ([{tool, params}, ...]) atomically. Raises (and leaves `plan` untouched) on the first problem."""
    if allowed_ops is not None:
        for i, req in enumerate(batch):
            if req["tool"] not in allowed_ops:
                raise ToolBeltViolation(f"op {i + 1}: '{req['tool']}' is not in this agent's tool belt ({', '.join(sorted(allowed_ops)) or 'no ops'})")
    cur, applied = plan, []
    for i, req in enumerate(batch):
        try:
            nxt, msg, _w = execute_one(cur, req["tool"], req.get("params", {}), ctx)
        except OpError as e:
            raise BatchError(i, req["tool"], str(e)) from e
        ids = changed_ids(cur, nxt)
        applied.append(AppliedOp(name=req["tool"], message=msg, targets=ids[:12], summary="; ".join(plan_diff(cur, nxt))[:160]))
        cur = nxt
    if (ctx.actor == "ai") if enforce_locks is None else enforce_locks:
        bad = find_lock_violations(plan, cur) if isinstance(cur, EditPlan) else find_lock_violations_v3(plan, cur)
        if bad:
            raise LockViolation("; ".join(bad[:3]))
    return BatchResult(plan=cur, applied=applied, warnings=list(cur.warnings), diff=plan_diff(plan, cur))

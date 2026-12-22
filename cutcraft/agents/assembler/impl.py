from __future__ import annotations

from ...core import ops
from ...core.ops import OpContext, OpError
from ...core.store import read_json
from ...media.multicam import active_speaker, camera_speaker
from ..base import Agent, AgentContext, AgentOutput


def group_for(groups, asset_id: str):
    return next((g for g in groups if any(c.asset_id == asset_id for c in g.cameras)), None)


def camera_of(group, asset_id: str):
    return next((c for c in group.cameras if c.asset_id == asset_id), None)


def master_span(group, clip) -> tuple[int, int]:
    """The clip's source range in the reference camera's clock (cam = ref + start)."""
    cam = camera_of(group, clip.asset_id)
    start = cam.start_ms if cam else 0
    return clip.src_in_ms - start, clip.src_out_ms - start


def choose_camera(project, group, master_diar, start_ms: int, end_ms: int, current: str, rules: dict) -> str:
    """Keep the current angle when it shows the speaker; otherwise cut to the angle that does; else hold."""
    speaker = active_speaker(master_diar, start_ms, end_ms)
    return _pick(pointed_cameras(project, group, master_diar, rules), speaker, current)


def pointed_cameras(project, group, master_diar, rules: dict) -> dict[str, str | None]:
    return {cam.asset_id: camera_speaker(project.load_diarisation(cam.asset_id), project.load_faces(cam.asset_id)[1], cam.start_ms, master_diar, rules)
            for cam in group.cameras}


def _pick(pointed: dict[str, str | None], speaker: str | None, current: str) -> str:
    if speaker is None:
        return current
    if pointed.get(current) == speaker:
        return current
    return next((asset for asset, who in pointed.items() if who == speaker), current)


def wide_assets(project, group) -> set[str]:
    """Cameras that see two or more face tracks: a wide/two-shot, usable as a reset angle."""
    return {cam.asset_id for cam in group.cameras if len(project.load_faces(cam.asset_id)[1]) >= 2}


def _merge(segs: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    out: list[tuple[int, int, str]] = []
    for a, b, cam in segs:
        if b <= a:
            continue
        if out and out[-1][2] == cam:
            out[-1] = (out[-1][0], b, cam)
        else:
            out.append((a, b, cam))
    return out


def _enforce_min(segs: list[tuple[int, int, str]], min_ms: int) -> list[tuple[int, int, str]]:
    """Merge any shot shorter than the minimum into its neighbour so no new shot lands under the floor."""
    segs = _merge(segs)
    while len(segs) > 1:
        short = next((i for i, (a, b, _) in enumerate(segs) if b - a < min_ms), None)
        if short is None:
            break
        if short == 0:
            a0, _b0, _c0 = segs[0]
            n1, n2, n3 = segs[1]
            segs[1] = (a0, n2, n3)
            del segs[0]
        else:
            p1, p2, p3 = segs[short - 1]
            segs[short - 1] = (p1, segs[short][1], p3)
            del segs[short]
        segs = _merge(segs)
    return segs


def _breath_edges(project, ref_asset_id: str) -> list[int]:
    rep = read_json(project.analysis_path(f"audio_events_{ref_asset_id}.json"), {}) or {}
    out: list[int] = []
    for ev in rep.get("events") or []:
        if ev.get("type") == "breath":
            out += [int(ev["start_ms"]), int(ev["end_ms"])]
    return out


def _snap_to_breaths(segs: list[tuple[int, int, str]], edges: list[int], snap_ms: int, min_ms: int) -> list[tuple[int, int, str]]:
    """Move a planned angle change onto a measured breath edge when one is close and the shots stay long enough."""
    if not edges:
        return segs
    out = [list(s) for s in segs]
    for i in range(1, len(out)):
        b = out[i][0]
        near = [e for e in edges if abs(e - b) <= snap_ms]
        if not near:
            continue
        pos = min(near, key=lambda e: (abs(e - b), e))
        if pos - out[i - 1][0] >= min_ms and out[i][1] - pos >= min_ms:
            out[i - 1][1] = pos
            out[i][0] = pos
    return [(int(a), int(b), cam) for a, b, cam in out]


def _insert_wide(segs: list[tuple[int, int, str]], start: int, end: int, wide: str | None,
                 every: int, hold: int, min_ms: int) -> list[tuple[int, int, str]]:
    """Insert a wide-shot reset on each `every` interval when the surrounding shots keep the minimum length."""
    if not wide or every <= 0 or hold < min_ms:
        return segs
    t = start + every
    while t + hold <= end:
        lo, hi = t, t + hold
        candidate: list[tuple[int, int, str]] = []
        for a, b, cam in segs:
            if b <= lo or a >= hi:
                candidate.append((a, b, cam))
                continue
            if a < lo:
                candidate.append((a, lo, cam))
            if b > hi:
                candidate.append((hi, b, cam))
            # the overlap [max(a, lo), min(b, hi)] is wide
        # insert the wide span explicitly, then order/merge by time
        wide_seg = (lo, hi, wide)
        pieces = sorted(candidate + [wide_seg], key=lambda s: s[0])
        # any remaining uncovered hole means the reset sat inside a hole (not possible for contiguous segments)
        ok = all(b - a >= min_ms for a, b, _ in pieces if a < b)
        if ok:
            segs = _merge(pieces)
        t += every
    return segs


def _segments(master, pointed, start: int, end: int, current: str, rules: dict) -> list[tuple[int, int, str]]:
    bounds = {start, end}
    for turn in master.turns:
        for x in (turn.start_ms, turn.end_ms):
            if start < x < end:
                bounds.add(x)
    pts = sorted(bounds)
    segs: list[tuple[int, int, str]] = []
    cam = current
    for a, b in zip(pts, pts[1:]):
        cam = _pick(pointed, active_speaker(master, a, b), cam)
        if segs and segs[-1][2] == cam:
            segs[-1] = (segs[-1][0], b, cam)
        else:
            segs.append((a, b, cam))
    return segs


def _reaction_opportunities(project, group, master_diar, clip, rules: dict) -> list[dict]:
    """Find reaction opportunities: non-speaker cameras with laughter/emphasis during another speaker's turn."""
    opportunities: list[dict] = []
    master_turns = master_diar.turns
    min_reaction_ms = int(rules.get("min_reaction_ms", 400))
    for cam in group.cameras:
        if cam.asset_id == clip.asset_id:
            continue  # skip the reference camera
        rep = read_json(project.analysis_path(f"audio_events_{cam.asset_id}.json"), {}) or {}
        for ev in rep.get("events") or []:
            if ev.get("type") in ("laughter", "emphasis"):
                ev_start, ev_end = int(ev["start_ms"]), int(ev["end_ms"])
                for turn in master_turns:
                    if ev_start < turn.end_ms and ev_end > turn.start_ms:
                        overlap_start = max(ev_start, turn.start_ms)
                        overlap_end = min(ev_end, turn.end_ms)
                        if overlap_end - overlap_start >= min_reaction_ms:
                            opportunities.append({
                                "cam": cam.asset_id,
                                "start": overlap_start,
                                "end": overlap_end,
                                "speaker": turn.speaker,
                                "type": ev["type"],
                            })
    return opportunities


def _apply_reaction_shots(sim, clip, segs: list[tuple[int, int, str]], reaction_ops: list[dict], octx: OpContext) -> tuple[list[tuple[int, int, str]], list[dict]]:
    """Apply reaction shots: split clip at reaction points and set source to reacting camera."""
    ops_out: list[dict] = []
    if not reaction_ops:
        return segs, ops_out

    # Sort reaction opportunities by start time
    reaction_ops.sort(key=lambda r: r["start"])

    # Build new segment list with reaction shots inserted
    new_segs: list[tuple[int, int, str]] = []
    seg_idx = 0
    for rop in reaction_ops:
        # Add segments before the reaction
        while seg_idx < len(segs) and segs[seg_idx][1] <= rop["start"]:
            new_segs.append(segs[seg_idx])
            seg_idx += 1

        # Skip segments fully covered by the reaction
        while seg_idx < len(segs) and segs[seg_idx][1] <= rop["end"]:
            seg_idx += 1

        # Add reaction shot
        new_segs.append((rop["start"], rop["end"], rop["cam"]))

    # Add remaining segments
    while seg_idx < len(segs):
        new_segs.append(segs[seg_idx])
        seg_idx += 1

    # Merge adjacent segments with same camera
    merged: list[tuple[int, int, str]] = []
    for s in new_segs:
        if merged and merged[-1][2] == s[2] and merged[-1][1] == s[0]:
            merged[-1] = (merged[-1][0], s[1], s[2])
        else:
            merged.append(s)

    # Apply the new segment sequence: split clips and set sources
    trial = sim
    clip_ops: list[dict] = []
    remaining = clip.id
    piece_ids = [clip.id]

    # Split clip at all reaction boundaries
    all_boundaries = sorted(
        set([s[0] for s in new_segs if s[0] > clip.src_in_ms])
        | set([s[1] for s in new_segs if s[1] < clip.src_out_ms])
    )
    for at_master in all_boundaries:
        at_src = at_master  # In source time (no camera offset for the reference clip)
        try:
            nxt, _msg, _w = ops.execute(trial, "split_clip", {"clip_id": remaining, "at_src_ms": at_src}, octx)
        except OpError:
            return segs, ops_out
        pos = next((i for i, c in enumerate(nxt.clips) if c.id == remaining), None)
        if pos is None or pos + 1 >= len(nxt.clips):
            return segs, ops_out
        remaining = nxt.clips[pos + 1].id
        piece_ids.append(remaining)
        clip_ops.append({"tool": "split_clip", "params": {"clip_id": piece_ids[-2], "at_src_ms": at_src}})
        trial = nxt

    # Set clip source for each reaction segment
    piece_idx = 0
    for a, b, target in new_segs:
        if target == clip.asset_id:
            piece_idx += 1
            continue
        piece = next((c for c in trial.clips if c.id == piece_ids[piece_idx]), None)
        if piece is None:
            piece_idx += 1
            continue
        # Map timeline time to source time
        cam_t = camera_of(group, target)
        off_t = cam_t.start_ms if cam_t else 0
        src_in = a + off_t
        src_out = b + off_t
        asset = octx.assets.get(target)
        if asset is None or src_in < 0 or src_out > asset.duration_ms or src_out - src_in < 200:
            piece_idx += 1
            continue
        try:
            nxt, _msg, _w = ops.execute(trial, "set_clip_source", {"clip_id": piece.id, "asset_id": target, "src_in_ms": src_in, "src_out_ms": src_out}, octx)
        except OpError:
            piece_idx += 1
            continue
        trial = nxt
        clip_ops.append({"tool": "set_clip_source", "params": {"clip_id": piece.id, "asset_id": target, "src_in_ms": src_in, "src_out_ms": src_out}})
        piece_idx += 1

    return new_segs, clip_ops


class Assembler(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        out = AgentOutput()
        groups = ctx.project.load_multicam()
        if not groups:
            out.decision_notes.append("one camera: nothing to switch")
            out.data = {"groups": 0, "switches": 0, "splits": 0, "wide_shots": 0, "reaction_shots": 0}
            return out
        R = ctx.rules
        min_ms = int(R["min_shot_ms"])
        octx = OpContext(assets={a.asset_id: a for a in ctx.project.assets()}, transcripts=ctx.project.transcripts(), actor="ai")
        sim = ctx.plan
        ops_out: list[dict] = []
        switched = splits = wides = reactions = 0
        for idx, clip in enumerate(ctx.plan.clips):
            if clip.locked:
                continue
            group = group_for(groups, clip.asset_id)
            if group is None:
                continue
            master = ctx.project.load_diarisation(group.reference_asset_id)
            if master is None or not master.turns:
                continue
            ctx.progress("angles", idx / max(1, len(ctx.plan.clips)), f"choosing the angle for clip {idx + 1}")
            start, end = master_span(group, clip)
            pointed = pointed_cameras(ctx.project, group, master, R)
            segs = _segments(master, pointed, start, end, clip.asset_id, R)
            segs = _enforce_min(segs, min_ms)
            segs = _snap_to_breaths(segs, _breath_edges(ctx.project, group.reference_asset_id), int(R["breath_snap_ms"]), min_ms)
            wide_set = wide_assets(ctx.project, group)
            wide_id = next((cam.asset_id for cam in group.cameras if cam.asset_id in wide_set), None)
            segs = _insert_wide(segs, start, end, wide_id, int(R["wide_shot_every_ms"]), int(R["wide_shot_ms"]), min_ms)
            # Reaction shots: cut to a non-speaker camera that has laughter/emphasis during another speaker's turn
            reaction_ops = _reaction_opportunities(ctx.project, group, master, clip, R)
            if reaction_ops:
                segs, clip_ops = _apply_reaction_shots(sim, clip, segs, reaction_ops, octx)
                ops_out += clip_ops
                reactions += len(reaction_ops)
            if len(segs) == 1 and segs[0][2] == clip.asset_id:
                continue
            trial, clip_ops, n_splits, n_switch, n_wide = self._apply_clip(sim, clip, group, segs, octx, wide_set)
            if trial is None:
                continue
            sim, ops_out = trial, ops_out + clip_ops
            splits += n_splits
            switched += n_switch
            wides += n_wide
        out.ops = ops_out
        note = f"switched {switched} shot(s) to the speaker's camera"
        if splits:
            note += f" after {splits} intra-clip split(s)"
        if wides:
            note += f", with {wides} wide-shot reset(s)"
        if reactions:
            note += f", with {reactions} reaction shot(s)"
        out.decision_notes.append(note if ops_out else "the current angle already shows the speaker in every clip")
        out.handoffs["framer"] = "Angles are set; frame each clip." if ops_out else "No angle change."
        out.data = {"groups": len(groups), "switches": switched, "splits": splits, "wide_shots": wides, "reaction_shots": reactions}
        return out

    def _apply_clip(self, sim, clip, group, segs: list[tuple[int, int, str]], octx: OpContext, wide_set: set[str]):
        """Split the clip at the planned master boundaries, then point each piece at its camera. Returns (plan, ops, splits, switches, wide_shots)."""
        cam0 = camera_of(group, clip.asset_id)
        off0 = cam0.start_ms if cam0 else 0
        trial, clip_ops = sim, []
        boundaries = [s[0] for s in segs[1:]]
        remaining, piece_ids = clip.id, [clip.id]
        for at_master in boundaries:
            at_src = at_master + off0
            try:
                nxt, _msg, _w = ops.execute(trial, "split_clip", {"clip_id": remaining, "at_src_ms": at_src}, octx)
            except OpError:
                return None, [], 0, 0, 0
            pos = next((i for i, c in enumerate(nxt.clips) if c.id == remaining), None)
            if pos is None or pos + 1 >= len(nxt.clips):
                return None, [], 0, 0, 0
            remaining = nxt.clips[pos + 1].id
            piece_ids.append(remaining)
            clip_ops.append({"tool": "split_clip", "params": {"clip_id": piece_ids[-2], "at_src_ms": at_src}})
            trial = nxt
        switches = wides = 0
        for k, (a, b, target) in enumerate(segs):
            if k >= len(piece_ids) or target == clip.asset_id:
                continue
            piece = next(c for c in trial.clips if c.id == piece_ids[k])
            master_start, master_end = piece.src_in_ms - off0, piece.src_out_ms - off0
            cam_t = camera_of(group, target)
            off_t = cam_t.start_ms if cam_t else 0
            src_in, src_out = master_start + off_t, master_end + off_t
            asset = octx.assets.get(target)
            if asset is None or src_in < 0 or src_out > asset.duration_ms or src_out - src_in < 200:
                continue
            try:
                nxt, _msg, _w = ops.execute(trial, "set_clip_source", {"clip_id": piece.id, "asset_id": target, "src_in_ms": src_in, "src_out_ms": src_out}, octx)
            except OpError:
                continue
            trial = nxt
            clip_ops.append({"tool": "set_clip_source", "params": {"clip_id": piece.id, "asset_id": target, "src_in_ms": src_in, "src_out_ms": src_out}})
            switches += 1
            if target in wide_set:
                wides += 1
        return trial, clip_ops, len(boundaries), switches, wides


AGENT = Assembler

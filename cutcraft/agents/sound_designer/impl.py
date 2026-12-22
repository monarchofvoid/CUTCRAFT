from __future__ import annotations

from ...core.timebase import layout, plan_duration_ms
from ...media.beats import nearest_beat
from ...sfx import END_ALIGNED
from ..base import Agent, AgentContext, AgentOutput

CUT_KINDS = {"whoosh", "swipe"}


def _materialise(ctx: AgentContext, name: str) -> dict:
    if ctx.toolbelt is not None:
        return ctx.toolbelt.call("make_sfx", sound=name)
    from ... import sfx

    a = sfx.materialise(ctx.project, name)
    return {"asset_id": a.asset_id, "duration_ms": a.duration_ms}


def _beats(ctx: AgentContext, asset_id: str | None) -> list[int]:
    """Measured beat grid of the bed (cached analysis); empty when there is none."""
    if not asset_id:
        return []
    if ctx.toolbelt is not None:
        ctx.toolbelt.call("detect_beats", asset_id=asset_id)
    g = ctx.project.load_beats(asset_id)
    return list(g.beats_ms) if g else []


def _snap(beats: list[int], start_ms: int, max_shift: int) -> int:
    if not beats:
        return start_ms
    b, delta = nearest_beat(beats, start_ms)
    return b if abs(delta) <= max_shift else start_ms


def _candidates(placed, kinds: list[str], rules: dict) -> list[tuple[str, int, int]]:
    """(name, start_ms, duration_ms) hits: riser-or-impact on the payoff, whooshes on hard cuts. duration 0 = whole asset."""
    payoff = next((p for p in placed if p.clip.role == "payoff"), None)
    cuts = [p for p in placed[1:] if p.clip.transition_in.kind == "cut"]
    hits: list[tuple[int, str, int, int]] = []  # (priority, name, start, duration)
    if kinds:
        for k in kinds:
            if k in CUT_KINDS:
                hits += [(1, k, p.tl_start_ms, 0) for p in cuts]
            elif k == "riser":
                at = payoff.tl_start_ms if payoff else 0
                if at >= rules["riser_lead_ms"]:
                    hits.append((0, k, at - rules["riser_lead_ms"], rules["riser_lead_ms"]))
            else:
                hits.append((0, k, payoff.tl_start_ms if payoff else 0, 0))
    else:
        if payoff and payoff.tl_start_ms >= rules["riser_lead_ms"]:
            hits.append((0, "riser", payoff.tl_start_ms - rules["riser_lead_ms"], rules["riser_lead_ms"]))
        elif payoff:
            hits.append((0, "impact", payoff.tl_start_ms, 0))
        hits += [(1, "whoosh", p.tl_start_ms, 0) for p in cuts]
    chosen: list[tuple[str, int, int]] = []
    for _pri, name, start, dur in sorted(hits, key=lambda h: (h[0], h[2])):
        start = max(0, int(start))
        if any(abs(start - s) < rules["sfx_min_gap_ms"] for _n, s, _d in chosen):
            continue
        chosen.append((name, start, int(dur)))
    return sorted(chosen[: rules["sfx_max_count"]], key=lambda h: h[1])


class SoundDesigner(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        o, out, R, plan = ctx.objective, AgentOutput(), ctx.rules, ctx.plan
        dirs = o.get("directives") or []
        sfx_dirs = [d for d in dirs if d["change_type"] == "audio.sfx"]
        beat_sync = any(d["change_type"] == "audio.beat_sync" for d in dirs)
        total = plan_duration_ms(plan)
        ops: list[dict] = []

        if sfx_dirs:
            action = sfx_dirs[0]["params"].get("action") or "add"
            existing = [x for x in plan.sounds if x.kind == "sfx"]
            if action == "clear":
                ops += [{"tool": "remove_sound", "params": {"sound_id": x.id}} for x in existing]
                out.decision_notes.append(f"removed {len(existing)} sound effect(s)" if existing else "there were no sound effects to remove")
            else:
                ops += self._add(ctx, sfx_dirs[0]["params"].get("kinds") or [], existing, total, R, out)

        if beat_sync:
            ops += self._sync(ctx, total, R, out)

        # Section-aware music: drop music gain during hook sections so speech is more prominent.
        # Multiple music cues: each segment gets its own music SoundTrackItem with its own gain.
        hooks = [c for c in plan.clips if c.role == "hook"]
        music_asset_id = plan.audio.music_asset_id
        if music_asset_id and hooks:
            existing_music = [x for x in plan.sounds if x.kind == "music"]
            hook_gain = max(-48.0, plan.audio.music_gain_db - 6.0)
            for hook in hooks:
                # Don't add a second music track on top of an existing one in the same range
                overlap = any(
                    x.kind == "music"
                    and x.start_ms < hook.src_out_ms
                    and x.start_ms + x.duration_ms > hook.src_in_ms
                    for x in existing_music
                )
                if overlap:
                    continue
                dur = min(hook.src_out_ms - hook.src_in_ms, total - hook.src_in_ms)
                if dur < 500:
                    continue
                ops.append(
                    {"tool": "add_sound", "params": {
                        "asset_id": music_asset_id,
                        "start_ms": hook.src_in_ms,
                        "duration_ms": dur,
                        "gain_db": hook_gain,
                    }}
                )
                out.decision_notes.append(f"music drops during hook at {hook.src_in_ms} ms")

        out.ops = ops
        out.handoffs["mixer"] = "Re-check ducking and loudness after the music/sound change." if ops else "Sound design unchanged."
        out.data = {"total_ms": total}
        return out

    def _add(self, ctx: AgentContext, kinds: list[str], existing: list, total: int, R: dict, out: AgentOutput) -> list[dict]:
        from ...sfx import LIBRARY

        kinds = [k for k in kinds if k in LIBRARY]
        hits = _candidates(layout(ctx.plan), kinds, R)
        if not hits:
            out.decision_notes.append("no cut or payoff to place a sound on")
            return []
        beats = _beats(ctx, ctx.plan.audio.music_asset_id)
        ops: list[dict] = []
        for i, (name, start, dur) in enumerate(hits):
            ctx.progress("sound", i / max(1, len(hits)), f"placing {name}")
            asset = _materialise(ctx, name)
            duration = dur or int(asset["duration_ms"])
            if dur:  # a riser ends on the hit: snap the end, then move the start back
                start = _snap(beats, start + duration, R["beat_snap_max_ms"]) - duration
            else:
                start = _snap(beats, start, R["beat_snap_max_ms"])
            start = max(0, min(start, max(0, total - 200)))
            if any(x.asset_id == asset["asset_id"] and abs(x.start_ms - start) < 200 for x in existing):
                continue
            ops.append({"tool": "add_sound", "params": {"asset_id": asset["asset_id"], "start_ms": start,
                                                        "duration_ms": duration, "gain_db": R["sfx_gain_db"]}})
        if beats:
            out.decision_notes.append(f"{len(ops)} hit(s) on the measured beat grid")
        elif ops:
            out.decision_notes.append(f"{len(ops)} hit(s) placed on the cuts (no usable music pulse)")
        return ops

    def _sync(self, ctx: AgentContext, total: int, R: dict, out: AgentOutput) -> list[dict]:
        """Snap placed hits to the bed's grid and start the bed on its first measured beat when the track covers the edit."""
        au, plan = ctx.plan.audio, ctx.plan
        beats = _beats(ctx, au.music_asset_id)
        ops: list[dict] = []
        if beats:
            for x in plan.sounds:
                if x.kind != "sfx":
                    continue
                end_aligned = ctx.project.asset(x.asset_id).original_filename[4:-4] in END_ALIGNED
                at = x.start_ms + x.duration_ms if end_aligned else x.start_ms
                beat = _snap(beats, at, R["beat_snap_max_ms"])
                start = max(0, beat - x.duration_ms) if end_aligned else beat
                if start != x.start_ms:
                    ops.append({"tool": "update_sound", "params": {"sound_id": x.id, "start_ms": start}})
        want: dict = {}
        if au.music_asset_id and au.music_src_in_ms == 0 and beats:
            music = ctx.project.asset(au.music_asset_id)
            if music.duration_ms - beats[0] >= total:  # a real section: no loop, so no loop-point seam
                want = {"music_src_in_ms": beats[0], "music_fade_in_ms": R["music_fade_in_ms"]}
                ops.append({"tool": "set_audio_mix", "params": want})
        if ops:
            out.decision_notes.append(f"beat sync: {len(ops)} change(s) snapped to the grid" + (" (bed starts on the first beat)" if want else ""))
        else:
            out.warnings.append("No beat grid was measured for the music, so nothing could be beat-synced." if not beats else "Everything already sits on the beat grid.")
        return ops


AGENT = SoundDesigner

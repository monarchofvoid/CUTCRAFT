from __future__ import annotations

from ...core.schemas import CropKey, FaceBox
from ..base import Agent, AgentContext, AgentOutput


def _smooth(vals: list[float], window: int) -> list[float]:
    half = max(0, window // 2)
    return [sum(vals[max(0, i - half): min(len(vals), i + half + 1)]) / len(vals[max(0, i - half): min(len(vals), i + half + 1)]) for i in range(len(vals))]


def dominant(tracks: list, src_in: int, src_out: int):
    """The subject is the track with the most area inside this clip (fallback when the speaker cannot be told apart)."""
    scored = [(sum(b.w * b.h for b in t.boxes if src_in <= b.t_ms <= src_out), t) for t in tracks]
    scored = [(s, t) for s, t in scored if s > 0]
    return max(scored, key=lambda x: x[0])[1] if scored else None


def diarisation(project, asset_id):
    loader = getattr(project, "load_diarisation", None)
    return loader(asset_id) if loader else None


def active_speaker(d, clip) -> str | None:
    """The speaker with the most measured turn time inside the clip."""
    if d is None or not d.turns:
        return None
    weight: dict[str, int] = {}
    for t in d.turns:
        ms = min(t.end_ms, clip.src_out_ms) - max(t.start_ms, clip.src_in_ms)
        if ms > 0:
            weight[t.speaker] = weight.get(t.speaker, 0) + ms
    return max(weight, key=weight.get) if weight else None


def active_track(tracks: list, d, speaker: str | None, src_in: int, src_out: int, rules: dict):
    """The one track visible during this speaker's turns and not the other's. None when the shot cannot tell."""
    if d is None or not d.turns or not speaker or len({t.speaker for t in d.turns}) < 2:
        return None
    mine = [(max(t.start_ms, src_in), min(t.end_ms, src_out)) for t in d.turns if t.speaker == speaker]
    other = [(max(t.start_ms, src_in), min(t.end_ms, src_out)) for t in d.turns if t.speaker != speaker]

    def share(boxes, spans) -> float:
        return sum(1 for b in boxes if any(a <= b.t_ms <= e for a, e in spans)) / len(boxes) if boxes else 1.0

    found = []
    for t in tracks:
        boxes = [b for b in t.boxes if src_in <= b.t_ms <= src_out]
        if not boxes:
            continue
        if share(boxes, mine) >= rules["speaker_cover"] and share(boxes, other) <= rules["speaker_exclude_cover"]:
            found.append(t)
    return found[0] if len(found) == 1 else None


def plan_path(boxes: list[FaceBox], src_in: int, src_out: int, rules: dict, provider: str, window: int | None = None, dead_zone: float = 0.0) -> list[CropKey]:
    """Smooth the subject boxes into a sparse, bounded-speed focus path (source ms).

    `window` overrides the smoothing width (stabilisation widens it); `dead_zone` drops keys that would chase sub-pixel jitter.
    """
    b = sorted((x for x in boxes if src_in <= x.t_ms <= src_out), key=lambda x: x.t_ms)
    if len(b) < rules["min_track_boxes"]:
        return []
    window = window or (rules["motion_smooth_window"] if provider == "motion" else rules["smooth_window"])
    xs, ys = _smooth([x.x for x in b], window), _smooth([x.y for x in b], window)
    pts: list[tuple[int, float, float]] = []
    if b[0].t_ms > src_in:
        pts.append((src_in, xs[0], ys[0]))
    pts += list(zip((x.t_ms for x in b), xs, ys))
    if b[-1].t_ms < src_out:
        pts.append((src_out, xs[-1], ys[-1]))
    keys: list[CropKey] = []
    last_t, last_x, last_y = pts[0]
    keys.append(CropKey(t_ms=last_t, focus_x=round(last_x, 4), focus_y=round(last_y, 4)))
    for t, x, y in pts[1:]:
        if t != pts[-1][0] and t - last_t < rules["key_interval_ms"]:
            continue
        if dead_zone and t != pts[-1][0] and ((x - last_x) ** 2 + (y - last_y) ** 2) ** 0.5 < dead_zone:
            continue
        cap = rules["max_pan_per_s"] * max(0.001, (t - last_t) / 1000)
        x = last_x + max(-cap, min(cap, x - last_x))
        y = last_y + max(-cap, min(cap, y - last_y))
        keys.append(CropKey(t_ms=t, focus_x=round(x, 4), focus_y=round(y, 4)))
        last_t, last_x, last_y = t, x, y
    return keys


class Framer(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        o, out = ctx.objective, AgentOutput()
        dirs = o.get("directives") or [{"change_type": "framing.auto", "params": {}}]
        zoom = next((d["params"].get("action") for d in dirs if d["change_type"] == "framing.focus"), None)
        scope = set(o.get("scope_clip_ids") or []) or {c.id for c in ctx.plan.clips}
        ops_out: list[dict] = []
        paths = active = ambiguous = stabilized = 0
        for i, c in enumerate(ctx.plan.clips):
            if c.id not in scope or c.locked or c.crop.mode == "blur_fit":
                continue
            if zoom in ("in", "out"):
                factor = ctx.rules["zoom_step"] if zoom == "in" else 1 / ctx.rules["zoom_step"]
                z = max(1.0, min(ctx.rules["max_zoom"], round(c.crop.zoom * factor, 3)))
                if z != c.crop.zoom:
                    ops_out.append({"tool": "set_crop", "params": {"clip_id": c.id, "zoom": z}})
                    c = c.model_copy(update={"crop": c.crop.model_copy(update={"zoom": z})})
            shake = 0.0
            if ctx.toolbelt is not None:
                shake = float(ctx.toolbelt.call("estimate_shake", asset_id=c.asset_id, start_ms=c.src_in_ms, end_ms=c.src_out_ms).get("shake") or 0.0)
            steady = shake >= ctx.rules["shake_threshold"]  # only stabilise when the measurement says the shot shakes
            provider, tracks = ctx.project.load_faces(c.asset_id)
            d = diarisation(ctx.project, c.asset_id)
            speaker = active_speaker(d, c)
            track = active_track(tracks, d, speaker, c.src_in_ms, c.src_out_ms, ctx.rules)
            if track is not None:
                active += 1
            elif d is not None and len({t.speaker for t in d.turns}) > 1:
                ambiguous += 1  # two voices but the shot shows both faces all the time: keep the dominant subject
            track = track or dominant(tracks, c.src_in_ms, c.src_out_ms)
            if track is None:
                continue
            ctx.progress("framing", i / max(1, len(ctx.plan.clips)), f"following the subject in clip {i + 1}")
            path = plan_path(track.boxes, c.src_in_ms, c.src_out_ms, ctx.rules, provider,
                             window=ctx.rules["stable_smooth_window"] if steady else None,
                             dead_zone=ctx.rules["stable_dead_zone"] if steady else 0.0)
            if path and [k.model_dump() for k in path] != [k.model_dump() for k in c.crop.path]:
                ops_out.append({"tool": "set_crop_path", "params": {"clip_id": c.id, "path": [k.model_dump() for k in path]}})
                paths += 1
                stabilized += steady
        out.ops = ops_out
        note = f"framed {paths} clip(s) on the subject" if paths else "no subject tracks in range: framing left as it was"
        if active:
            note += f"; {active} on the active speaker"
        if ambiguous:
            note += f"; {ambiguous} clip(s) where speaker/face mapping was ambiguous"
        if stabilized:
            note += f"; {stabilized} stabilized by widening the crop smoothing"
        out.decision_notes.append(note)
        out.handoffs["renderer"] = "Crop paths are ready." if paths else "No framing change."
        out.data = {"clips": paths, "zoom": zoom, "active_speaker": active, "ambiguous": ambiguous, "stabilized": stabilized}
        return out


AGENT = Framer

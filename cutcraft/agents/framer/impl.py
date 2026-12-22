"""Subject framing: face/motion tracks -> One-Euro-smoothed crop path, safe-area framing, scene-cut resets,
multi-person wide shots and emphasis punch-ins (Wave B framer upgrade)."""
from __future__ import annotations

from math import hypot, pi
from types import SimpleNamespace

from ...core import ops
from ...core.ops import OpContext, OpError
from ...core.schemas import CropKey, FaceBox, FaceTrack
from ...core.store import read_json
from ...core.timebase import crop_window
from ..base import Agent, AgentContext, AgentOutput


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _eu_alpha(cutoff: float, dt: float) -> float:
    tau = 1.0 / (2.0 * pi * max(cutoff, 1e-6))
    return 1.0 / (1.0 + tau / max(dt, 1e-3))


def _one_euro(ts: list[int], vals: list[float], min_cutoff: float, beta: float, d_cutoff: float) -> list[float]:
    """One-Euro filter: low-pass with a speed-adaptive cutoff (smooth when still, quick when moving)."""
    if not vals:
        return []
    x_prev, dx_prev, t_prev = float(vals[0]), 0.0, ts[0]
    out = [x_prev]
    for t, val in zip(ts[1:], vals[1:]):
        dt = max(1e-3, (t - t_prev) / 1000.0)
        ad = _eu_alpha(d_cutoff, dt)
        dx_hat = ad * ((val - x_prev) / dt) + (1.0 - ad) * dx_prev
        a = _eu_alpha(min_cutoff + beta * abs(dx_hat), dt)
        x_hat = a * val + (1.0 - a) * x_prev
        out.append(x_hat)
        x_prev, dx_prev, t_prev = x_hat, dx_hat, t
    return out


def dominant(tracks: list, src_in: int, src_out: int):
    """The subject is the track with the most area inside this clip (fallback when the speaker cannot be told apart)."""
    scored = [(sum(b.w * b.h for b in t.boxes if src_in <= b.t_ms <= src_out), t) for t in tracks]
    scored = [(s, t) for s, t in scored if s > 0]
    return max(scored, key=lambda x: x[0])[1] if scored else None


def visible_tracks(tracks: list, src_in: int, src_out: int) -> list:
    return [t for t in tracks if any(src_in <= b.t_ms <= src_out for b in t.boxes)]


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


def visual_active_track(tracks: list, visual_report: dict | None, speaker: str | None,
                        src_in: int, src_out: int):
    """Return the face track the visual active-speaker analysis (mouth-motion correlation)
    mapped to `speaker`, if that track is visible inside [src_in, src_out].

    The visual report (from stage_active_speaker) stores speaker_tracks: {speaker: track_id},
    computed by correlating each track's lower-face motion with the audio envelope per diarised turn.
    This is more reliable than the audio-only active_track heuristic. Falls back to None when visual
    data is absent or the speaker has no mouth-motion-mapped track.
    shortcut: if the visual provider is not 'none' but speaker_tracks is empty, we still fall back
    to audio diarisation rather than guessing.
    """
    if not visual_report or visual_report.get("provider") == "none" or not speaker:
        return None
    speaker_tracks = visual_report.get("speaker_tracks") or {}
    track_id = speaker_tracks.get(speaker)
    if not track_id:
        return None
    for t in tracks:
        if t.track_id == track_id and any(src_in <= b.t_ms <= src_out for b in t.boxes):
            return t
    return None


def multi_boxes(tracks: list, src_in: int, src_out: int, tolerance_ms: int = 600) -> list[FaceBox]:
    """Bounding boxes that enclose every visible subject at each sampled time (wide two-shot framing)."""
    per = []
    for t in tracks:
        boxes = sorted((b for b in t.boxes if src_in <= b.t_ms <= src_out), key=lambda b: b.t_ms)
        if boxes:
            per.append(boxes)
    if len(per) < 2:
        return []
    out: list[FaceBox] = []
    for tm in sorted({b.t_ms for boxes in per for b in boxes}):
        near = []
        for boxes in per:
            b = min(boxes, key=lambda x: abs(x.t_ms - tm))
            if abs(b.t_ms - tm) <= tolerance_ms:
                near.append(b)
        if len(near) < 2:
            continue
        left = max(0.0, min(b.x - b.w / 2 for b in near))
        right = min(1.0, max(b.x + b.w / 2 for b in near))
        top = max(0.0, min(b.y - b.h / 2 for b in near))
        bottom = min(1.0, max(b.y + b.h / 2 for b in near))
        out.append(FaceBox(t_ms=tm, x=(left + right) / 2, y=(top + bottom) / 2, w=max(0.01, right - left),
                           h=max(0.01, bottom - top), score=min(b.score for b in near)))
    return out


def multi_fits(boxes: list[FaceBox], rules: dict, frame: tuple[int, int], aspect: float, zoom: float = 1.0) -> bool:
    """Whether one crop can hold every subject inside the safe area."""
    if not boxes:
        return False
    aw, ah = frame
    cw, ch = crop_window(aw, ah, aspect, zoom)
    margin = float(rules.get("safe_margin", 0.04))
    max_w, max_h = (1.0 - 2.0 * margin) * cw / aw, (1.0 - 2.0 * margin) * ch / ah
    return all(b.w <= max_w + 1e-9 and b.h <= max_h + 1e-9 for b in boxes)


def saliency_track(project: Project, clip, rules: dict, src_in: int, src_out: int) -> FaceTrack | None:
    """Build a synthetic face track from per-shot saliency (spectral residual on grey frames).

    When no face model ran (motion fallback or no faces), saliency still tells us where the
    visually interesting region is. We convert each high-strength shot's salient centre into
    a FaceBox so the One-Euro smoother can follow non-face subjects (product, object, scene).
    """
    loader = getattr(project, "load_shots", None)
    if loader is None:
        return None
    try:
        provider, shots = loader(clip.asset_id)
    except Exception:  # noqa: BLE001
        return None
    if provider == "none" or not shots:
        return None
    min_str = float(rules.get("saliency_min_strength", 0.1))
    box_share = float(rules.get("saliency_box_share", 0.35))
    boxes: list[FaceBox] = []
    for s in shots:
        if s.saliency_strength < min_str:
            continue
        if not (src_in <= s.start_ms < src_out or src_in < s.end_ms <= src_out):
            continue
        tm = (s.start_ms + s.end_ms) // 2
        w = h = box_share
        boxes.append(FaceBox(t_ms=tm, x=s.salient_x, y=s.salient_y, w=w, h=h, score=s.saliency_strength))
    if not boxes:
        return None
    return FaceTrack(track_id="saliency", asset_id=clip.asset_id, boxes=boxes)


def subject_track(project, clip, rules: dict, aspect: float):
    """Pick the subject for a clip: visual active speaker (mouth-motion correlation),
    else audio diarisation speaker, else saliency (non-face subject), else a wide two-person
    box when both fit, else dominant."""
    provider, tracks = project.load_faces(clip.asset_id)
    d = diarisation(project, clip.asset_id)
    speaker = active_speaker(d, clip)
    track = None
    info = {"active": False, "ambiguous": False, "multi": False, "provider": provider, "speaker": speaker}
    if speaker is not None:
        loader = getattr(project, "analysis_path", None)
        if loader is not None:
            visual = read_json(loader(f"active_speaker_{clip.asset_id}.json"), {})
            track = visual_active_track(tracks, visual, speaker, clip.src_in_ms, clip.src_out_ms)
            if track is not None:
                info["provider"] = visual.get("provider", provider) if visual else provider
                info["active"] = True
    if track is None:
        track = active_track(tracks, d, speaker, clip.src_in_ms, clip.src_out_ms, rules)
        if track is not None:
            info["active"] = True
    if track is None:
        # No face track tied to the speaker: try saliency for a non-face subject,
        # but only when no real face model ran (motion fallback or no faces).
        if provider in ("motion", "none"):
            st = saliency_track(project, clip, rules, clip.src_in_ms, clip.src_out_ms)
            if st is not None:
                track = st
                info["active"] = True
                info["provider"] = "saliency"
    if track is None:
        if d is not None and d.turns and len({t.speaker for t in d.turns}) > 1:
            info["ambiguous"] = True
        visible = visible_tracks(tracks, clip.src_in_ms, clip.src_out_ms)
        if len(visible) >= 2:
            combined = multi_boxes(visible, clip.src_in_ms, clip.src_out_ms, int(rules.get("multi_sync_ms", 600)))
            a = project.asset(clip.asset_id)
            if combined and multi_fits(combined, rules, (a.width, a.height), aspect, clip.crop.zoom):
                track = SimpleNamespace(boxes=combined, track_id="multi", asset_id=clip.asset_id)
                info["multi"] = True
        if track is None:
            track = dominant(tracks, clip.src_in_ms, clip.src_out_ms)
    return track, info


def _focus_point(x: float, y: float, vx: float, w: float, h: float, rules: dict,
                 frame: tuple[int, int], aspect: float, zoom: float) -> tuple[float, float]:
    """Subject centre + headroom/lead-room offset, clamped to keep the face box inside the safe area."""
    aw, ah = frame
    cw, ch = crop_window(aw, ah, aspect, zoom)
    cw_n, ch_n = cw / aw, ch / ah
    lead_room = float(rules.get("lead_room", 0.0))
    vmax = max(1e-6, float(rules.get("lead_room_vmax", 0.15)))
    fx = x + lead_room * cw_n * _clamp(vx / vmax, -1.0, 1.0)
    fy = y - float(rules.get("headroom", 0.0)) * ch_n
    lo_x, hi_x = (cw_n / 2, 1.0 - cw_n / 2) if cw_n < 1.0 else (0.5, 0.5)
    lo_y, hi_y = (ch_n / 2, 1.0 - ch_n / 2) if ch_n < 1.0 else (0.5, 0.5)
    fx, fy = _clamp(fx, lo_x, hi_x), _clamp(fy, lo_y, hi_y)
    margin = float(rules.get("safe_margin", 0.04))
    pad_x = (0.5 - margin) * cw_n - w / 2
    pad_y = (0.5 - margin) * ch_n - h / 2
    if pad_x > 0:
        lo, hi = _clamp(x - pad_x, lo_x, hi_x), _clamp(x + pad_x, lo_x, hi_x)
        if lo <= hi:
            fx = _clamp(fx, lo, hi)
    if pad_y > 0:
        lo, hi = _clamp(y - pad_y, lo_y, hi_y), _clamp(y + pad_y, lo_y, hi_y)
        if lo <= hi:
            fy = _clamp(fy, lo, hi)
    return fx, fy


def _segment_keys(boxes: list[FaceBox], seg_in: int, seg_out: int, rules: dict, provider: str, steady: bool,
                  frame: tuple[int, int], aspect: float, zoom: float, dead_zone: float) -> list[CropKey]:
    b = sorted((x for x in boxes if seg_in <= x.t_ms <= seg_out), key=lambda x: x.t_ms)
    if not b:
        return []
    ts = [x.t_ms for x in b]
    if steady:
        min_cutoff = float(rules["stable_min_cutoff"])
    elif provider == "motion":
        min_cutoff = float(rules["motion_min_cutoff"])
    else:
        min_cutoff = float(rules["one_euro_min_cutoff"])
    beta, d_cutoff = float(rules["one_euro_beta"]), float(rules["one_euro_d_cutoff"])
    xs = _one_euro(ts, [x.x for x in b], min_cutoff, beta, d_cutoff)
    ys = _one_euro(ts, [x.y for x in b], min_cutoff, beta, d_cutoff)
    points: list[tuple[int, float, float]] = []
    for i, box in enumerate(b):
        if len(b) > 1:
            j0, j1 = max(0, i - 1), min(len(b) - 1, i + 1)
            dt = (b[j1].t_ms - b[j0].t_ms) / 1000.0
            vx = (xs[j1] - xs[j0]) / dt if dt > 0 else 0.0
        else:
            vx = 0.0
        fx, fy = _focus_point(xs[i], ys[i], vx, box.w, box.h, rules, frame, aspect, zoom)
        points.append((box.t_ms, fx, fy))
    if points[0][0] > seg_in:
        points.insert(0, (seg_in, points[0][1], points[0][2]))
    if points[-1][0] < seg_out:
        points.append((seg_out, points[-1][1], points[-1][2]))
    keys: list[CropKey] = []
    last_t, last_x, last_y = points[0]
    keys.append(CropKey(t_ms=last_t, focus_x=round(last_x, 5), focus_y=round(last_y, 5)))
    prev_vx = prev_vy = 0.0
    have_prev = False
    cap = float(rules["max_pan_per_s"])
    max_jerk = float(rules["max_jerk_per_s2"])
    for i, (t, x, y) in enumerate(points[1:]):
        is_last = i == len(points) - 2
        if not is_last and t - last_t < rules["key_interval_ms"]:
            continue
        if dead_zone and not is_last and hypot(x - last_x, y - last_y) < dead_zone:
            continue
        dt = max(0.001, (t - last_t) / 1000.0)
        vx, vy = (x - last_x) / dt, (y - last_y) / dt
        sp = hypot(vx, vy)
        if sp > cap and sp > 0:
            vx, vy = vx * cap / sp, vy * cap / sp
        if have_prev:
            jc = max_jerk * dt
            dvx, dvy = vx - prev_vx, vy - prev_vy
            dm = hypot(dvx, dvy)
            if dm > jc and dm > 0:
                s = jc / dm
                vx, vy = prev_vx + dvx * s, prev_vy + dvy * s
                sp2 = hypot(vx, vy)
                if sp2 > cap and sp2 > 0:
                    vx, vy = vx * cap / sp2, vy * cap / sp2
        nx, ny = last_x + vx * dt, last_y + vy * dt
        keys.append(CropKey(t_ms=t, focus_x=round(nx, 5), focus_y=round(ny, 5)))
        prev_vx, prev_vy = (nx - last_x) / dt, (ny - last_y) / dt
        have_prev = True
        last_t, last_x, last_y = t, nx, ny
    if dead_zone and len(keys) >= 2:
        a, z = keys[-2], keys[-1]
        if hypot(z.focus_x - a.focus_x, z.focus_y - a.focus_y) < dead_zone:
            keys[-1] = z.model_copy(update={"focus_x": a.focus_x, "focus_y": a.focus_y})
    return keys


def plan_path(boxes: list[FaceBox], src_in: int, src_out: int, rules: dict, provider: str, *, steady: bool = False,
              dead_zone: float = 0.0, frame: tuple[int, int] = (1280, 720), aspect: float = 1080 / 1920,
              zoom: float = 1.0, scene_cuts: tuple[int, ...] | list[int] = ()) -> list[CropKey]:
    """One-Euro smoothed subject path (source ms), reset at scene cuts, with headroom/lead-room and safe-area clamps.

    The path is sparse (0.4 s), speed- and jerk-bounded so the camera glides instead of whipping, and each scene
    starts a fresh filter and velocity state so a cut never pulls the camera across it.
    """
    if len([x for x in boxes if src_in <= x.t_ms <= src_out]) < rules["min_track_boxes"] or src_out <= src_in:
        return []
    cuts = sorted({int(cut) for cut in scene_cuts if src_in < int(cut) < src_out})
    starts = [src_in] + cuts
    ends = [cut - 1 for cut in cuts] + [src_out]
    keys: list[CropKey] = []
    for a, b in zip(starts, ends):
        if b <= a:
            continue
        keys += _segment_keys(boxes, a, b, rules, provider, steady, frame, aspect, zoom, dead_zone)
    return keys


def _emphasis_events(project, asset_id: str) -> list[tuple[int, int]]:
    path = getattr(project, "analysis_path", None)
    if path is None:
        return []
    rep = read_json(path(f"audio_events_{asset_id}.json"), {}) or {}
    out = []
    for ev in rep.get("events") or []:
        if ev.get("type") == "emphasis":
            try:
                out.append((int(ev["start_ms"]), int(ev["end_ms"])))
            except (KeyError, TypeError, ValueError):
                continue
    return sorted(out)


def _scene_cuts(project, asset_id: str, src_in: int, src_out: int) -> list[int]:
    loader = getattr(project, "load_scenes", None)
    if loader is None:
        return []
    try:
        scenes = loader()
    except Exception:  # noqa: BLE001 - a stub project may not have scenes
        return []
    return sorted({int(s.start_ms) for s in scenes if s.asset_id == asset_id and src_in < s.start_ms < src_out})


class Framer(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        o, out = ctx.objective, AgentOutput()
        dirs = o.get("directives") or [{"change_type": "framing.auto", "params": {}}]
        focus_dir = next((d for d in dirs if d["change_type"] == "framing.focus"), None)
        fparams = (focus_dir or {}).get("params", {})
        zoom = fparams.get("action") if fparams.get("action") in ("in", "out") else None
        punch = fparams.get("action") in ("punch_in", "emphasis") or bool(fparams.get("emphasis"))
        target = fparams.get("clip_id") or fparams.get("clip_ids")
        scope = set(o.get("scope_clip_ids") or []) or {c.id for c in ctx.plan.clips}
        if target:
            scope = ({target} if isinstance(target, str) else set(target)) & scope
        R = ctx.rules
        aspect = ctx.plan.profile.width / ctx.plan.profile.height
        octx = None
        if punch:
            assets = ctx.project.assets() if hasattr(ctx.project, "assets") else []
            transcripts = ctx.project.transcripts() if hasattr(ctx.project, "transcripts") else {}
            octx = OpContext(assets={a.asset_id: a for a in assets}, transcripts=transcripts, actor="ai")
        ops_out: list[dict] = []
        sim = ctx.plan
        paths = active = ambiguous = stabilized = multi = 0
        punches: list[dict] = []
        for orig in list(ctx.plan.clips):
            if orig.id not in scope or orig.locked or orig.crop.mode == "blur_fit":
                continue
            clip_ids = [orig.id]
            if punch and octx is not None:
                trial, p_ops, p_claims, clip_ids = self._punch_clip(ctx.project, sim, orig, octx, R)
                if p_ops:
                    sim, ops_out, punches = trial, ops_out + p_ops, punches + p_claims
            for cid in clip_ids:
                clip = next(c for c in sim.clips if c.id == cid)
                c_ops, info = self._frame_clip(ctx, clip, R, aspect, zoom)
                if not c_ops and not info["counted"]:
                    continue
                ops_out += c_ops
                paths += info["path"]
                active += info["active"]
                ambiguous += info["ambiguous"]
                stabilized += info["stabilized"]
                multi += info["multi"]
        out.ops = ops_out
        note = f"framed {paths} clip(s) on the subject" if paths else "no subject tracks in range: framing left as it was"
        if active:
            note += f"; {active} on the active speaker"
        if multi:
            note += f"; {multi} multi-person wide shot(s)"
        if ambiguous:
            note += f"; {ambiguous} clip(s) where speaker/face mapping was ambiguous"
        if punches:
            note += f"; {len(punches)} emphasis punch-in(s)"
        if stabilized:
            note += f"; {stabilized} stabilized by widening the crop smoothing"
        out.decision_notes.append(note)
        out.handoffs["renderer"] = "Crop paths are ready." if paths else "No framing change."
        out.data = {"clips": paths, "zoom": zoom, "active_speaker": active, "ambiguous": ambiguous, "stabilized": stabilized,
                    "multi_person": multi, "punch_ins": punches}
        return out

    def _frame_clip(self, ctx: AgentContext, c, R: dict, aspect: float, zoom: str | None) -> tuple[list[dict], dict]:
        ops_out: list[dict] = []
        info = {"counted": False, "path": 0, "active": 0, "ambiguous": 0, "stabilized": 0, "multi": 0}
        if zoom in ("in", "out"):
            factor = R["zoom_step"] if zoom == "in" else 1 / R["zoom_step"]
            z = max(1.0, min(R["max_zoom"], round(c.crop.zoom * factor, 3)))
            if z != c.crop.zoom:
                ops_out.append({"tool": "set_crop", "params": {"clip_id": c.id, "zoom": z}})
                c = c.model_copy(update={"crop": c.crop.model_copy(update={"zoom": z})})
        shake = 0.0
        if ctx.toolbelt is not None:
            shake = float(ctx.toolbelt.call("estimate_shake", asset_id=c.asset_id, start_ms=c.src_in_ms, end_ms=c.src_out_ms).get("shake") or 0.0)
        steady = shake >= R["shake_threshold"]
        a = ctx.project.asset(c.asset_id)
        track, pick = subject_track(ctx.project, c, R, aspect)
        if track is None:
            return ops_out, info
        if pick["active"]:
            info["active"] = 1
        if pick["ambiguous"]:
            info["ambiguous"] = 1
        info["counted"] = True
        ctx.progress("framing", 0.5, f"following the subject in clip {c.id}")
        cuts = _scene_cuts(ctx.project, c.asset_id, c.src_in_ms, c.src_out_ms)
        # Multi-person split framing: when 2+ faces are visible but don't fit one wide crop,
        # split the clip at the midpoint and give each person their own crop path.
        # Check split BEFORE applying multi zoom (zoom=1.0 makes faces fit).
        provider, ftracks = ctx.project.load_faces(c.asset_id)
        visible = visible_tracks(ftracks, c.src_in_ms, c.src_out_ms)
        if len(visible) >= 2:
            combined = multi_boxes(visible, c.src_in_ms, c.src_out_ms, int(R.get("multi_sync_ms", 600)))
            if combined and not multi_fits(combined, R, (a.width, a.height), aspect, c.crop.zoom):
                split_ops, split_info = self._split_multi_person(ctx, c, visible, R, aspect)
                if split_ops:
                    ops_out += split_ops
                    info["counted"] = True
                    info["path"] = 1
                    info["multi"] = len(split_segments := [s for s in split_ops if s["tool"] == "set_crop_path"])
                    return ops_out, info
        if pick["multi"]:
            info["multi"] = 1
            if c.crop.zoom != 1.0:
                ops_out.append({"tool": "set_crop", "params": {"clip_id": c.id, "zoom": 1.0}})
                c = c.model_copy(update={"crop": c.crop.model_copy(update={"zoom": 1.0})})
        path = plan_path(track.boxes, c.src_in_ms, c.src_out_ms, R, pick["provider"], steady=steady,
                         dead_zone=R["stable_dead_zone"] if steady else 0.0,
                         frame=(a.width, a.height), aspect=aspect, zoom=c.crop.zoom, scene_cuts=cuts)
        if path and [k.model_dump() for k in path] != [k.model_dump() for k in c.crop.path]:
            ops_out.append({"tool": "set_crop_path", "params": {"clip_id": c.id, "path": [k.model_dump() for k in path]}})
            info["path"] = 1
            info["stabilized"] = int(steady)
        return ops_out, info

    def _split_multi_person(self, ctx: AgentContext, c, visible: list, R: dict, aspect: float) -> tuple[list[dict], dict]:
        """Split a clip into per-person segments when faces don't fit one wide crop.
        Returns (ops_out, info). ops_out contains split_clip + set_crop_path ops."""
        ops_out: list[dict] = []
        info = {"counted": True, "path": 0, "active": 0, "ambiguous": 0, "stabilized": 0, "multi": 0}
        a = ctx.project.asset(c.asset_id)
        mid = (c.src_in_ms + c.src_out_ms) // 2
        # Don't split if segments would be too short
        if mid - c.src_in_ms < R.get("min_clip_ms", 300) or c.src_out_ms - mid < R.get("min_clip_ms", 300):
            return ops_out, info
        assets = getattr(ctx.project, "assets", None)
        transcripts = getattr(ctx.project, "transcripts", None)
        if assets is None or transcripts is None:
            return ops_out, info  # stub project can't supply the op context: skip the split
        octx = OpContext(assets={asset.asset_id: asset for asset in assets()}, transcripts=transcripts(), actor="ai")
        try:
            trial, _msg, _w = ops.execute(ctx.plan, "split_clip", {"clip_id": c.id, "at_src_ms": mid}, octx)
            ops_out.append({"tool": "split_clip", "params": {"clip_id": c.id, "at_src_ms": mid}})
        except OpError:
            return ops_out, info
        # Find the right segment's new clip ID
        before = {c.id}
        right_id = next((clip.id for clip in trial.clips if clip.id not in before), None)
        if right_id is None:
            return ops_out, info
        # Left segment: person 1, right segment: person 2
        for seg_start, seg_end, seg_id, track in [
            (c.src_in_ms, mid, c.id, visible[0]),
            (mid, c.src_out_ms, right_id, visible[1]),
        ]:
            cuts = _scene_cuts(ctx.project, c.asset_id, seg_start, seg_end)
            path = plan_path(track.boxes, seg_start, seg_end, R, track.track_id,
                             steady=False, dead_zone=0.0,
                             frame=(a.width, a.height), aspect=aspect, zoom=1.0, scene_cuts=cuts)
            if path:
                ops_out.append({"tool": "set_crop_path", "params": {"clip_id": seg_id, "path": [k.model_dump() for k in path]}})
        return ops_out, info

    def _punch_clip(self, project, sim, clip, octx: OpContext, R: dict):
        """Split a clip around measured emphasis spans and punch the middle pieces in; returns (plan, ops, claims, piece_ids)."""
        z_base = clip.crop.zoom
        z_target = round(min(float(R["max_zoom"]), z_base * float(R["emphasis_zoom"])), 3)
        if z_target <= z_base:
            return sim, [], [], [clip.id]
        tr = octx.transcripts.get(clip.asset_id)
        words = tr.words if tr is not None and not getattr(tr, "is_placeholder", False) else []

        def snap(ms: int, edge: str) -> int:
            for w in words:
                if w.start_ms < ms < w.end_ms:
                    return w.start_ms if edge == "in" else w.end_ms
            return ms

        min_piece, min_ev = int(R["min_punch_piece_ms"]), int(R["emphasis_min_ms"])
        chosen: list[tuple[int, int]] = []
        for s, e in _emphasis_events(project, clip.asset_id):
            ss, ee = snap(s, "in"), snap(e, "out")
            if ss < clip.src_in_ms + min_piece or ee > clip.src_out_ms - min_piece or ee - ss < min_ev:
                continue
            if chosen and ss < chosen[-1][1] + min_piece:
                continue
            chosen.append((ss, ee))
            if len(chosen) >= int(R["max_emphasis_punch_ins"]):
                break
        if not chosen:
            return sim, [], [], [clip.id]
        trial, clip_ops, claims, piece_ids = sim, [], [], [clip.id]
        remaining = clip.id
        try:
            for s, e in chosen:
                before = {c.id for c in trial.clips}
                trial, _msg, _w = ops.execute(trial, "split_clip", {"clip_id": remaining, "at_src_ms": s}, octx)
                mid_id = next(c.id for c in trial.clips if c.id not in before)
                clip_ops.append({"tool": "split_clip", "params": {"clip_id": remaining, "at_src_ms": s}})
                piece_ids.append(mid_id)
                before = {c.id for c in trial.clips}
                trial, _msg, _w = ops.execute(trial, "split_clip", {"clip_id": mid_id, "at_src_ms": e}, octx)
                right_id = next(c.id for c in trial.clips if c.id not in before)
                clip_ops.append({"tool": "split_clip", "params": {"clip_id": mid_id, "at_src_ms": e}})
                piece_ids.append(right_id)
                remaining = right_id
                trial, _msg, _w = ops.execute(trial, "set_crop", {"clip_id": mid_id, "zoom": z_target}, octx)
                clip_ops.append({"tool": "set_crop", "params": {"clip_id": mid_id, "zoom": z_target}})
                mid = next(c for c in trial.clips if c.id == mid_id)
                claims.append({"clip_id": mid_id, "event_start_ms": s, "event_end_ms": e,
                               "src_in_ms": mid.src_in_ms, "src_out_ms": mid.src_out_ms, "zoom": z_target})
        except OpError:
            return sim, [], [], [clip.id]
        return trial, clip_ops, claims, piece_ids


AGENT = Framer

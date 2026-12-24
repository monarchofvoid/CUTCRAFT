from __future__ import annotations

import re

from ...core import ops
from ...core.ops import OpContext, OpError
from ...core.store import read_json
from ...core.timebase import clip_length_ms, layout, plan_duration_ms, words_for_clip
from ...core.txn import _locked_clip_ids
from ...media.beats import nearest_beat
from ...media.ffmpeg import ffmpeg
from ...media.audio_features import load_mono
from ..base import Agent, AgentContext, AgentOutput

DEFAULT_DIRECTIVES = [{"change_type": "timing.tighten", "params": {}}, {"change_type": "timing.remove_filler", "params": {}}]
ORDER = ["content.remove", "content.exclude", "timing.remove_filler", "timing.remove_breath", "timing.tighten", "timing.loosen", "timing.fit_duration",
         "timing.merge_tiny", "timing.beat_sync", "transition.set"]


def _tok(s: str) -> str:
    return re.sub(r"[^\w\u0900-\u097f]+", "", s.lower())


def _snap_to_zero_crossing(wav_path, target_ms: int, window_ms: int = 15) -> int:
    """Snap a cut edge to the nearest audio zero-crossing within window_ms to avoid clicks.
    Returns the snapped time in ms (falls back to target_ms if no crossing found).
    Checks at a 5 ms grid, matching the no_clicks_at_cuts gate tolerance scan."""
    import numpy as np
    try:
        data, sr = load_mono(wav_path)
        i = int(target_ms * sr / 1000)
        if i < 1 or i >= len(data) - 1:
            return target_ms
        # exact position already at a zero crossing
        if np.signbit(data[i - 1]) != np.signbit(data[i]):
            return target_ms
        # scan every sample within the window (in ms, converted to samples)
        tol_samples = max(1, int(window_ms * sr / 1000))
        for d in range(-tol_samples, tol_samples + 1):
            j = i + d
            if 0 < j < len(data) - 1 and np.signbit(data[j - 1]) != np.signbit(data[j]):
                return j * 1000 // sr
        return target_ms
    except Exception:  # noqa: BLE001 - fall back to the raw edge
        return target_ms


def _out_edge_safe(clip, asset, transcript, silences, new_out: int, up_to: int, min_ms: int) -> bool:
    """Can the clip's tail move to new_out without cutting a word or duplicating the next clip's head?"""
    if new_out > up_to or new_out > asset.duration_ms or new_out < clip.src_in_ms + min_ms:
        return False
    lo, hi = sorted((clip.src_out_ms, new_out))
    if transcript is None or transcript.is_placeholder:  # no words to trust: only move inside measured silence
        return any(s.start_ms <= lo and hi <= s.end_ms for s in silences)
    words = transcript.words
    if new_out < clip.src_out_ms:  # trimming: never drop a word that was in the cut
        last = max([w.end_ms for w in words if (w.start_ms + w.end_ms) // 2 < clip.src_out_ms] or [0])
        if new_out < last:
            return False
    return not any(w.start_ms < new_out < w.end_ms for w in words)  # never put an edge inside a word


class Sim:
    """Applies ops to a working copy so an unusable edit is skipped (and reported) instead of failing the whole atomic batch."""

    def __init__(self, ctx: AgentContext):
        self.plan = ctx.plan
        self.project = ctx.project
        self.octx = OpContext(assets={a.asset_id: a for a in ctx.project.assets()}, transcripts=ctx.project.transcripts(), actor="ai")  # type: ignore[arg-type]
        self.ops: list[dict] = []

    def try_(self, tool: str, params: dict) -> bool:
        try:
            new, _msg, _w = ops.execute(self.plan, tool, params, self.octx)
        except OpError:
            return False
        self.plan = new
        self.ops.append({"tool": tool, "params": params})
        return True

    @property
    def locked(self) -> set:
        return _locked_clip_ids(self.plan)

    def words(self, clip):
        return words_for_clip(clip, self.octx.transcripts.get(clip.asset_id))

    @property
    def dur(self) -> int:
        return plan_duration_ms(self.plan)


class FineCutter(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        o, R = ctx.objective, ctx.rules
        dirs = {d["change_type"]: d.get("params", {}) for d in (o.get("directives") or DEFAULT_DIRECTIVES)}
        if not o.get("directives") and ctx.plan.brief.music:
            dirs["timing.beat_sync"] = {}  # a music-led create cuts on the pulse when the music has one
        sim, notes, out = Sim(ctx), [], AgentOutput()
        marks: list[dict] = []
        scope = set(o.get("scope_clip_ids") or []) or {c.id for c in ctx.plan.clips}
        whole = scope >= {c.id for c in ctx.plan.clips}
        style = ctx.plan.brief.style
        prof = dict(R["profiles"].get(style, R["profiles"]["balanced"]))
        for ct in ORDER:
            if ct not in dirs:
                continue
            ctx.progress("cut", 0.2 + 0.1 * ORDER.index(ct), ct)
            before_ids = {c.id for c in sim.plan.clips}
            p = dirs[ct]
            if ct == "content.remove":
                notes += self._remove(sim, scope, whole)
            elif ct == "content.exclude":
                notes += self._exclude(sim, scope, p.get("phrase", ""))
            elif ct == "timing.remove_filler":
                notes += self._filler(sim, scope, R)
            elif ct == "timing.remove_breath":
                notes += self._breath_removal(sim, scope, R)
            elif ct == "timing.tighten":
                pr = R["snappy_override"] if p.get("style") == "snappy" else prof
                notes += self._tighten(sim, scope, whole, pr, R["turn_keep_ms"])
            elif ct == "timing.loosen":
                notes += self._loosen(sim, scope, R)
            elif ct == "timing.fit_duration":
                notes += self._fit(ctx, sim, scope, float(p.get("target_s") or 0), R)
            elif ct == "timing.merge_tiny":
                notes += self._tiny(sim, scope, p, R)
            elif ct == "timing.beat_sync":
                ns, marks = self._beat_sync(ctx, sim, scope, R)
                notes += ns
            elif ct == "transition.set":
                notes += self._transitions(sim, scope, p.get("kind", "cut"))
            scope |= {c.id for c in sim.plan.clips} - before_ids   # pieces split from in-scope clips stay in scope
        punches = self._punch_in(ctx, sim, scope, R)
        if punches:
            notes.append(f"hid {len(punches)} jump cut(s) with alternating punch-in ({float(R['punch_in_zoom']):.2f}x)")
        # Snap every hard cut edge to the nearest audio zero crossing so the no_clicks_at_cuts gate passes.
        # tighten_silences / edit_transcript_range cut at word boundaries, which are rarely at zero crossings.
        # Scope-limited: trimming an out-of-scope clip by a few ms still counts as
        # altering it outside the requested part (QA scope_unchanged -> revert).
        notes += self._snap_cut_edges(sim, scope, R)
        out.ops = sim.ops
        out.decision_notes += notes or ["nothing needed changing: pacing already matches"]
        out.data = {"ops": len(sim.ops), "duration_before_ms": plan_duration_ms(ctx.plan), "duration_after_ms": sim.dur, "beat_sync": marks, "punch_ins": punches}
        out.handoffs["captioner"] = "Timing changed: re-check caption grouping." if sim.ops else "No timing change."
        return out

    def _punch_in(self, ctx: AgentContext, sim: Sim, scope: set, R: dict) -> list[dict]:
        """Hide jump cuts this task created or touched: adjacent same-take pieces with a removed gap and the same
        framing alternate zoom levels, so the cut reads as an intentional punch-in instead of a skip."""
        before = {c.id: c.model_dump() for c in ctx.plan.clips}
        changed = {c.id for c in sim.plan.clips if before.get(c.id) != c.model_dump()}
        gap_min, zoom = R["jump_cut_min_gap_ms"], float(R["punch_in_zoom"])
        done: list[dict] = []
        placed = layout(sim.plan)
        for p, nxt in zip(placed, placed[1:]):
            cur = {c.id: c for c in sim.plan.clips}      # re-read: earlier punch-ins in this pass change zoom
            a, b = cur.get(p.clip.id), cur.get(nxt.clip.id)
            if a is None or b is None or a.asset_id != b.asset_id or b.transition_in.kind != "cut":
                continue
            if b.src_in_ms - a.src_out_ms <= gap_min or not ({a.id, b.id} & changed):
                continue
            if b.id not in scope:
                continue  # zooming an out-of-scope clip is a visual change outside the requested part
            if b.crop.mode != "fill" or a.crop.path or b.crop.path:
                continue
            if abs(a.crop.zoom - b.crop.zoom) > 1e-6:
                continue                                  # already alternating
            if abs(b.crop.zoom - 1.0) > 1e-6 or b.id in sim.locked:
                continue                                  # preserve custom framing and locked clips
            if sim.try_("set_crop", {"clip_id": b.id, "zoom": zoom}):
                done.append({"clip_id": b.id, "after_clip_id": a.id, "zoom": zoom})
        return done

    # ------------------------------------------------------------------------------------------ operations
    def _remove(self, sim: Sim, scope: set, whole: bool) -> list[str]:
        ids = [c.id for c in sim.plan.clips if c.id in scope and c.id not in sim.locked]
        if whole or len(ids) >= len(sim.plan.clips):
            return ["did not remove anything: that would delete the whole video (tag the part to remove)"]
        n = sum(1 for i in ids if sim.try_("delete_clip", {"clip_id": i}))
        skipped = len([c for c in sim.plan.clips if c.id in scope and c.id in sim.locked])
        return [f"removed {n} clip(s) from the part you tagged" + (f"; {skipped} locked clip(s) kept" if skipped else "")] if n else ["nothing removed (the tagged clips are locked)"]

    def _filler(self, sim: Sim, scope: set, R: dict) -> list[str]:
        fill = {_tok(f) for f in R["filler_words"]}
        total = sum(len(sim.words(c)) for c in sim.plan.clips) or 1
        budget = int(total * R["filler_max_share"])
        cands: dict[str, list] = {}
        for c in sim.plan.clips:
            if c.id in scope and c.id not in sim.locked:
                allw = sim.octx.transcripts.get(c.asset_id)
                for w in sim.words(c):
                    if _tok(w.text) in fill and (w.end_ms - w.start_ms) <= R["filler_max_ms"]:
                        cands.setdefault(c.id, []).append((w, allw))
        done, kinds = 0, {}
        for cid, items in cands.items():
            for w, tr in sorted(items, key=lambda x: -x[0].start_ms):      # right to left: the left piece keeps the clip id
                if done >= budget:
                    break
                nxt = next((x for x in (tr.words if tr else []) if x.start_ms >= w.end_ms and x is not w), None)
                tail = max(0, min(200, (nxt.start_ms - w.end_ms) - 40)) if nxt else 0
                if sim.try_("edit_transcript_range", {"clip_id": cid, "src_start_ms": w.start_ms, "src_end_ms": w.end_ms + tail}):
                    done += 1
                    kinds[_tok(w.text)] = kinds.get(_tok(w.text), 0) + 1
        if not done:
            return ["no filler words to remove"] if cands == {} else ["filler words found but none could be removed without cutting real speech"]
        return [f"removed {done} filler word(s) (" + ", ".join(f"{k} x{v}" for k, v in kinds.items()) + ")"]

    def _breath_removal(self, sim: Sim, scope: set, R: dict) -> list[str]:
        """Remove measured breath/lip-smack events from the transcript (room-tone fill for the audio
        chain is handled by the Dialogue Engineer). Uses edit_transcript_range so captions stay in sync."""
        done = 0
        for c in sim.plan.clips:
            if c.id in scope and c.id not in sim.locked:
                ev_path = sim.project.analysis_path(f"audio_events_{c.asset_id}.json")
                ev_report = read_json(ev_path, None)
                if not ev_report:
                    continue
                events = [e for e in ev_report.get("events", []) if e.get("type") in ("breath", "lip_smack")]
                tr = sim.octx.transcripts.get(c.asset_id)
                if not tr or tr.is_placeholder or not tr.words:
                    continue
                for ev in sorted(events, key=lambda e: -e["start_ms"]):  # right to left: left piece keeps clip id
                    s, e = ev["start_ms"], ev["end_ms"]
                    if s < c.src_in_ms or e > c.src_out_ms:
                        continue  # event outside this clip's range
                    # snap to word edges: don't cut inside a word
                    words = tr.words
                    ws = next((w.start_ms for w in words if w.start_ms >= s), None)
                    we = next((w.end_ms for w in reversed(words) if w.end_ms <= e), None)
                    if ws is None or we is None or we > ws:
                        continue  # breath inside a word, not in a pause: don't cut speech
                    if sim.try_("edit_transcript_range", {"clip_id": c.id, "src_start_ms": we, "src_end_ms": ws}):
                        done += 1
        if not done:
            return ["no breath/lip-smack events in range"]
        return [f"removed {done} breath event(s) from transcript (room-tone fill by Dialogue Engineer)"]

    def _tighten(self, sim: Sim, scope: set, whole: bool, pr: dict, turn_keep: int = 0) -> list[str]:
        before = sim.dur
        ids = [] if whole else [c.id for c in sim.plan.clips if c.id in scope]
        if sim.try_("tighten_silences", {"max_gap_ms": pr["max_gap_ms"], "keep_ms": pr["keep_ms"], "turn_keep_ms": turn_keep, "clip_ids": ids}):
            return [f"removed {(before - sim.dur) / 1000:.1f}s of dead air (pauses over {pr['max_gap_ms']} ms)"]
        return ["no pauses longer than " + f"{pr['max_gap_ms']} ms to remove"]

    def _loosen(self, sim: Sim, scope: set, R: dict) -> list[str]:
        n = 0
        for c in list(sim.plan.clips):
            if c.id not in scope or c.id in sim.locked:
                continue
            a = sim.octx.assets.get(c.asset_id)
            tr = sim.octx.transcripts.get(c.asset_id)
            if not a or not tr or tr.is_placeholder:
                continue
            prev_end = max([w.end_ms for w in tr.words if w.end_ms <= c.src_in_ms] or [0])
            next_start = min([w.start_ms for w in tr.words if w.start_ms >= c.src_out_ms] or [a.duration_ms])
            new_in = c.src_in_ms - int(min(R["loosen_head_ms"], max(0, c.src_in_ms - prev_end) / 2))
            new_out = c.src_out_ms + int(min(R["loosen_tail_ms"], max(0, next_start - c.src_out_ms) / 2))
            new_out = min(new_out, a.duration_ms)
            if (c.src_in_ms - new_in) + (new_out - c.src_out_ms) >= 40 and sim.try_("trim_clip", {"clip_id": c.id, "src_in_ms": max(0, new_in), "src_out_ms": new_out, "snap_to_words": False}):
                n += 1
        return [f"added breathing room around {n} cut(s)"] if n else ["no room to add around the cuts"]

    def _fit(self, ctx: AgentContext, sim: Sim, scope: set, target_s: float, R: dict) -> list[str]:
        if target_s <= 0:
            return []
        target, notes = int(target_s * 1000), []
        floor = int(target * R["fit_floor_share"])
        if sim.dur <= target * 1.05:
            return [f"already within {target_s:.0f}s"]
        start = sim.dur
        notes += self._tighten(sim, scope, scope >= {c.id for c in sim.plan.clips}, R["profiles"]["punchy"], R["turn_keep_ms"])
        if sim.dur > target * 1.05:
            notes += self._filler(sim, scope, R)
        if sim.dur > target * 1.05:
            value = {c.candidate_id: c.total for c in ctx.project.load_candidates()}
            dropped = 0
            while sim.dur > target * 1.05 and len(sim.plan.clips) > 1:
                pool = [c for c in sim.plan.clips if c.role != "hook" and c.id in scope and c.id not in sim.locked and sim.dur - clip_length_ms(c) >= floor]
                if not pool:
                    break
                victim = min(pool, key=lambda c: (value.get(c.candidate_id, 0.5), clip_length_ms(c)))
                if not sim.try_("delete_clip", {"clip_id": victim.id}):
                    break
                dropped += 1
            if dropped:
                notes.append(f"dropped {dropped} lowest-value clip(s) to fit {target_s:.0f}s")
        if sim.dur > target * 1.05:
            last = next((c for c in reversed(sim.plan.clips) if c.id in scope and c.id not in sim.locked), None)
            if last is not None:
                need = sim.dur - target
                new_out = last.src_out_ms - int(need * last.speed)
                if clip_length_ms(last) - need >= 1500 and sim.try_("trim_clip", {"clip_id": last.id, "src_out_ms": new_out}):
                    notes.append(f"shortened the last clip by {need / 1000:.1f}s")
        notes.append(f"length {start / 1000:.1f}s -> {sim.dur / 1000:.1f}s (target {target_s:.0f}s)")
        return notes

    def _beat_sync(self, ctx: AgentContext, sim: Sim, scope: set, R: dict) -> tuple[list[str], list[dict]]:
        """Move each hard cut onto the nearest measured beat, but only into silence - never through speech."""
        grid = next((g for a in ctx.project.assets() if a.role == "music"
                     and (g := ctx.project.load_beats(a.asset_id)) and g.beats_ms), None)
        if grid is None:
            return ["no measured music pulse: cuts stay where the speech ends"], []
        snap, tol, used = R["beat_snap_ms"], R["beat_alignment_ms"], set()
        for _ in range(2 * len(sim.plan.clips) + 2):
            placed, moved_now = layout(sim.plan), False
            for p, nxt in zip(placed, placed[1:]):
                if nxt.clip.transition_in.kind != "cut":
                    continue  # v1 aligns hard cuts; a blended transition has no single beat moment
                beat, err = nearest_beat(grid.beats_ms, p.tl_end_ms)
                if beat in used:
                    continue
                if abs(err) <= tol:
                    used.add(beat)
                    continue
                if abs(err) > snap or p.clip.id not in scope or p.clip.id in sim.locked:
                    continue
                cl, a = p.clip, sim.octx.assets.get(p.clip.asset_id)
                if not a:
                    continue
                want = cl.src_out_ms - round(err * cl.speed)
                # zero-crossing-aware cut point: snap to nearest audio zero crossing to avoid clicks
                wav = sim.octx.project.resolve(a.audio_path) if a.audio_path else None
                if wav and wav.exists():
                    want = _snap_to_zero_crossing(wav, want, R.get("zero_crossing_window_ms", 15))
                same = nxt.clip.asset_id == cl.asset_id and nxt.clip.src_in_ms > cl.src_out_ms
                up_to = nxt.clip.src_in_ms if same else a.duration_ms
                safe = _out_edge_safe(cl, a, sim.octx.transcripts.get(cl.asset_id), ctx.project.load_silences(cl.asset_id),
                                      want, up_to, R["min_clip_ms"])
                if not safe:
                    continue
                if sim.try_("trim_clip", {"clip_id": cl.id, "src_in_ms": cl.src_in_ms, "src_out_ms": min(want, up_to), "snap_to_words": False}):
                    moved_now = True
                    break
            if not moved_now:
                break
        marks, missed = [], 0
        placed = layout(sim.plan)
        for p, nxt in zip(placed, placed[1:]):
            if nxt.clip.transition_in.kind != "cut":
                continue
            beat, err = nearest_beat(grid.beats_ms, p.tl_end_ms)
            if abs(err) <= tol:
                marks.append({"clip_id": p.clip.id, "cut_ms": p.tl_end_ms, "beat_ms": beat, "error_ms": err})
            else:
                missed += 1
        worst = max((abs(m["error_ms"]) for m in marks), default=0)
        note = f"aligned {len(marks)} cut(s) to the {grid.bpm:.0f} BPM pulse (worst {worst} ms)"
        if missed:
            note += f"; {missed} cut(s) left where speech needed them"
        return [note], marks

    def _tiny(self, sim: Sim, scope: set, p: dict, R: dict) -> list[str]:
        lim = int(p.get("min_ms") or R["min_clip_ms"])
        ids = [c.id for c in sim.plan.clips if c.id in scope and (not p.get("clip_ids") or c.id in p["clip_ids"]) and clip_length_ms(c) < lim and c.id not in sim.locked]
        n = 0
        for i in ids:
            if len(sim.plan.clips) > 1 and sim.try_("delete_clip", {"clip_id": i}):
                n += 1
        return [f"removed {n} fragment(s) shorter than {lim} ms"] if n else []

    def _exclude(self, sim: Sim, scope: set, phrase: str) -> list[str]:
        from ...qa.requirements import content_tokens, topical_match

        toks = content_tokens(phrase)
        if not toks:
            return []
        cuts = 0
        for _ in range(6):
            hit_clip = None
            for c in sim.plan.clips:
                if c.id not in scope or c.id in sim.locked:
                    continue
                ws = sim.words(c)
                found, hit, idx = topical_match([_tok(w.text) for w in ws], phrase, ratio=0.8)
                if found:
                    win = ws[idx: idx + max(12, 3 * len(toks))]
                    marks = [w for w in win if _tok(w.text) in set(hit)]
                    if marks:
                        hit_clip = (c, marks[0].start_ms, marks[-1].end_ms)
                        break
            if not hit_clip:
                break
            c, a, b = hit_clip
            share = (b - a) / max(1, c.src_out_ms - c.src_in_ms)
            if share > 0.6 or (c.src_out_ms - c.src_in_ms) - (b - a) < 1200:
                ok = len(sim.plan.clips) > 1 and sim.try_("delete_clip", {"clip_id": c.id})
            else:
                ok = sim.try_("edit_transcript_range", {"clip_id": c.id, "src_start_ms": a, "src_end_ms": b})
            if not ok:
                break
            cuts += 1
        return [f"removed {cuts} passage(s) mentioning '{phrase}'"] if cuts else [f"could not remove '{phrase}' safely (locked, or removing it would leave nothing)"]

    def _transitions(self, sim: Sim, scope: set, kind: str) -> list[str]:
        n = 0
        for p in layout(sim.plan):
            c = p.clip
            if p.index == 0 or c.id not in scope or c.id in sim.locked:
                continue
            if c.transition_in.kind == kind:
                continue
            if sim.try_("set_transition", {"clip_id": c.id, "kind": kind, "duration_ms": 0 if kind == "cut" else 400}):
                n += 1
        return [f"set {n} transition(s) to {kind}"] if n else ["transitions already as requested"]

    def _snap_cut_edges(self, sim: Sim, scope: set, R: dict) -> list[str]:
        """Snap every hard cut edge to the nearest audio zero crossing (within zero_crossing_window_ms)
        so no click is audible at the cut. tighten_silences / edit_transcript_range cut at word
        boundaries, which are rarely at zero crossings."""
        notes: list[str] = []
        tol = int(R.get("zero_crossing_window_ms", 15))
        placed = layout(sim.plan)
        snapped = 0
        for p, nxt in zip(placed, placed[1:]):
            a, b = p.clip, nxt.clip
            if a.asset_id != b.asset_id or b.transition_in.kind != "cut":
                continue
            asset = sim.octx.assets.get(a.asset_id)
            if not asset or not asset.audio_path:
                continue
            wav = sim.project.resolve(asset.audio_path)
            if not wav.exists():
                continue
            # Check both edges independently: tighten_silences can leave a.src_out_ms != b.src_in_ms.
            for clip_id, edge_ms in ((a.id, a.src_out_ms), (b.id, b.src_in_ms)):
                if clip_id not in scope:
                    continue
                snapped_edge = _snap_to_zero_crossing(wav, edge_ms, tol)
                if snapped_edge == edge_ms:
                    continue  # already at a zero crossing
                # Re-read the clip from the live plan (earlier trims may have changed it).
                cur = next((c for c in sim.plan.clips if c.id == clip_id), None)
                if cur is None:
                    continue
                if clip_id == a.id:
                    params = {"clip_id": clip_id, "src_in_ms": cur.src_in_ms, "src_out_ms": snapped_edge, "snap_to_words": False}
                else:
                    params = {"clip_id": clip_id, "src_in_ms": snapped_edge, "src_out_ms": cur.src_out_ms, "snap_to_words": False}
                if sim.try_("trim_clip", params):
                    snapped += 1
        if snapped:
            notes.append(f"snapped {snapped} cut edge(s) to zero crossings")
        return notes


AGENT = FineCutter

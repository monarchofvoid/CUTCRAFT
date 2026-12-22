from __future__ import annotations

from statistics import median

from ...core.schemas import AUDIO_STEPS
from ..base import Agent, AgentContext, AgentOutput

PROBLEM_STEPS = {"hum": "dehum", "hiss": "dehiss", "clicks": "declick", "pops": "declick", "wind": "highpass",
                 "rumble": "highpass", "muddy": "eq", "muffled": "eq", "deess": "deess", "harsh": "deess",
                 "reverb": "deverb"}


def _measure(ctx: AgentContext, c, steps: list[str] = (), gain_db: float = 0.0) -> dict:
    if ctx.toolbelt is not None:
        st = ctx.toolbelt.call("measure_dialogue", asset_id=c.asset_id, start_ms=c.src_in_ms, end_ms=c.src_out_ms,
                               steps=steps, gain_db=gain_db)
    else:
        from ...media.dialogue import measure_range

        raw = measure_range(ctx.project, c.asset_id, c.src_in_ms, c.src_out_ms, steps, gain_db)
        st = {"has_audio": raw is not None, **(raw or {})}
    return st


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


class DialogueEngineer(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        o, out, R = ctx.objective, AgentOutput(), ctx.rules
        dirs = [d for d in (o.get("directives") or []) if d["change_type"] == "audio.cleanup"]
        scope = set(o.get("scope_clip_ids") or []) or {c.id for c in ctx.plan.clips}
        wanted = {PROBLEM_STEPS[p] for d in dirs for p in (d["params"].get("problems") or []) if p in PROBLEM_STEPS}
        chains: dict[str, list[str]] = {}
        ops: list[dict] = []
        notes: list[str] = []

        # Load diarisation for per-speaker level matching
        diar = None
        for c in ctx.plan.clips:
            if c.id not in scope or c.locked:
                continue
            d = ctx.project.load_diarisation(c.asset_id)
            if d is not None and d.turns:
                diar = d
                break

        for i, c in enumerate(ctx.plan.clips):
            if c.id not in scope or c.locked:
                continue
            st = _measure(ctx, c)
            if not st.get("has_audio"):
                continue
            steps = set(wanted)
            if not steps:  # auto mode: only what the measurement flags
                if st["hum_db"] > R["hum_prominence_db"]:
                    steps.add("dehum")
                if st["hiss_db"] > R["hiss_db"] and st["noise_floor_db"] > R["clean_floor_db"]:
                    steps.add("dehiss")
                if st["rumble_db"] > R["rumble_db"]:
                    steps.add("highpass")
                if st["clicks"] > R["click_count"]:
                    steps.add("declick")
                # dereverb: long RT60 or strong late reflections
                if st.get("rt60_ms", 0) > R.get("reverb_rt60_ms", 500):
                    steps.add("deverb")
            if dirs:
                steps |= {"eq", "compress"}  # a requested cleanup always gets light shaping after the repair
            steps = [s for s in AUDIO_STEPS if s in steps][: R["max_steps"]]
            chains[c.id] = steps
            if steps != c.audio_chain:
                ctx.progress("dialogue", i / max(1, len(ctx.plan.clips)), f"cleaning clip {i + 1}")
                ops.append({"tool": "set_audio_chain", "params": {"clip_id": c.id, "steps": steps}})
        if ops:
            notes.append(f"cleanup chain on {len(ops)} clip(s): {', '.join(sorted({s for st in chains.values() for s in st})) or 'nothing flagged'}")
        else:
            notes.append("no measured dialogue problem: the voice chain was left alone")

        # Per-speaker level matching using diarisation data
        speaker_levels: dict[str, list[float]] = {}
        speaker_clips: dict[str, list[str]] = {}
        if diar is not None:
            for cid, steps in chains.items():
                c = next(x for x in ctx.plan.clips if x.id == cid)
                st = _measure(ctx, c, steps, c.gain_db)
                if st.get("has_audio", True):  # toolbelt path may not include has_audio
                    # attribute this clip's speech level to the dominant speaker in its range
                    speaker = self._dominant_speaker(diar, c.src_in_ms, c.src_out_ms)
                    if speaker is not None:
                        speaker_levels.setdefault(speaker, []).append(st["speech_db"])
                        speaker_clips.setdefault(speaker, []).append(cid)
            # match each speaker to the median level across all speakers
            if len(speaker_levels) > 1:
                speaker_targets = {spk: median(levels) for spk, levels in speaker_levels.items()}
                global_target = median(speaker_targets.values())
                for speaker, target in speaker_targets.items():
                    delta_target = global_target - target
                    for cid in speaker_clips[speaker]:
                        c = next(x for x in ctx.plan.clips if x.id == cid)
                        delta = _clamp(delta_target, -R["max_gain_db"], R["max_gain_db"])
                        new_gain = round(_clamp(c.gain_db + delta, -30.0, 12.0), 1)
                        if abs(delta) >= R["min_gain_step_db"] and abs(new_gain - c.gain_db) >= 0.1:
                            ops.append({"tool": "set_clip_gain", "params": {"clip_id": cid, "gain_db": new_gain}})
                    spread = max(speaker_targets.values()) - min(speaker_targets.values())
                    notes.append(f"speaker levels matched (speaker spread was {spread:.1f} dB)")
        elif len(chains) > 1:
            # Fallback: per-clip matching when no diarisation
            levels = {}
            for cid, steps in chains.items():
                c = next(x for x in ctx.plan.clips if x.id == cid)
                st = _measure(ctx, c, steps, c.gain_db)
                levels[cid] = st.get("speech_db", 0) if st.get("has_audio", True) else 0
            target = median(levels.values())
            for cid, level in levels.items():
                c = next(x for x in ctx.plan.clips if x.id == cid)
                delta = _clamp(target - level, -R["max_gain_db"], R["max_gain_db"])
                new_gain = round(_clamp(c.gain_db + delta, -30.0, 12.0), 1)
                if abs(delta) >= R["min_gain_step_db"] and abs(new_gain - c.gain_db) >= 0.1:
                    ops.append({"tool": "set_clip_gain", "params": {"clip_id": cid, "gain_db": new_gain}})
            spread = max(levels.values()) - min(levels.values())
            notes.append(f"speech levels matched (spread was {spread:.1f} dB)")

        out.ops = ops
        out.decision_notes.extend(notes)
        out.handoffs["mixer"] = "Re-check the loudness after the dialogue chain." if ops else "Dialogue unchanged."
        out.data = {"clips": len(chains), "steps": {k: v for k, v in chains.items()}, "levels": {}}
        return out

    @staticmethod
    def _dominant_speaker(diar, start_ms: int, end_ms: int) -> str | None:
        """Find the speaker with the most turn time in the given range."""
        if diar is None or not diar.turns:
            return None
        weight: dict[str, int] = {}
        for t in diar.turns:
            ms = min(t.end_ms, end_ms) - max(t.start_ms, start_ms)
            if ms > 0:
                weight[t.speaker] = weight.get(t.speaker, 0) + ms
        return max(weight, key=weight.get) if weight else None


AGENT = DialogueEngineer

from __future__ import annotations

from statistics import median

from ...core.schemas import AUDIO_STEPS
from ..base import Agent, AgentContext, AgentOutput

PROBLEM_STEPS = {"hum": "dehum", "hiss": "dehiss", "clicks": "declick", "pops": "declick", "wind": "highpass",
                 "rumble": "highpass", "muddy": "eq", "muffled": "eq", "deess": "deess", "harsh": "deess"}


def _measure(ctx: AgentContext, c, steps: list[str] = (), gain_db: float = 0.0) -> dict:
    if ctx.toolbelt is not None:
        st = ctx.toolbelt.call("measure_dialogue", asset_id=c.asset_id, start_ms=c.src_in_ms, end_ms=c.src_out_ms, steps=steps, gain_db=gain_db)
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

        # level match after the chain, so compression does not leave speakers uneven
        levels: dict[str, float] = {}
        for cid, steps in chains.items():
            c = next(x for x in ctx.plan.clips if x.id == cid)
            st = _measure(ctx, c, steps, c.gain_db)
            if st.get("has_audio"):
                levels[cid] = st["speech_db"]
        if len(levels) > 1:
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
        out.data = {"clips": len(chains), "steps": {k: v for k, v in chains.items()}, "levels": levels}
        return out


AGENT = DialogueEngineer

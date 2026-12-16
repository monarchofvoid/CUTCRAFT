from __future__ import annotations

from ...asr.base import get_asr
from ..base import Agent, AgentContext, AgentOutput
from ..intake.impl import scope_assets


class Transcriber(Agent):
    def health(self, settings):
        try:
            name = get_asr(settings).name
        except Exception as e:  # noqa: BLE001
            return "degraded", f"speech model unavailable ({e}); placeholder transcripts will be used"
        return ("available", name) if name.startswith("faster") else ("degraded", "no speech model installed: transcripts are placeholders unless you import one")

    def run(self, ctx: AgentContext) -> AgentOutput:
        out, cached, per = AgentOutput(), True, {}
        assets = [a for a in scope_assets(ctx) if a.has_audio]
        for i, a in enumerate(assets):
            ctx.progress("asr", i / max(1, len(assets)), f"transcribing {a.original_filename}")
            r = ctx.toolbelt.call("transcribe", asset_id=a.asset_id, force_fallback=ctx.use_fallback)
            cached = cached and r["cached"]
            t = ctx.toolbelt.call("get_transcript", asset_id=a.asset_id)
            speakers = ctx.toolbelt.call("diarize", asset_id=a.asset_id)
            low = [w for w in t["words"] if w["prob"] < ctx.rules["low_confidence"] and not t["is_placeholder"]]
            per[a.asset_id] = {"words": r["words"], "model": r["model"], "placeholder": r["placeholder"], "language": t["language"], "low_confidence": len(low),
                               "speakers": len(speakers["speakers"]), "turns": speakers["turns"]}
            if r["placeholder"]:
                out.warnings.append(f"{a.original_filename}: no real transcript (placeholder): captions and word-accurate cuts are unavailable")
        real = [p for p in per.values() if not p["placeholder"]]
        if real:
            notes = f"{sum(p['words'] for p in real)} words transcribed ({', '.join(sorted({p['model'] for p in real}))}); {sum(p['low_confidence'] for p in real)} low-confidence"
            multi = [p for p in real if p["speakers"] > 1]
            if multi:
                notes += f"; {sum(p['speakers'] for p in multi)} speakers across {sum(p['turns'] for p in multi)} turns"
            out.decision_notes.append(notes)
        else:
            out.decision_notes.append("no speech recognition available: using placeholder transcripts (moments chosen from audio energy)")
        if ctx.use_fallback:
            out.decision_notes.append("used the placeholder fallback after the speech model failed")
        out.handoffs["story_editor"] = "Transcript ready." if real else "Placeholder transcript only: choose moments from audio energy."
        out.handoffs["captioner"] = "Real transcript available." if real else "No real transcript: keep captions off."
        out.blackboard["transcript_flags"] = per
        out.cached, out.data = cached, {"assets": [a.asset_id for a in assets], "per": per}
        return out


AGENT = Transcriber

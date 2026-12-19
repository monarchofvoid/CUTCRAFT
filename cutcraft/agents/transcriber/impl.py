from __future__ import annotations

from ...asr import vocabulary as vocab_mod
from ...asr.base import get_asr
from ...brain.brief import parse_brief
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
        brief = parse_brief(str(ctx.task.get("objective", {}).get("brief", "")))
        plan_keywords = ctx.plan.brief.keywords if getattr(ctx, "plan", None) is not None else []
        brief = brief.model_copy(update={"keywords": list(dict.fromkeys(brief.keywords + list(plan_keywords)))[:12]})
        terms = vocab_mod.compile_terms(brief, ctx.project.brand())
        for i, a in enumerate(assets):
            ctx.progress("asr", i / max(1, len(assets)), f"transcribing {a.original_filename}")
            r = ctx.toolbelt.call("transcribe", asset_id=a.asset_id, force_fallback=ctx.use_fallback, vocabulary=terms)
            cached = cached and r["cached"]
            al = ctx.toolbelt.call("align_words", asset_id=a.asset_id)
            t = ctx.toolbelt.call("get_transcript", asset_id=a.asset_id)
            speakers = ctx.toolbelt.call("diarize", asset_id=a.asset_id)
            low = [w for w in t["words"] if w["prob"] < ctx.rules["low_confidence"] and not t["is_placeholder"]]
            per[a.asset_id] = {"words": r["words"], "model": r["model"], "placeholder": r["placeholder"], "language": t["language"], "low_confidence": len(low),
                               "languages": r["languages"], "dominant_language": r["dominant_language"],
                               "language_share": r["language_share"], "language_switches": r["language_switches"],
                               "code_switched": r["code_switched"],
                               "speakers": len(speakers["speakers"]), "turns": speakers["turns"],
                               "vocabulary_terms": len(r["vocabulary_terms"]), "vocabulary_matched": len(r["vocabulary_matched"]),
                               "vocabulary_near_misses": len(r["vocabulary_near_misses"]),
                               "aligned_edges": al["edges_snapped"], "edge_error_ms": al["median_edge_error_after_ms"]}
            if r["placeholder"]:
                out.warnings.append(f"{a.original_filename}: no real transcript (placeholder): captions and word-accurate cuts are unavailable")
        real = [p for p in per.values() if not p["placeholder"]]
        if real:
            notes = f"{sum(p['words'] for p in real)} words transcribed ({', '.join(sorted({p['model'] for p in real}))}); {sum(p['low_confidence'] for p in real)} low-confidence"
            multi = [p for p in real if p["speakers"] > 1]
            if multi:
                notes += f"; {sum(p['speakers'] for p in multi)} speakers across {sum(p['turns'] for p in multi)} turns"
            snapped = sum(p["aligned_edges"] for p in real)
            if snapped:
                notes += f"; {snapped} word edge(s) snapped to measured speech activity"
            if terms:
                notes += f"; vocabulary: {sum(p['vocabulary_matched'] for p in real)} of {len(terms)} term(s) heard exactly, {sum(p['vocabulary_near_misses'] for p in real)} near miss(es)"
            mixes = [f"{', '.join(f'{k} {v:.0%}' for k, v in p['language_share'].items())} ({p['language_switches']} switch(es))"
                     for p in real if p["code_switched"]]
            if mixes:
                notes += "; code-switch: " + "; ".join(dict.fromkeys(mixes))
            else:
                notes += f"; language: {', '.join(sorted({p['dominant_language'] for p in real}))}"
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

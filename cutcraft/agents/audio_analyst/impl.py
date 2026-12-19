from __future__ import annotations

import statistics

from ...core.store import read_json
from ..base import Agent, AgentContext, AgentOutput
from ..intake.impl import scope_assets


class AudioAnalyst(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        out, cached, stats, class_notes, loudness_notes = AgentOutput(), True, {}, [], []
        loudness: dict = {}
        assets = [a for a in scope_assets(ctx) if a.has_audio]
        for i, a in enumerate(assets):
            ctx.progress("audio", i / max(1, len(assets)), f"silence and energy in {a.original_filename}")
            r = ctx.toolbelt.call("analyse_audio", asset_id=a.asset_id)
            cached = cached and r["cached"]
            ctx.progress("loudness", (i + 0.9) / max(1, len(assets)), f"loudness in {a.original_filename}")
            lu = ctx.toolbelt.call("loudness_measure", asset_id=a.asset_id)
            cached = cached and lu["cached"]
            sil = ctx.toolbelt.call("get_silences", asset_id=a.asset_id)
            dead = sum(s["end_ms"] - s["start_ms"] for s in sil)
            rms = read_json(ctx.project.analysis_path(f"rms_{a.asset_id}.json"), [])
            med = statistics.median(rms) if rms else -80.0
            classes = r.get("audio_classes") or {}
            stats[a.asset_id] = {"silences": len(sil), "silence_share": round(dead / max(1, a.duration_ms), 3), "median_db": med,
                                 "classes": classes, "breaths": r.get("breaths", 0), "lip_smacks": r.get("lip_smacks", 0),
                                 "laughter": r.get("laughter", 0), "emphases": r.get("emphases", 0),
                                 "lufs": lu.get("lufs"), "true_peak": lu.get("true_peak"), "lra": lu.get("lra")}
            loudness[a.asset_id] = {"provider": lu.get("provider", "none"), "lufs": lu.get("lufs"),
                                    "true_peak": lu.get("true_peak"), "lra": lu.get("lra")}
            if lu.get("provider") == "ebur128" and lu.get("lufs") is not None:
                peak = f", true peak {lu['true_peak']:.1f} dBTP" if lu.get("true_peak") is not None else ""
                loudness_notes.append(f"{a.original_filename} {lu['lufs']:.1f} LUFS{peak}")
            if med < ctx.rules["quiet_source_db"]:
                out.discoveries.append(f"{a.original_filename} is very quiet (median {med:.0f} dBFS)")
            if classes:
                top = max(classes, key=lambda k: classes[k])
                class_notes.append(f"{a.original_filename} is mostly {top} ({classes[top]:.0%})")
        total = sum(s["silences"] for s in stats.values())
        share = max((s["silence_share"] for s in stats.values()), default=0.0)
        out.decision_notes.append(f"{total} pause(s) mapped across {len(assets)} asset(s); the most pause-heavy asset is {share:.0%} silence")
        if class_notes:
            out.decision_notes.append("audio classes: " + ", ".join(class_notes))
        breaths = sum(s["breaths"] for s in stats.values())
        smacks = sum(s["lip_smacks"] for s in stats.values())
        out.decision_notes.append(f"{breaths} breath candidate(s), {smacks} lip-smack candidate(s), "
                                  f"{sum(s['laughter'] for s in stats.values())} laughter span(s) and "
                                  f"{sum(s['emphases'] for s in stats.values())} emphasis span(s) across {len(assets)} asset(s)")
        if loudness_notes:
            out.decision_notes.append("measured loudness: " + "; ".join(loudness_notes))

        music = [a for a in ctx.project.assets() if a.role == "music" and a.has_audio]
        beat_grids = {}
        for i, a in enumerate(music):
            ctx.progress("beats", i / max(1, len(music)), f"beat grid in {a.original_filename}")
            r = ctx.toolbelt.call("detect_beats", asset_id=a.asset_id)
            cached = cached and r["cached"]
            if r["bpm"]:
                beat_grids[a.asset_id] = {"bpm": r["bpm"], "beats": r["beats"], "meter": r["meter"],
                                          "downbeats": r["downbeats"], "sections": r["sections"]}
                meter = f", {r['meter']}/4 by accent" if r["meter"] else ", no clear accent meter"
                out.decision_notes.append(f"beat grid: {r['bpm']:.1f} BPM{meter}, "
                                          f"sections {'/'.join(r['sections'])} in {a.original_filename}")
        if music and not beat_grids:
            out.warnings.append("no usable pulse in the music; beat-synced cuts are unavailable")

        out.handoffs["fine_cutter"] = "Silence map, energy track, loudness and speech/music/noise classification are ready in analysis/."
        out.blackboard["audio_stats"] = stats
        out.cached, out.data = cached, {"assets": [a.asset_id for a in assets], "stats": stats, "beats": beat_grids, "loudness": loudness}
        return out


AGENT = AudioAnalyst

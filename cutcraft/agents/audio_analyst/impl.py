from __future__ import annotations

import statistics

from ...core.store import read_json
from ..base import Agent, AgentContext, AgentOutput
from ..intake.impl import scope_assets


class AudioAnalyst(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        out, cached, stats = AgentOutput(), True, {}
        assets = [a for a in scope_assets(ctx) if a.has_audio]
        for i, a in enumerate(assets):
            ctx.progress("audio", i / max(1, len(assets)), f"silence and energy in {a.original_filename}")
            r = ctx.toolbelt.call("analyse_audio", asset_id=a.asset_id)
            cached = cached and r["cached"]
            sil = ctx.toolbelt.call("get_silences", asset_id=a.asset_id)
            dead = sum(s["end_ms"] - s["start_ms"] for s in sil)
            rms = read_json(ctx.project.analysis_path(f"rms_{a.asset_id}.json"), [])
            med = statistics.median(rms) if rms else -80.0
            stats[a.asset_id] = {"silences": len(sil), "silence_share": round(dead / max(1, a.duration_ms), 3), "median_db": med}
            if med < ctx.rules["quiet_source_db"]:
                out.discoveries.append(f"{a.original_filename} is very quiet (median {med:.0f} dBFS)")
        total = sum(s["silences"] for s in stats.values())
        share = max((s["silence_share"] for s in stats.values()), default=0.0)
        out.decision_notes.append(f"{total} pause(s) mapped across {len(assets)} asset(s); the most pause-heavy asset is {share:.0%} silence")

        music = [a for a in ctx.project.assets() if a.role == "music" and a.has_audio]
        beat_grids = {}
        for i, a in enumerate(music):
            ctx.progress("beats", i / max(1, len(music)), f"beat grid in {a.original_filename}")
            r = ctx.toolbelt.call("detect_beats", asset_id=a.asset_id)
            cached = cached and r["cached"]
            if r["bpm"]:
                beat_grids[a.asset_id] = {"bpm": r["bpm"], "beats": r["beats"]}
                out.decision_notes.append(f"beat grid: {r['bpm']:.1f} BPM in {a.original_filename}")
        if music and not beat_grids:
            out.warnings.append("no usable pulse in the music; beat-synced cuts are unavailable")

        out.handoffs["fine_cutter"] = "Silence map and energy track are ready in analysis/."
        out.blackboard["audio_stats"] = stats
        out.cached, out.data = cached, {"assets": [a.asset_id for a in assets], "stats": stats, "beats": beat_grids}
        return out


AGENT = AudioAnalyst

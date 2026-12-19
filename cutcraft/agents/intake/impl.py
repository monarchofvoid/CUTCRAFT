from __future__ import annotations

from ...core.store import atomic_write_json
from ..base import Agent, AgentContext, AgentOutput


def scope_assets(ctx: AgentContext):
    ids = ctx.task.get("scope", {}).get("asset_ids") or []
    foot = ctx.project.footage()
    return [a for a in foot if not ids or a.asset_id in ids]


class IntakeAgent(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        assets = scope_assets(ctx)
        if not assets:
            raise ValueError("no footage in this project: add at least one video first")
        out, health, cached = AgentOutput(), {}, True
        rates = {round(a.fps) for a in assets if a.fps}
        for i, a in enumerate(assets):
            ctx.progress("inspect", i / len(assets), f"inspecting {a.original_filename}")
            probe = ctx.toolbelt.call("probe_asset", asset_id=a.asset_id)
            integ = ctx.toolbelt.call("verify_integrity", asset_id=a.asset_id)
            ctx.progress("proxy", (i + 0.5) / len(assets), f"proxy, thumbnail and audio for {a.original_filename}")
            der = ctx.toolbelt.call("derive_media", asset_id=a.asset_id)
            cached = cached and der["cached"]
            problems = []
            if probe["vfr"]:
                problems.append("variable frame rate (proxy and audio are normalised; the audio clock is authoritative)")
            if not probe["has_audio"]:
                problems.append("no audio track")
            if probe["sample_rate"] and probe["sample_rate"] not in ctx.rules["common_sample_rates"]:
                problems.append(f"unusual sample rate {probe['sample_rate']} Hz")
            if min(probe["width"], probe["height"]) < ctx.rules["warn_short_side_px"]:
                problems.append(f"low resolution ({probe['width']}x{probe['height']})")
            if not integ["ok"]:
                problems.append("decode errors: " + "; ".join(integ["errors"]))
            if probe.get("hdr"):
                problems.append(f"HDR source ({probe.get('colour_transfer') or probe.get('colour_primaries')}, {probe.get('bit_depth')}-bit): tone-mapped to SDR for proxy and export")
            if abs(probe.get("av_offset_ms", 0)) > ctx.rules["warn_av_offset_ms"]:
                problems.append(f"audio starts {probe['av_offset_ms']} ms from video")
            health[a.asset_id] = {"name": a.original_filename, "status": "unusable" if not integ["ok"] else "warning" if problems else "ok", "problems": problems, "probe": probe, "integrity": integ}
        if len(rates) > 1:
            out.warnings.append(f"clips have different frame rates ({', '.join(str(r) for r in sorted(rates))} fps); output uses the project rate")
        report = {"assets": health, "warnings": out.warnings}
        atomic_write_json(ctx.project.analysis_path("asset_health.json"), report)
        n_ok = sum(1 for h in health.values() if h["status"] == "ok")
        out.decision_notes.append(f"{len(assets)} asset(s) inspected: {n_ok} clean, {len(assets) - n_ok} with notes" + ("" if not cached else " (proxies already built)"))
        for h in health.values():
            for p in h["problems"]:
                out.warnings.append(f"{h['name']}: {p}")
        if any(h["probe"]["vfr"] for h in health.values()):
            out.handoffs["transcriber"] = "A source has variable frame rate; the audio clock is authoritative."
            out.handoffs["renderer"] = "A source has variable frame rate; proxies were normalised to a constant rate."
        if any(h["probe"].get("hdr") for h in health.values()):
            out.handoffs["renderer"] = "HDR sources are tone-mapped to SDR (bt709) for proxy and export."
        out.artifacts.append("analysis/asset_health.json")
        out.blackboard["asset_health"] = {k: v["status"] for k, v in health.items()}
        out.cached = cached
        out.data = {"health": health}
        return out


AGENT = IntakeAgent

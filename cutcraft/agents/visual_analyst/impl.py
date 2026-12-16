from __future__ import annotations

from ..base import Agent, AgentContext, AgentOutput
from ..intake.impl import scope_assets


class VisualAnalyst(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        out, cached, providers = AgentOutput(), True, {}
        assets = scope_assets(ctx)
        for i, a in enumerate(assets):
            ctx.progress("scenes", i / max(1, len(assets)), f"shot boundaries in {a.original_filename}")
            r = ctx.toolbelt.call("detect_scenes", asset_id=a.asset_id)
            cached = cached and r["cached"]
            ctx.progress("faces", (i + 0.5) / max(1, len(assets)), f"subject tracks in {a.original_filename}")
            f = ctx.toolbelt.call("detect_faces", asset_id=a.asset_id)
            cached = cached and f["cached"]
            ctx.progress("shots", (i + 0.75) / max(1, len(assets)), f"shot labels and quality in {a.original_filename}")
            s = ctx.toolbelt.call("measure_shots", asset_id=a.asset_id)
            cached = cached and s["cached"]
            providers[a.asset_id] = (f["provider"], f["tracks"], s["provider"], s["shots"])
        scenes = ctx.toolbelt.call("get_scenes")
        tracks = sum(n for _p, n, _s, _n2 in providers.values())
        shots = sum(n2 for _p, _n, _s, n2 in providers.values())
        labelled = sum(len([x for x in ctx.toolbelt.call("get_shots", asset_id=aid)["shots"] if x["shot_type"] != "unknown"]) for aid in providers)
        out.decision_notes.append(f"{len(scenes)} shot(s), {tracks} subject track(s) and {shots} measured shot(s) ({labelled} labelled) across {len(assets)} asset(s)")
        if any(p == "none" for p, _n, _s, _n2 in providers.values()):
            out.warnings.append("No face detector available: install opencv or set CUTCRAFT_FACE_MODEL to a YuNet ONNX file. Framing stays centred.")
        elif any(p == "motion" for p, _n, _s, _n2 in providers.values()):
            out.warnings.append("Framing uses the motion-centroid fallback (no face model configured), so a subject is kept roughly centred, not face-tracked.")
        if any(s == "none" for _p, _n, s, _n2 in providers.values()):
            out.warnings.append("No shot quality could be measured: the asset has no shot boundaries or no decodable frames.")
        out.handoffs["framer"] = "Subject tracks are in analysis/faces_<asset>.json."
        out.blackboard["face_providers"] = {k: v[0] for k, v in providers.items()}
        out.cached, out.data = cached, {"assets": [a.asset_id for a in assets], "providers": {k: v[0] for k, v in providers.items()},
                                        "shot_providers": {k: v[2] for k, v in providers.items()}}
        return out


AGENT = VisualAnalyst

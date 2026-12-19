from __future__ import annotations

from ..base import Agent, AgentContext, AgentOutput
from ..intake.impl import scope_assets


class VisualAnalyst(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        out, cached, providers, caps, speakers, texts, models = AgentOutput(), True, {}, {}, {}, {}, {}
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
            ctx.progress("captions", (i + 0.9) / max(1, len(assets)), f"shot captions in {a.original_filename}")
            v = ctx.toolbelt.call("vlm_describe", asset_id=a.asset_id)
            cached = cached and v["cached"]
            ctx.progress("ocr", (i + 0.92) / max(1, len(assets)), f"on-screen text in {a.original_filename}")
            o = ctx.toolbelt.call("ocr_frames", asset_id=a.asset_id)
            cached = cached and o["cached"]
            ctx.progress("speakers", (i + 0.97) / max(1, len(assets)), f"visual active speaker in {a.original_filename}")
            act = ctx.toolbelt.call("active_speaker", asset_id=a.asset_id)
            cached = cached and act["cached"]
            providers[a.asset_id] = (f["provider"], f["tracks"], s["provider"], s["shots"])
            models[a.asset_id] = f.get("model") or {}
            caps[a.asset_id] = v
            speakers[a.asset_id] = act
            texts[a.asset_id] = o
        scenes = ctx.toolbelt.call("get_scenes")
        tracks = sum(n for _p, n, _s, _n2 in providers.values())
        shots = sum(n2 for _p, _n, _s, n2 in providers.values())
        labelled = sum(len([x for x in ctx.toolbelt.call("get_shots", asset_id=aid)["shots"] if x["shot_type"] != "unknown"]) for aid in providers)
        captioned = sum(v.get("captioned", 0) for v in caps.values())
        salient = sum(1 for aid in providers for x in ctx.toolbelt.call("get_shots", asset_id=aid)["shots"] if x["saliency_strength"] >= 0.05)
        note = f"{len(scenes)} shot(s), {tracks} subject track(s) and {shots} measured shot(s) ({labelled} labelled" + (f", {salient} with a salient region" if salient else "") + f") across {len(assets)} asset(s)"
        if captioned:
            note += f"; {captioned} shot(s) described by {', '.join(sorted({v['provider'] for v in caps.values() if v.get('provider', 'none') != 'none'}))}"
        out.decision_notes.append(note)
        if not captioned:
            out.decision_notes.append("no shot captions: no vision-language model configured (set CUTCRAFT_VLM / a vision model)")
        with_text = sum(v.get("with_text", 0) for v in texts.values())
        if with_text:
            out.decision_notes.append(f"{with_text} shot(s) have on-screen text read by {', '.join(sorted({v['provider'] for v in texts.values() if v.get('with_text') and v.get('provider', 'none') != 'none'}))}")
        matched = sum(v.get("assigned", 0) for v in speakers.values())
        turns = sum(v.get("turns", 0) for v in speakers.values())
        if matched:
            out.decision_notes.append(f"{matched}/{turns} speaker turn(s) visually matched to face tracks")
        fetched = sum(1 for m in models.values() if m.get("source") == "fetched")
        if fetched:
            out.decision_notes.append(f"YuNet face model fetched and checksum-verified for {fetched} asset(s)")
        model_errors = {m["error"] for m in models.values() if m.get("status") == "failed" and m.get("error")}
        if model_errors:
            out.warnings.append(f"Face model unavailable ({sorted(model_errors)[0]}); falling back where needed.")
        if any(p == "none" for p, _n, _s, _n2 in providers.values()):
            out.warnings.append("No face detector available: install opencv or set CUTCRAFT_FACE_MODEL=auto (or a YuNet ONNX path). Framing stays centred.")
        elif any(p == "motion" for p, _n, _s, _n2 in providers.values()):
            out.warnings.append("Framing uses the motion-centroid fallback (no face model configured), so a subject is kept roughly centred, not face-tracked.")
        if any(s == "none" for _p, _n, s, _n2 in providers.values()):
            out.warnings.append("No shot quality could be measured: the asset has no shot boundaries or no decodable frames.")
        out.handoffs["framer"] = "Subject tracks are in analysis/faces_<asset>.json."
        out.blackboard["face_providers"] = {k: v[0] for k, v in providers.items()}
        out.cached, out.data = cached, {"assets": [a.asset_id for a in assets], "providers": {k: v[0] for k, v in providers.items()},
                                        "shot_providers": {k: v[2] for k, v in providers.items()},
                                        "caption_providers": {k: v.get("provider", "none") for k, v in caps.items()},
                                        "ocr_providers": {k: v.get("provider", "none") for k, v in texts.items()},
                                        "active_speaker_providers": {k: v.get("provider", "none") for k, v in speakers.items()}}
        return out


AGENT = VisualAnalyst

from __future__ import annotations

from ..base import Agent, AgentContext, AgentOutput


class Renderer(Agent):
    def health(self, settings):
        from ...media.ffmpeg import run

        r = run([settings.ffmpeg, "-version"])
        return ("available", (r.stdout.splitlines() or [""])[0][:60]) if r.returncode == 0 else ("unavailable", "FFmpeg not found")

    def run(self, ctx: AgentContext) -> AgentOutput:
        kind = ctx.objective.get("kind", "preview")
        man = ctx.toolbelt.call("render_video", kind=kind)
        ctx.progress("verify", 0.96, "probing the output")
        probe = ctx.toolbelt.call("probe_output", render_id=man["render_id"])
        dec = ctx.toolbelt.call("decode_check", render_id=man["render_id"])
        cov = ctx.toolbelt.call("thumbnail_pick", render_id=man["render_id"])
        exp = ctx.toolbelt.call("export_timeline", render_id=man["render_id"])
        out = AgentOutput()
        out.decision_notes.append(f"{kind} render {man['width']}x{man['height']} in {man['seconds_to_render']}s ({'captions burned in' if man['captions'] else 'no captions'})")
        out.artifacts.append(man["path"])
        if cov.get("provider") != "none" and cov.get("cover_path"):
            out.decision_notes.append(f"cover frame at {cov['chosen_t_ms'] / 1000:.1f}s (score {cov['score']:.2f})")
            out.artifacts.append(cov["cover_path"])
        elif cov.get("error"):
            out.warnings.append(f"cover frame not picked: {cov['error']}")
        if exp.get("provider") != "none":
            out.decision_notes.append(f"timeline exported as {', '.join(sorted(exp['formats']))} over {exp['duration_ms'] / 1000:.1f}s (transitions flattened)")
            out.artifacts.extend(exp["formats"][f]["path"] for f in sorted(exp["formats"]))
        elif exp.get("error"):
            out.warnings.append(f"timeline export skipped: {exp['error']}")
        out.blackboard["render"] = {"render_id": man["render_id"], "path": man["path"], "kind": kind, "plan_revision": man["plan_revision"]}
        if cov.get("cover_path"):
            out.blackboard["render"]["cover_path"] = cov["cover_path"]
        out.handoffs["qa"] = f"Render {man['render_id']} is ready to inspect."
        out.data = {"manifest": man, "probe": probe, "decode": dec, "cover": cov, "timeline_export": exp}
        return out


AGENT = Renderer

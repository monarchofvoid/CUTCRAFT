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
        out = AgentOutput()
        out.decision_notes.append(f"{kind} render {man['width']}x{man['height']} in {man['seconds_to_render']}s ({'captions burned in' if man['captions'] else 'no captions'})")
        out.artifacts.append(man["path"])
        out.blackboard["render"] = {"render_id": man["render_id"], "path": man["path"], "kind": kind, "plan_revision": man["plan_revision"]}
        out.handoffs["qa"] = f"Render {man['render_id']} is ready to inspect."
        out.data = {"manifest": man, "probe": probe, "decode": dec}
        return out


AGENT = Renderer

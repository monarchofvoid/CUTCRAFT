from __future__ import annotations

from ...media.multicam import active_speaker, camera_speaker
from ..base import Agent, AgentContext, AgentOutput


def group_for(groups, asset_id: str):
    return next((g for g in groups if any(c.asset_id == asset_id for c in g.cameras)), None)


def camera_of(group, asset_id: str):
    return next((c for c in group.cameras if c.asset_id == asset_id), None)


def master_span(group, clip) -> tuple[int, int]:
    """The clip's source range in the reference camera's clock (cam = ref + start)."""
    cam = camera_of(group, clip.asset_id)
    start = cam.start_ms if cam else 0
    return clip.src_in_ms - start, clip.src_out_ms - start


def choose_camera(project, group, master_diar, start_ms: int, end_ms: int, current: str, rules: dict) -> str:
    """Keep the current angle when it shows the speaker; otherwise cut to the angle that does; else hold."""
    speaker = active_speaker(master_diar, start_ms, end_ms)
    if speaker is None:
        return current
    pointed: dict[str, str | None] = {}
    for cam in group.cameras:
        pointed[cam.asset_id] = camera_speaker(project.load_diarisation(cam.asset_id), project.load_faces(cam.asset_id)[1], cam.start_ms, master_diar, rules)
    if pointed.get(current) == speaker:
        return current
    return next((asset for asset, who in pointed.items() if who == speaker), current)


class Assembler(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        out = AgentOutput()
        groups = ctx.project.load_multicam()
        if not groups:
            out.decision_notes.append("one camera: nothing to switch")
            out.data = {"groups": 0, "switches": 0}
            return out
        ops: list[dict] = []
        for i, clip in enumerate(ctx.plan.clips):
            if clip.locked:
                continue
            group = group_for(groups, clip.asset_id)
            if group is None:
                continue
            master = ctx.project.load_diarisation(group.reference_asset_id)
            if master is None or not master.turns:
                continue
            ctx.progress("angles", i / max(1, len(ctx.plan.clips)), f"choosing the angle for clip {i + 1}")
            start, end = master_span(group, clip)
            chosen = choose_camera(ctx.project, group, master, start, end, clip.asset_id, ctx.rules)
            if chosen == clip.asset_id:
                continue
            cam = camera_of(group, chosen)
            src_in, src_out = start + cam.start_ms, end + cam.start_ms
            target = ctx.project.asset(chosen)
            if src_in < 0 or src_out > target.duration_ms or src_out - src_in < 200:
                continue  # that camera was not recording this moment
            ops.append({"tool": "set_clip_source", "params": {"clip_id": clip.id, "asset_id": chosen, "src_in_ms": src_in, "src_out_ms": src_out}})
        out.ops = ops
        out.decision_notes.append(f"switched {len(ops)} clip(s) to the speaker's camera" if ops else "the current angle already shows the speaker in every clip")
        out.handoffs["framer"] = "Angles are set; frame each clip." if ops else "No angle change."
        out.data = {"groups": len(groups), "switches": len(ops)}
        return out


AGENT = Assembler

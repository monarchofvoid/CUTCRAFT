"""fine_cutter v0.3 - alternating punch-in to hide jump cuts (v0.5 plan section 4 fine_cutter)."""
import threading
import time

from cutcraft.agents.base import AgentContext, AgentOutput
from cutcraft.agents.fine_cutter import gates as _cutter_gates  # registers the gates in GATES
from cutcraft.agents.fine_cutter.impl import FineCutter
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.core.ops import OpContext
from cutcraft.core.schemas import Clip, CropSpec, EditPlan, MediaAsset, Transcript, Word
from cutcraft.core.timebase import layout
from cutcraft.core.txn import execute_batch


def _asset():
    return MediaAsset(asset_id="foot", original_filename="f.mp4", relative_path="assets/originals/f.mp4", sha256="0",
                      duration_ms=10000, width=1080, height=1920, fps_num=30, has_audio=True)


def _transcript():
    words = [("hello", 200, 600), ("world", 700, 1000), ("today", 1100, 1500), ("we", 1600, 1800), ("talk", 1900, 2200),
             ("about", 2300, 2550), ("pricing", 2650, 3100), ("and", 3200, 3400), ("um", 3700, 3950),
             ("honestly", 4300, 4800), ("it", 4900, 5100), ("matters", 5200, 5700), ("because", 5800, 6200),
             ("founders", 6300, 6800), ("get", 6900, 7100), ("it", 7200, 7400), ("wrong", 7500, 7900),
             ("every", 8100, 8500), ("single", 8600, 9000), ("time", 9100, 9500)]
    return Transcript(asset_id="foot", language="en", words=[Word(text=t, start_ms=a, end_ms=b) for t, a, b in words])


class _Project:
    def __init__(self, asset, transcript):
        self._asset, self._tr = asset, transcript

    def assets(self):
        return [self._asset]

    def transcripts(self):
        return {self._tr.asset_id: self._tr}

    def load_silences(self, _aid):
        return []

    def load_beats(self, _aid):
        return None


def _run(plan, project):
    manifest = get_registry().get("fine_cutter")
    rules = manifest.rules
    ctx = AgentContext(project=project, run_id="r", task={"objective": {"directives": [{"change_type": "timing.remove_filler", "params": {}}]}},
                       plan=plan, blackboard={}, toolbelt=None, rules=rules, skill="", settings=None, provider=None, attempt=1,
                       feedback=[], use_fallback=False, cancel=threading.Event(), deadline=time.time() + 30, emit=lambda *_a: None)
    out = FineCutter().run(ctx)
    octx = OpContext(assets={project._asset.asset_id: project._asset}, transcripts=project.transcripts(), actor="ai")
    res = execute_batch(plan, out.ops, octx, allowed_ops=set(manifest.manifest.ops))
    return out, res.plan, rules


def test_filler_split_gets_alternating_punch_in_and_replays_to_the_same_plan():
    asset, tr = _asset(), _transcript()
    project = _Project(asset, tr)
    plan = EditPlan(project_id="p", clips=[Clip(id="c1", asset_id="foot", src_in_ms=0, src_out_ms=9800)])
    out, after, rules = _run(plan, project)
    pieces = [p.clip for p in layout(after)]
    assert len(pieces) == 2 and [c.crop.zoom for c in pieces] == [1.0, 1.08]
    assert out.data["punch_ins"] == [{"clip_id": pieces[1].id, "after_clip_id": pieces[0].id, "zoom": 1.08}]
    assert any("hid 1 jump cut(s)" in n for n in out.decision_notes)
    gate = GATES["jump_cuts_disguised"](GateContext(project=None, task={}, plan_before=plan, plan_after=after, output=out,
                                                    rules=rules, assets={"foot": asset}, transcripts={"foot": tr}))
    assert gate.status == "passed" and gate.measured == "1 changed jump cut(s) checked"


def test_punch_in_preserves_custom_framing():
    asset, tr = _asset(), _transcript()
    project = _Project(asset, tr)
    plan = EditPlan(project_id="p", clips=[Clip(id="c1", asset_id="foot", src_in_ms=0, src_out_ms=9800,
                                                crop=CropSpec(mode="fill", zoom=1.25))])
    out, after, rules = _run(plan, project)
    pieces = [p.clip for p in layout(after)]
    assert len(pieces) == 2 and [c.crop.zoom for c in pieces] == [1.25, 1.25]   # custom framing left alone
    assert [o["tool"] for o in out.ops] == ["edit_transcript_range"] and out.data["punch_ins"] == []
    gate = GATES["jump_cuts_disguised"](GateContext(project=None, task={}, plan_before=plan, plan_after=after, output=out,
                                                    rules=rules, assets={"foot": asset}, transcripts={"foot": tr}))
    assert gate.status == "passed" and gate.measured == "1 changed jump cut(s) checked"


def test_gate_catches_an_undisguised_seeded_jump_cut_and_a_false_claim():
    asset, tr = _asset(), _transcript()
    before = EditPlan(project_id="p", clips=[Clip(id="c1", asset_id="foot", src_in_ms=0, src_out_ms=9800)])
    seeded = EditPlan(project_id="p", clips=[
        Clip(id="left", asset_id="foot", src_in_ms=0, src_out_ms=3700),
        Clip(id="right", asset_id="foot", src_in_ms=4150, src_out_ms=9800),   # same take, removed gap, both 1.0x
    ])
    rules = get_registry().get("fine_cutter").rules
    ctx = GateContext(project=None, task={}, plan_before=before, plan_after=seeded, output=AgentOutput(), rules=rules,
                      assets={"foot": asset}, transcripts={"foot": tr})
    assert GATES["jump_cuts_disguised"](ctx).status == "failed"
    ctx.output = AgentOutput(data={"punch_ins": [{"clip_id": "right", "after_clip_id": "left", "zoom": 1.08}]})
    assert GATES["jump_cuts_disguised"](ctx).status == "failed"          # claims a zoom the plan does not have

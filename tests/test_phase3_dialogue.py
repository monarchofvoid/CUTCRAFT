"""Phase 3 dialogue: measured problems -> ordered chain -> before/after gates on synthetic audio."""
import threading
import time
import wave

import numpy as np
import pytest

from cutcraft.agents.base import AgentContext
from cutcraft.agents.dialogue_engineer import gates as _dialogue_gates  # noqa: F401  (registers the gates)
from cutcraft.agents.dialogue_engineer.impl import DialogueEngineer
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.core.migrations import migrate_plan
from cutcraft.core.ops import OpContext, OpError, execute
from cutcraft.core.schemas import Clip, EditPlan, MediaAsset
from cutcraft.core.store import Workspace
from cutcraft.intent.revision import classify
from cutcraft.media import ingest
from cutcraft.media.dialogue import chain_filter, measure_wav
from cutcraft.media.ffmpeg import ffmpeg
from cutcraft.orchestrator.impact import agents_for
from cutcraft.orchestrator.master import load_template
from cutcraft.render.ffmpeg_renderer import build_graph, SPECS
from cutcraft.tools.registry import ToolBelt

RULES = get_registry().get("dialogue_engineer").rules


def _speechy(seconds, levels, sr=48000, hum=0.03, noise=0.015):
    """Speech-like tone bursts with levels per half + mains hum + hiss. NOT speech: only the measurements are exercised."""
    t = np.arange(int(sr * seconds)) / sr
    half = max(1, t.size // len(levels))
    sig = np.concatenate([lvl * (np.sin(2 * np.pi * 220 * t[:half]) + 0.5 * np.sin(2 * np.pi * 880 * t[:half]))
                          * (0.55 + 0.45 * np.sin(2 * np.pi * 2.5 * t[:half])) for lvl in levels])[: t.size]
    return sig + hum * np.sin(2 * np.pi * 60 * t) + noise * np.random.default_rng(3).normal(size=t.size)


def _make_media(tmp_path, levels=(0.25, 0.25), seconds=4.0):
    sr = 48000
    wav = tmp_path / "voice.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(_speechy(seconds, levels), -1, 1) * 32767).astype(np.int16).tobytes())
    mp4 = tmp_path / "voice.mp4"
    ffmpeg(["-y", "-f", "lavfi", "-i", f"color=0x808080:s=640x720:r=30:d={seconds:g}", "-i", str(wav),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(mp4)])
    p = Workspace(tmp_path / "ws").create("dialogue")
    a = ingest.ingest_file(p, mp4, mp4.name, move=False)
    a = ingest.build_derivatives(p, a)
    return p, a


def _plan(asset_id, ranges=((0, 4000),)):
    return EditPlan(project_id="p", clips=[Clip(id=f"c{i}", asset_id=asset_id, src_in_ms=a, src_out_ms=b) for i, (a, b) in enumerate(ranges)])


def _ctx(plan, project, task=None):
    return AgentContext(project=project, run_id="r", task=task or {}, plan=plan, blackboard={}, toolbelt=ToolBelt("dialogue_engineer", ["measure_dialogue"], project),
                        rules=RULES, skill="", settings=None, provider=None, attempt=1, feedback=[], use_fallback=False, cancel=threading.Event(),
                        deadline=time.time() + 120, emit=lambda *_a: None)


def _apply(plan, out, project):
    ctx = OpContext(assets={a.asset_id: a for a in project.assets()}, transcripts={}, actor="ai")
    for op in out.ops:
        plan, _msg, _w = execute(plan, op["tool"], op["params"], ctx)
    return plan


def _gate(name, before, after, project):
    return GATES[name](GateContext(project=project, task={}, plan_before=before, plan_after=after, output=None, rules=RULES))


# ------------------------------------------------------------------------------------------------ schema + op
def test_schema_1_5_clips_migrate_to_1_6_with_an_empty_audio_chain():
    d = EditPlan(project_id="p", clips=[Clip(id="c", asset_id="a", src_in_ms=0, src_out_ms=3000)]).model_dump()
    d["schema_version"] = "1.5"
    d["clips"][0].pop("audio_chain")
    out, changed = migrate_plan(d)
    assert changed and out["schema_version"] == "1.7" and out["clips"][0]["audio_chain"] == []


def test_set_audio_chain_orders_steps_and_refuses_unknown_filters():
    plan = _plan("a")
    asset = MediaAsset(asset_id="a", relative_path="x.mp4", original_filename="x.mp4", sha256="0" * 64, width=1280, height=720, duration_ms=4000, has_audio=True)
    ctx = OpContext(assets={"a": asset}, transcripts={}, actor="ai")
    graded, _msg, _w = execute(plan, "set_audio_chain", {"clip_id": "c0", "steps": ["deess", "dehum", "eq"]}, ctx)
    assert graded.clips[0].audio_chain == ["dehum", "eq", "deess"]
    with pytest.raises(OpError):
        execute(plan, "set_audio_chain", {"clip_id": "c0", "steps": ["limiter"]}, ctx)


def test_chain_filter_uses_the_plan_order_and_the_renderer_contains_it(tmp_path):
    assert chain_filter(["deess", "compress", "dehum"]) == "bandreject=f=60:width_type=q:w=30,bandreject=f=50:width_type=q:w=30,acompressor=threshold=0.2:ratio=2.5:attack=8:release=120,deesser=i=0.5"
    p, a = _make_media(tmp_path)
    plan = _plan(a.asset_id, ((0, 2000),))
    plan.clips[0] = plan.clips[0].model_copy(update={"audio_chain": ["dehiss", "eq"]})
    graph = build_graph(p, plan, SPECS["preview"], 540, 960, None)[1]
    assert "afftdn" in graph and "equalizer=f=3500" in graph


# ------------------------------------------------------------------------------------------------ agent + gates
def test_agent_fixes_the_measured_hum_and_hiss_and_the_gates_pass(tmp_path):
    p, a = _make_media(tmp_path)
    plan = _plan(a.asset_id, ((0, 4000),))
    out = DialogueEngineer().run(_ctx(plan, p))
    graded = _apply(plan, out, p)
    assert {"dehum", "dehiss"} <= set(graded.clips[0].audio_chain)
    assert all(op["tool"] in ("set_audio_chain", "set_clip_gain") for op in out.ops)
    for name in ("noise_floor_improved", "no_over_processing", "no_clipping_introduced", "speaker_levels_matched"):
        result = _gate(name, plan, graded, p)
        assert result.status in ("passed", "skipped"), (name, result)


def test_agent_levels_two_clips_of_different_loudness(tmp_path):
    p, a = _make_media(tmp_path, levels=(0.30, 0.08), seconds=4.0)
    plan = _plan(a.asset_id, ((0, 2000), (2000, 4000)))
    out = DialogueEngineer().run(_ctx(plan, p))
    graded = _apply(plan, out, p)
    assert [round(c.gain_db, 1) for c in graded.clips] != [0.0, 0.0]
    assert _gate("speaker_levels_matched", plan, graded, p).status == "passed"


def test_gates_flag_an_overlong_chain_uneven_levels_and_clipping(tmp_path):
    p, a = _make_media(tmp_path, levels=(0.30, 0.08), seconds=4.0)
    before = _plan(a.asset_id, ((0, 2000), (2000, 4000)))
    long_chain = before.model_copy(update={"clips": [c.model_copy(update={"audio_chain": ["declick", "dehum", "dehiss", "highpass", "eq", "compress", "deess"]}) for c in before.clips]})
    assert _gate("no_over_processing", before, long_chain, p).status == "failed"
    uneven = before.model_copy(update={"clips": [before.clips[0], before.clips[1]]})
    assert _gate("speaker_levels_matched", before, uneven, p).status == "failed"
    loud = before.model_copy(update={"clips": [before.clips[0].model_copy(update={"gain_db": 12.0})]})
    assert _gate("no_clipping_introduced", before, loud, p).status == "failed"


# ------------------------------------------------------------------------------------------------ intent + scheduling
def test_revision_parses_audio_problems_and_dereverb_stays_honest():
    d, _u = classify("clean up the noisy audio")
    assert [x.change_type for x in d] == ["audio.cleanup"] and d[0].params["problems"] == []
    d, _u = classify("remove the hum and hiss from the voice")
    assert d[0].params["problems"] == ["hum", "hiss"]
    d, _u = classify("de-ess the voice")
    assert d[0].params["problems"] == ["deess"]
    d, u = classify("remove the echo from the audio")
    assert d == [] and {x.kind for x in u} == {"audio_dereverb"}


def test_cleanup_is_scheduled_and_in_the_create_template():
    assert agents_for(["audio.cleanup"]) == ["dialogue_engineer", "renderer", "qa"]
    assert "dialogue_engineer" in [t["agent"] for t in load_template("shorts_talking_head")["tasks"]]


def test_measured_noise_floor_and_intelligibility_improve_on_the_golden_signal(tmp_path):
    p, a = _make_media(tmp_path)
    stats_before = measure_wav(p.resolve(a.audio_path))
    fixed = tmp_path / "fixed.wav"
    ffmpeg(["-y", "-i", str(p.resolve(a.audio_path)), "-af", chain_filter(["dehum", "dehiss", "highpass", "eq", "compress"]), str(fixed)])
    stats_after = measure_wav(fixed)
    assert stats_after["noise_floor_db"] <= stats_before["noise_floor_db"] - RULES["min_improvement_db"]
    assert stats_after["intelligibility_db"] >= stats_before["intelligibility_db"]

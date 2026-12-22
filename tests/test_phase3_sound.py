"""Phase 3 sound design: measured beat grid -> snapped built-in hits -> music bed section + gates."""
import threading
import time

import pytest

from cutcraft.agents.base import AgentContext
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.agents.sound_designer import gates as _sound_gates  # noqa: F401  (registers the gates)
from cutcraft.agents.sound_designer.gates import sfx_no_speech_mask, music_mood_match
from cutcraft.agents.sound_designer.impl import SoundDesigner, _candidates
from cutcraft.core.migrations import migrate_plan
from cutcraft.core.ops import OpContext, OpError, execute
from cutcraft.core.schemas import BeatGrid, Clip, EditPlan, MediaAsset, SoundItem, Transcript, Word
from cutcraft.core.store import Workspace
from cutcraft.core.timebase import layout
from cutcraft.intent.revision import classify
from cutcraft.media import ingest
from cutcraft.orchestrator.impact import agents_for
from cutcraft.sfx import END_ALIGNED
from cutcraft.tools.registry import ToolBelt
from test_phase2_beats import write_clicks

RULES = get_registry().get("sound_designer").rules


def _music_project(tmp_path, seconds=8):
    p = Workspace(tmp_path / "ws").create("sound")
    src = tmp_path / "bed.wav"
    write_clicks(src, 120, seconds=seconds)
    music = ingest.ingest_file(p, src, src.name, role="music", move=False)
    return p, music


def _plan(music_id, clips=4, ms=2000, bed=False):
    roles = ["hook", "setup", "body", "payoff", "close"]
    plan = EditPlan(project_id="p", clips=[
        Clip(id=f"c{i}", asset_id=music_id, src_in_ms=0, src_out_ms=ms, role=roles[min(i, len(roles) - 1)]) for i in range(clips)])
    return plan.model_copy(update={"audio": plan.audio.model_copy(update={"music_asset_id": music_id})}) if bed else plan


def _opctx(project):
    return OpContext(assets={a.asset_id: a for a in project.assets()}, transcripts={}, actor="ai")


def _apply(plan, out, project):
    for op in out.ops:
        plan, _msg, _warns = execute(plan, op["tool"], op["params"], _opctx(project))
    return plan


def _run(plan, project, directives, tools=("make_sfx", "detect_beats")):
    ctx = AgentContext(project=project, run_id="r", task={"objective": {"directives": directives}}, plan=plan, blackboard={},
                       toolbelt=ToolBelt("sound_designer", list(tools), project), rules=RULES, skill="", settings=None, provider=None,
                       attempt=1, feedback=[], use_fallback=False, cancel=threading.Event(), deadline=time.time() + 120, emit=lambda *_a: None)
    return SoundDesigner().run(ctx)


def _gate(name, before, after, project):
    return GATES[name](GateContext(project=project, task={}, plan_before=before, plan_after=after, output=None, rules=RULES))


def test_schema_1_6_plans_get_section_and_fade_defaults():
    d = EditPlan(project_id="p").model_dump()
    d["schema_version"] = "1.6"
    d["audio"].pop("music_src_in_ms")
    d["audio"].pop("music_fade_in_ms")
    out, changed = migrate_plan(d)
    assert changed and out["schema_version"] == "1.7"
    assert out["audio"]["music_src_in_ms"] == 0 and out["audio"]["music_fade_in_ms"] == 0


def test_section_start_past_the_track_is_refused():
    music = MediaAsset(asset_id="m", relative_path="m.wav", original_filename="m.wav", sha256="0" * 64, role="music",
                       duration_ms=5000, has_audio=True, has_video=False)
    ctx = OpContext(assets={"m": music}, transcripts={}, actor="ai")
    plan, _m, _w = execute(EditPlan(project_id="p"), "set_audio_mix", {"music_asset_id": "m", "music_src_in_ms": 2000}, ctx)
    assert plan.audio.music_src_in_ms == 2000
    with pytest.raises(OpError):
        execute(plan, "set_audio_mix", {"music_src_in_ms": 6000}, ctx)


def test_candidates_put_a_riser_into_the_payoff_and_keep_the_density():
    plan = _plan("m")
    hits = _candidates(layout(plan), [], RULES)
    names = {n for n, _s, _d in hits}
    assert "riser" in names and "impact" not in names  # the payoff is late enough for a riser
    starts = [s for _n, s, _d in hits]
    assert starts == sorted(starts)
    assert all(b - a >= RULES["sfx_min_gap_ms"] for a, b in zip(starts, starts[1:]))
    riser = next(h for h in hits if h[0] == "riser")
    assert riser[1] + riser[2] == 6000  # ends exactly on the payoff


def test_agent_places_snapped_hits_and_the_gates_pass(tmp_path):
    project, music = _music_project(tmp_path)
    plan = _plan(music.asset_id, bed=True)
    out = _run(plan, project, [{"change_type": "audio.sfx", "params": {}}])
    graded = _apply(plan, out, project)
    sfx = [x for x in graded.sounds if x.kind == "sfx"]
    music_items = [x for x in graded.sounds if x.kind == "music"]
    assert sfx and all(x.kind == "sfx" for x in sfx)
    # Section-aware music: hook section (clip 0, role="hook") gets a music track with reduced gain
    assert music_items and all(x.gain_db < plan.audio.music_gain_db for x in music_items)
    for name in ("music_fits_duration", "sfx_density_ok", "license_ok", "beat_aligned_hits"):
        result = _gate(name, plan, graded, project)
        assert result.status in ("passed", "skipped"), (name, result)
    grid = project.load_beats(music.asset_id)
    assert grid and grid.beats_ms
    names = {a.asset_id: a.original_filename[4:-4] for a in project.assets()}
    assert all(min(abs((x.start_ms + x.duration_ms if names[x.asset_id] in END_ALIGNED else x.start_ms) - b)
                   for b in grid.beats_ms) <= RULES["beat_tolerance_ms"] for x in sfx)


def test_beat_sync_snaps_a_placed_hit_and_starts_the_bed_on_a_beat(tmp_path):
    project, music = _music_project(tmp_path, seconds=10)
    plan = _plan(music.asset_id, bed=True)
    sfx = _run(plan, project, [{"change_type": "audio.sfx", "params": {"kinds": ["impact"]}}])
    plan = _apply(plan, sfx, project)
    off = plan.sounds[0].model_copy(update={"start_ms": plan.sounds[0].start_ms + 123})
    plan = plan.model_copy(update={"sounds": [off]})
    out = _run(plan, project, [{"change_type": "audio.beat_sync", "params": {}}])
    graded = _apply(plan, out, project)
    grid = project.load_beats(music.asset_id)
    assert min(abs(graded.sounds[0].start_ms - b) for b in grid.beats_ms) <= RULES["beat_tolerance_ms"]
    assert graded.audio.music_src_in_ms == grid.beats_ms[0] and graded.audio.music_fade_in_ms == RULES["music_fade_in_ms"]
    assert _gate("beat_aligned_hits", plan, graded, project).status in ("passed", "skipped")


def test_beat_sync_moves_a_riser_by_its_end_not_its_start(tmp_path):
    project, music = _music_project(tmp_path, seconds=10)
    plan = _plan(music.asset_id, bed=True)
    plan = _apply(plan, _run(plan, project, [{"change_type": "audio.sfx", "params": {"kinds": ["riser"]}}]), project)
    lifted = plan.sounds[0].model_copy(update={"start_ms": plan.sounds[0].start_ms + 137})
    plan = plan.model_copy(update={"sounds": [lifted]})
    graded = _apply(plan, _run(plan, project, [{"change_type": "audio.beat_sync", "params": {}}]), project)
    grid = project.load_beats(music.asset_id)
    hit = graded.sounds[0]
    assert min(abs(hit.start_ms + hit.duration_ms - b) for b in grid.beats_ms) <= RULES["beat_tolerance_ms"]
    assert _gate("beat_aligned_hits", plan, graded, project).status == "passed"


class _Stub:
    def __init__(self, assets, beats=None):
        self._a = {a.asset_id: a for a in assets}
        self._b = beats

    def asset(self, aid):
        if aid not in self._a:
            raise KeyError(aid)
        return self._a[aid]

    def load_beats(self, aid):
        return self._b


def _asset(aid, role, name="x.wav", ms=5000):
    return MediaAsset(asset_id=aid, relative_path=name, original_filename=name, sha256="0" * 64, role=role, duration_ms=ms, has_audio=True)


def test_density_and_license_gates_flag_bad_plans():
    project = _Stub([_asset("s", "sfx", "sfx_whoosh.wav", 900), _asset("foot", "footage", "clip.mp4"),
                     _asset("bad", "sfx", "sfx_mystery.wav", 900)],
                    BeatGrid(asset_id="s", bpm=120.0, beats_ms=list(range(0, 6001, 500)), provider="onset_dp"))
    before = _plan("s")
    from cutcraft.core.schemas import SoundItem

    dense = before.model_copy(update={"sounds": [SoundItem(id=f"s{i}", asset_id="s", kind="sfx", start_ms=t, duration_ms=300)
                                                  for i, t in enumerate((0, 200, 400))]})
    assert _gate("sfx_density_ok", before, dense, project).status == "failed"
    unlicensed = before.model_copy(update={"sounds": [SoundItem(id="s0", asset_id="foot", kind="sfx", start_ms=500, duration_ms=300)]})
    assert _gate("license_ok", before, unlicensed, project).status == "failed"
    unknown = before.model_copy(update={"sounds": [SoundItem(id="s1", asset_id="bad", kind="sfx", start_ms=500, duration_ms=300)]})
    assert _gate("license_ok", before, unknown, project).status == "failed"


def test_revision_parses_sound_effects_and_beat_sync():
    d, unsupported = classify("add whooshes on the cuts")
    assert [x.change_type for x in d] == ["audio.sfx"] and d[0].params["kinds"] == ["whoosh"]
    d, _u = classify("remove the sound effects")
    assert d[0].change_type == "audio.sfx" and d[0].params["action"] == "clear"
    d, _u = classify("sync the sound effects to the beat")
    assert {x.change_type for x in d} == {"audio.beat_sync"}
    d, _u = classify("sync the music to the beat")
    assert [x.change_type for x in d] == ["audio.beat_sync"]
    d, _u = classify("cut on the beat")
    assert [x.change_type for x in d] == ["timing.beat_sync"]
    assert not unsupported


def test_sound_design_is_scheduled_and_stays_opt_in():
    assert agents_for(["audio.sfx"]) == ["sound_designer", "renderer", "qa"]
    from cutcraft.orchestrator.master import load_template

    assert "sound_designer" not in [t["agent"] for t in load_template("shorts_talking_head")["tasks"]]


# ------------------------------------------------------------------------------------------------ R5.4 sound design upgrade
def test_sfx_no_speech_mask_gate():
    project = _Stub(
        [_asset("s", "sfx", "sfx_whoosh.wav", 900)],
        BeatGrid(asset_id="s", bpm=120.0, beats_ms=list(range(0, 6001, 500)), provider="onset_dp"),
    )
    # Transcript with speech words at 500-1500 ms
    tr = Transcript(
        asset_id="s",
        language="en",
        words=[
            Word(text="hello", start_ms=500, end_ms=1000),
            Word(text="world", start_ms=1100, end_ms=1500),
        ],
    )
    project._tr = tr

    plan = _plan("s")
    # SFX overlapping speech (500-1500 ms) -> should fail
    masked = plan.model_copy(update={"sounds": [SoundItem(id="s0", asset_id="s", kind="sfx", start_ms=700, duration_ms=400)]})
    ctx = GateContext(project=project, task={}, plan_before=plan, plan_after=masked, output=None, rules=RULES, transcripts={"s": tr})
    assert sfx_no_speech_mask(ctx).status == "failed"
    # SFX not overlapping speech (2000-2500 ms) -> should pass
    clear = plan.model_copy(update={"sounds": [SoundItem(id="s0", asset_id="s", kind="sfx", start_ms=2000, duration_ms=400)]})
    ctx2 = GateContext(project=project, task={}, plan_before=plan, plan_after=clear, output=None, rules=RULES, transcripts={"s": tr})
    assert sfx_no_speech_mask(ctx2).status == "passed"


def test_music_mood_match_gate():
    project = _Stub(
        [_asset("m", "music", "bed.wav", 60000)],
        BeatGrid(asset_id="m", bpm=120.0, beats_ms=list(range(0, 60000, 500)), provider="onset_dp"),
    )

    # Punchy style expects BPM >= 100 -> 120 BPM passes
    plan = _plan("m", bed=True)
    plan.brief = plan.brief.model_copy(update={"style": "punchy"})
    assert _gate("music_mood_match", plan, plan, project).status == "passed"

    # Calm style expects BPM <= 100 -> 120 BPM fails
    plan2 = _plan("m", bed=True)
    plan2.brief = plan2.brief.model_copy(update={"style": "calm"})
    assert _gate("music_mood_match", plan2, plan2, project).status == "failed"

    # No music -> skip
    plan3 = _plan("m", bed=True)
    plan3.audio = plan3.audio.model_copy(update={"music_asset_id": None})
    assert _gate("music_mood_match", plan3, plan3, project).status == "skipped"

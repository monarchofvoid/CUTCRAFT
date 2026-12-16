"""Phase 2 - diarisation: measured speaker turns, per-word labels, turn-aware pacing, active-speaker framing."""
import json
import threading
import time
import wave

import numpy as np

from cutcraft import demo
from cutcraft.agents.base import AgentContext
from cutcraft.agents.framer.impl import Framer
from cutcraft.agents.framer import gates as _framer_gates  # noqa: F401  (registers the gates)
from cutcraft.agents.transcriber import gates as _transcriber_gates  # noqa: F401
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.analysis.pipeline import stage_asr, stage_audio, stage_derive, stage_diar
from cutcraft.asr.mock import SidecarASR
from cutcraft.core.ops import OpContext, execute
from cutcraft.core.schemas import (Clip, Diarisation, EditPlan, FaceBox, FaceTrack, MediaAsset, SpeakerTurn,
                                   Transcript, Word)
from cutcraft.core.store import Workspace
from cutcraft.media import ingest
from cutcraft.media.diarisation import diarise, label_words
from cutcraft.media.ffmpeg import ffmpeg

SR = 16000


# ------------------------------------------------------------------ synthetic voices (formant-filtered pulse trains)
def voice(seconds, f0, formants, seed=0, syllables=4.0):
    rng = np.random.default_rng(seed)
    n = int(SR * seconds)
    t = np.arange(n) / SR
    exc, phase = np.zeros(n), 0.0
    while phase < n:
        exc[int(phase)] += 1.0
        phase += SR / f0 * (1 + 0.01 * rng.standard_normal())
    exc += 0.02 * rng.standard_normal(n)
    freqs = np.fft.rfftfreq(n, 1 / SR)
    gain = sum(np.exp(-0.5 * ((freqs - f) / bw) ** 2) for f, bw in formants)
    y = np.fft.irfft(np.fft.rfft(exc) * gain, n)
    return y / (np.abs(y).max() + 1e-9) * (0.55 + 0.45 * np.sin(2 * np.pi * syllables * t) ** 2)


def write_conversation(path, turns=6, pause_ms=250, same_voice=False):
    """Alternating speakers (or one voice) -> wav path, truth labels, a word-aligned transcript."""
    parts, spans, truth, t = [], [], [], 0.0
    for k in range(turns):
        who = 0 if same_voice else k % 2
        forms = [(700, 90), (1220, 110), (2600, 140)] if who == 0 else [(420, 80), (2100, 120), (3000, 160)]
        parts.append(voice(1.5, 110 if who == 0 else 205, forms, seed=k))
        spans.append((t, t + 1.5))
        truth.append(who)
        t += 1.5
        if k < turns - 1:
            parts.append(np.zeros(int(pause_ms / 1000 * SR)))
            t += pause_ms / 1000
    x = np.concatenate(parts)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((x / np.abs(x).max() * 0.9 * 32767).astype(np.int16).tobytes())
    words, i = [], 0
    for a, _b in spans:
        for j in range(3):
            words.append(Word(text=f"w{i}", start_ms=int((a + j * 0.5) * 1000), end_ms=int((a + j * 0.5 + 0.42) * 1000)))
            i += 1
    return truth, Transcript(asset_id="a", language="en", words=words)


# ------------------------------------------------------------------ measured diarisation
def test_two_speakers_get_separate_turns_and_word_labels(tmp_path):
    truth, tr = write_conversation(tmp_path / "two.wav")
    d = diarise(tmp_path / "two.wav", tr)
    assert d.provider == "mfcc_agglomerative" and d.speakers == ["S1", "S2"] and d.confidence > 0.5
    assert len(d.turns) == len(truth) and [t.speaker for t in d.turns] == ["S1", "S2"] * (len(truth) // 2)
    labelled = label_words(tr, d)
    by_time = sorted(labelled.words, key=lambda w: w.start_ms)
    assert [w.speaker for w in by_time] == ["S1", "S1", "S1", "S2", "S2", "S2"] * (len(truth) // 2)


def test_one_voice_never_becomes_two_speakers(tmp_path):
    _truth, tr = write_conversation(tmp_path / "mono.wav", turns=5, same_voice=True)
    d = diarise(tmp_path / "mono.wav", tr)
    assert d.provider == "mfcc_agglomerative" and d.speakers == ["S1"] and d.confidence == 0.0
    assert len({t.speaker for t in d.turns}) == 1 and all(w.speaker == "S1" for w in label_words(tr, d).words)


def _podcast_mp4(tmp_path, two_speakers=True):
    wav = tmp_path / "pod.wav"
    _truth, tr = write_conversation(wav, same_voice=not two_speakers)
    mp4 = tmp_path / "pod.mp4"
    ffmpeg(["-y", "-f", "lavfi", "-i", "color=c=gray:s=360x640:r=15", "-i", str(wav), "-shortest",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(mp4)])
    return mp4, tr


def test_stage_diar_labels_the_persisted_transcript_and_caches(tmp_path):
    mp4, tr = _podcast_mp4(tmp_path)
    p = Workspace(tmp_path / "ws").create("pod")
    a = ingest.ingest_file(p, mp4, mp4.name, move=False)
    p.resolve(a.relative_path).with_suffix(".transcript.json").write_text(
        json.dumps({"language": "en", "words": [w.model_dump(exclude={"speaker"}) for w in tr.words]}), encoding="utf-8")
    a, _ = stage_derive(p, a)
    stage_audio(p, a)
    stage_asr(p, a, SidecarASR())
    provider, cached = stage_diar(p, a)
    assert provider == "mfcc_agglomerative" and cached is False
    d = p.load_diarisation(a.asset_id)
    assert d.speakers == ["S1", "S2"] and len(d.turns) == 6
    assert {w.speaker for w in p.load_transcript(a.asset_id).words} == {"S1", "S2"}
    assert stage_diar(p, a) == ("mfcc_agglomerative", True)


def test_placeholder_transcript_has_no_speakers(tmp_path):
    src = demo.make_sample(tmp_path / "src", slot_s=2)
    p = Workspace(tmp_path / "ws").create("ph")
    a = ingest.ingest_file(p, src, src.name, move=False)
    a, _ = stage_derive(p, a)
    stage_audio(p, a)
    stage_asr(p, a, SidecarASR())  # no sidecar copied into the project -> placeholder
    assert p.load_transcript(a.asset_id).is_placeholder
    assert stage_diar(p, a) == ("none", False)
    assert p.load_diarisation(a.asset_id).turns == []
    assert all(w.speaker is None for w in p.load_transcript(a.asset_id).words)


# ------------------------------------------------------------------ turn-aware pacing (no robotic pauses)
def _foot():
    return MediaAsset(asset_id="a", original_filename="a.mp4", relative_path="assets/originals/a.mp4", sha256="0",
                      duration_ms=6000, width=1280, height=720, fps_num=30, has_audio=True)


def test_tighten_keeps_a_natural_pause_at_a_speaker_change():
    tr = Transcript(asset_id="a", language="en", words=[
        Word(text="one", start_ms=0, end_ms=1000, speaker="S1"),
        Word(text="two", start_ms=1600, end_ms=2200, speaker="S1"),
        Word(text="three", start_ms=3000, end_ms=3600, speaker="S2"),
    ])
    plan = EditPlan(project_id="p", clips=[Clip(id="c", asset_id="a", src_in_ms=0, src_out_ms=4000)])
    ctx = OpContext(assets={"a": _foot()}, transcripts={"a": tr}, actor="ai")
    new, _msg, _w = execute(plan, "tighten_silences", {"max_gap_ms": 450, "keep_ms": 80, "turn_keep_ms": 220}, ctx)
    assert [(c.src_in_ms, c.src_out_ms) for c in new.clips] == [(0, 1080), (1520, 2420), (2780, 4000)]
    # same speaker: 80 ms kept each side (160 ms pause); speaker change: 220 ms each side (440 ms pause)
    assert new.clips[1].src_in_ms - new.clips[0].src_out_ms == 440
    assert new.clips[2].src_in_ms - new.clips[1].src_out_ms == 360
    rules = get_registry().get("fine_cutter").rules
    ctx_gate = GateContext(project=None, task={}, plan_before=plan, plan_after=new, output=None, rules=rules,
                           assets={"a": _foot()}, transcripts={"a": tr})
    assert GATES["turn_pauses_natural"](ctx_gate).status == "passed"
    blunt, _m2, _w2 = execute(plan, "tighten_silences", {"max_gap_ms": 450, "keep_ms": 80}, ctx)
    ctx_gate.plan_after, ctx_gate.transcripts = blunt, {"a": tr}
    assert GATES["turn_pauses_natural"](ctx_gate).status == "failed"  # 160 ms: the reply is butted against the voice


# ------------------------------------------------------------------ active-speaker framing
class _FramerStub:
    def __init__(self, tracks, d):
        self._tracks, self._d = tracks, d

    def load_faces(self, asset_id):
        return "yunet", self._tracks

    def load_diarisation(self, asset_id):
        return self._d

    def asset(self, asset_id):
        return _foot()


def _two_turns():
    return Diarisation(asset_id="a", provider="mfcc_agglomerative", speakers=["S1", "S2"], turns=[
        SpeakerTurn(speaker="S1", start_ms=0, end_ms=3000), SpeakerTurn(speaker="S2", start_ms=3000, end_ms=6000)])


def _box(t, x):
    return FaceBox(t_ms=t, x=x, y=0.5, w=0.2, h=0.3, score=0.9)


def _run_framer(plan, project, rules):
    ctx = AgentContext(project=project, run_id="r", task={}, plan=plan, blackboard={}, toolbelt=None, rules=rules, skill="",
                       settings=None, provider=None, attempt=1, feedback=[], use_fallback=False, cancel=threading.Event(),
                       deadline=time.time() + 30, emit=lambda *_a: None)
    out = Framer().run(ctx)
    after = plan
    octx = OpContext(assets={"a": project.asset("a")}, transcripts={}, actor="ai")
    for op in out.ops:
        after, _msg, _w = execute(after, op["tool"], op["params"], octx)
    return out, after


def test_framer_follows_the_track_that_belongs_to_the_speaker():
    rules = get_registry().get("framer").rules
    plan = EditPlan(project_id="p", clips=[Clip(id="c", asset_id="a", src_in_ms=0, src_out_ms=3000)])
    tracks = [FaceTrack(track_id="A", asset_id="a", boxes=[_box(t, 0.2) for t in range(0, 3001, 400)]),
              FaceTrack(track_id="B", asset_id="a", boxes=[_box(t, 0.8) for t in range(3200, 6001, 400)])]
    project = _FramerStub(tracks, _two_turns())
    out, after = _run_framer(plan, project, rules)
    assert out.data["active_speaker"] == 1 and out.data["ambiguous"] == 0 and "on the active speaker" in out.decision_notes[-1]
    assert all(abs(k.focus_x - 0.2) < 0.05 for k in after.clips[0].crop.path)
    gate = GATES["active_speaker_framed"](GateContext(project=project, task={}, plan_before=plan, plan_after=after,
                                                      output=out, rules=rules, assets={}, transcripts={}))
    assert gate.status == "passed"


def test_two_faces_always_on_screen_stay_on_the_dominant_subject_and_the_gate_skips():
    rules = get_registry().get("framer").rules
    plan = EditPlan(project_id="p", clips=[Clip(id="c", asset_id="a", src_in_ms=0, src_out_ms=6000)])
    tracks = [FaceTrack(track_id="A", asset_id="a", boxes=[_box(t, 0.2) for t in range(0, 6001, 400)]),
              FaceTrack(track_id="B", asset_id="a", boxes=[_box(t, 0.8) for t in range(0, 6001, 400)])]
    project = _FramerStub(tracks, _two_turns())
    out, after = _run_framer(plan, project, rules)
    assert out.data["active_speaker"] == 0 and out.data["ambiguous"] == 1
    gate = GATES["active_speaker_framed"](GateContext(project=project, task={}, plan_before=plan, plan_after=after,
                                                      output=out, rules=rules, assets={}, transcripts={}))
    assert gate.status == "skipped"


# ------------------------------------------------------------------ transcriber gate + manifest
class _DiarStub:
    def __init__(self, tr, d):
        self._tr, self._d = tr, d

    def load_transcript(self, asset_id):
        return self._tr

    def load_diarisation(self, asset_id):
        return self._d


def _label_gate(tr, d, rules):
    out = type("O", (), {"data": {"assets": ["a"]}})()
    return GATES["speaker_labels_consistent"](GateContext(project=_DiarStub(tr, d), task={}, plan_before=None,
                                                          plan_after=None, output=out, rules=rules, assets={}, transcripts={}))


def test_speaker_labels_gate_requires_every_word_inside_a_turn_of_its_speaker():
    rules = get_registry().get("transcriber").rules
    d = _two_turns()
    good = Transcript(asset_id="a", language="en", words=[Word(text="hi", start_ms=500, end_ms=900, speaker="S1")])
    assert _label_gate(good, d, rules).status == "passed"
    bad = Transcript(asset_id="a", language="en", words=[Word(text="hi", start_ms=500, end_ms=900, speaker="S2")])
    assert _label_gate(bad, d, rules).status == "failed"
    unlabelled = Transcript(asset_id="a", language="en", words=[Word(text="hi", start_ms=500, end_ms=900)])
    assert _label_gate(unlabelled, d, rules).status == "failed"


def test_manifests_registered_the_new_tools_and_gates():
    tr = get_registry().get("transcriber").manifest
    assert {"diarize", "get_speakers"} <= set(tr.tools) and "speaker_labels_consistent" in {g.name for g in tr.gates}
    fr = get_registry().get("framer").manifest
    assert "get_speakers" in fr.tools and "active_speaker_framed" in {g.name for g in fr.gates}

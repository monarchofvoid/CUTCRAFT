"""Wave A transcriber: custom ASR vocabulary from brief keywords + brand kit (hint, report, cache, gate)."""
import json
import threading
import time
import wave
from pathlib import Path

import numpy as np

from cutcraft.agents.base import AgentContext, AgentOutput
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.registry import get_registry
from cutcraft.agents.transcriber import gates as _transcriber_gates  # noqa: F401
from cutcraft.agents.transcriber.impl import Transcriber
from cutcraft.analysis.pipeline import stage_asr, stage_derive
from cutcraft.asr import faster_whisper_asr as fw
from cutcraft.asr import vocabulary as vocab
from cutcraft.asr.mock import SidecarASR
from cutcraft.core.schemas import BrandKit, Brief, EditPlan, Transcript, Word
from cutcraft.core.store import Workspace, atomic_write_json, read_json
from cutcraft.media import ingest
from cutcraft.tools.registry import ToolBelt

BURSTS = [(200, 600), (1000, 1400), (1800, 2500)]


def _wav(path: Path, total_ms: int = 3000) -> Path:
    sr = 16000
    n = sr * total_ms // 1000
    x = np.zeros(n, dtype=np.float64)
    t = np.arange(n) / sr
    for a, b in BURSTS:
        s, e = sr * a // 1000, sr * b // 1000
        x[s:e] = 0.4 * np.sin(2 * np.pi * 440 * t[s:e])
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((x * 32767).astype(np.int16).tobytes())
    return path


def _words(texts=("Welcome", "to", "Acme", "Fitness", "and", "Hinglishh", "tips")):
    return [Word(text=x, start_ms=250 + i * 350, end_ms=500 + i * 350, prob=0.9) for i, x in enumerate(texts)]


def test_compile_terms_merges_brief_keywords_and_brand_and_sanitizes():
    brief = Brief(keywords=[" Pricing ", "pricing", "", "x" * 50])
    brand = BrandKit(name=" Acme   Fitness ")
    assert vocab.compile_terms(brief, brand) == ["Pricing", "x" * 40, "Acme Fitness"]
    assert vocab.compile_terms(Brief(keywords=[f"t{i}" for i in range(40)]), BrandKit(name="Acme"))[:3] == ["t0", "t1", "t2"]
    assert len(vocab.compile_terms(Brief(keywords=[f"t{i}" for i in range(40)]), BrandKit(name="Acme"))) == 32
    assert vocab.compile_terms(None, None) == []
    assert vocab.sanitize(["a", "A", " b  c "]) == ["a", "b c"]


def test_report_finds_exact_terms_phrases_and_near_misses():
    t = Transcript(asset_id="a", language="en", words=[Word(text=x, start_ms=i * 400, end_ms=i * 400 + 300, prob=0.9)
                                                       for i, x in enumerate(["Hello,", "Hinglishh", "Acme", "Fitness.", "world"])])
    rep = vocab.report(t, ["Hinglish", "acme fitness", "nowhere"], "stub")
    assert rep["terms"] == ["Hinglish", "acme fitness", "nowhere"]
    assert rep["matched"] == ["acme fitness"]
    assert rep["near_misses"] == [{"term": "Hinglish", "word": "Hinglishh", "start_ms": 400}]
    assert vocab.term_in_transcript("Acme   Fitness", t) and not vocab.term_in_transcript("Acme world", t)
    assert vocab.report(t, ["Hinglish"], "stub")["near_misses"][0]["word"] == "Hinglishh"


class _StubASR:
    name = "stub"

    def __init__(self, words=None):
        self.words, self.calls = words or _words(), []

    def transcribe(self, audio, asset_id, language=None, *, silences=None, duration_ms=0, sidecar_for=None, vocabulary="unset"):
        self.calls.append(vocabulary)
        return Transcript(asset_id=asset_id, language="en", model="stub", words=[w.model_copy() for w in self.words])


def test_stage_asr_sends_the_hint_reports_matches_and_reruns_when_the_vocabulary_changes(tmp_path):
    p = Workspace(tmp_path / "ws").create("vocab")
    a = ingest.ingest_file(p, _wav(tmp_path / "speech.wav"), "speech.wav", role="music")
    a, _ = stage_derive(p, a)
    asr = _StubASR()
    terms = ["Acme Fitness", "Hinglish"]

    assert stage_asr(p, a, asr, vocabulary=terms) is False
    assert asr.calls == [terms]
    rep = read_json(p.analysis_path(f"asr_vocab_{a.asset_id}.json"), {})
    assert rep["matched"] == ["Acme Fitness"] and rep["near_misses"][0]["word"] == "Hinglishh"
    assert rep["provider"] == "stub" and rep["terms"] == terms and rep["words"] == 7 and not rep["placeholder"]
    assert [w.text for w in p.load_transcript(a.asset_id).words] == [w.text for w in _words()]  # never rewrites words

    assert stage_asr(p, a, asr, vocabulary=terms) is True and len(asr.calls) == 1
    assert stage_asr(p, a, asr) is True and len(asr.calls) == 1  # None keeps the cached vocabulary
    assert stage_asr(p, a, asr, vocabulary=["Acme"]) is False and len(asr.calls) == 2
    assert read_json(p.analysis_path(f"asr_vocab_{a.asset_id}.json"), {})["terms"] == ["Acme"]
    assert stage_asr(p, a, asr, force=True) is False and asr.calls[-1] == "unset"
    assert read_json(p.analysis_path(f"asr_vocab_{a.asset_id}.json"), {})["terms"] == []


def test_transcribe_tool_reports_vocabulary_without_changing_imported_words(tmp_path):
    p = Workspace(tmp_path / "ws").create("tool")
    a = ingest.ingest_file(p, _wav(tmp_path / "speech.wav"), "speech.wav", role="music")
    a, _ = stage_derive(p, a)
    sidecar = p.resolve(a.relative_path).with_suffix(".transcript.json")
    sidecar.write_text(json.dumps({"language": "en", "words": [w.model_dump() for w in _words()]}), encoding="utf-8")
    belt = ToolBelt("transcriber", get_registry().get("transcriber").manifest.tools, p)
    r = belt.call("transcribe", asset_id=a.asset_id, force_fallback=True, vocabulary=["Acme Fitness", "Hinglish"])
    assert r["vocabulary_terms"] == ["Acme Fitness", "Hinglish"] and r["vocabulary_matched"] == ["Acme Fitness"]
    assert r["vocabulary_near_misses"][0]["term"] == "Hinglish" and r["words"] == 7
    assert p.load_transcript(a.asset_id).words[5].text == "Hinglishh"
    again = belt.call("transcribe", asset_id=a.asset_id, force_fallback=True, vocabulary=["Acme Fitness", "Hinglish"])
    assert again["cached"] is True and again["vocabulary_matched"] == ["Acme Fitness"]
    changed = belt.call("transcribe", asset_id=a.asset_id, force_fallback=True, vocabulary=["Hinglish", "tips"])
    assert changed["cached"] is True and p.load_transcript(a.asset_id).words[5].text == "Hinglishh"  # imported words never re-transcribed
    assert changed["vocabulary_terms"] == ["Hinglish", "tips"] and changed["vocabulary_matched"] == ["tips"]
    assert read_json(p.analysis_path(f"asr_vocab_{a.asset_id}.json"), {})["provider"] == "imported"


def test_faster_whisper_receives_hotwords_only_when_vocabulary_is_given(tmp_path, env):
    seen = {}

    class Seg:
        words = [type("W", (), {"word": " Acme", "start": 0.1, "end": 0.5, "probability": 0.9})()]

    class FakeModel:
        def transcribe(self, audio, **kw):
            seen.clear()
            seen.update(kw)
            return iter([Seg()]), type("I", (), {"language": "en"})()

    asr = fw.FasterWhisperASR(env["settings"])
    asr._model = FakeModel()
    wav = env["project"].resolve(env["asset"].audio_path)
    asr.transcribe(wav, "a1", vocabulary=["Acme", "Hinglish"])
    assert seen["hotwords"] == "Acme, Hinglish"
    asr.transcribe(wav, "a1")
    assert "hotwords" not in seen


def test_transcriber_agent_compiles_vocabulary_from_brief_and_brand(tmp_path):
    from cutcraft import demo

    p = Workspace(tmp_path / "ws").create("agent")
    p.set_brand(BrandKit(name="Acme"))
    src = demo.make_sample(tmp_path / "src", slot_s=1)
    a = ingest.ingest_file(p, src, src.name, move=False)
    a, _ = stage_derive(p, a)
    sidecar = p.resolve(a.relative_path).with_suffix(".transcript.json")
    agent_words = _words(("Welcome", "to", "Acme", "Fitness", "and", "pricing", "Hinglishh"))
    sidecar.write_text(json.dumps({"language": "en", "words": [w.model_dump() for w in agent_words]}), encoding="utf-8")
    belt = ToolBelt("transcriber", get_registry().get("transcriber").manifest.tools, p)
    ctx = AgentContext(project=p, run_id="r", task={"objective": {"brief": "make a 20 second vertical reel about pricing and hinglish"}},
                       plan=EditPlan(project_id=p.id), blackboard={}, toolbelt=belt, rules=get_registry().get("transcriber").rules,
                       skill="", settings=None, provider=None, attempt=1, feedback=[], use_fallback=False, cancel=threading.Event(),
                       deadline=time.time() + 60, emit=lambda *_a: None)
    out = Transcriber().run(ctx)
    stat = out.data["per"][a.asset_id]
    assert stat["vocabulary_terms"] == 3 and stat["vocabulary_matched"] == 2 and stat["vocabulary_near_misses"] == 1
    assert any("vocabulary: 2 of 3 term(s) heard exactly, 1 near miss" in n for n in out.decision_notes)
    rep = read_json(p.analysis_path(f"asr_vocab_{a.asset_id}.json"), {})
    assert rep["terms"] == ["pricing", "hinglish", "Acme"]


def _gate(project, aid: str):
    return GATES["vocabulary_report_valid"](GateContext(
        project=project, task={}, plan_before=None, plan_after=None,
        output=AgentOutput(data={"assets": [aid]}), rules=get_registry().get("transcriber").rules))


def test_gate_accepts_a_real_report_and_catches_seeded_defects(tmp_path):
    p = Workspace(tmp_path / "ws").create("gate")
    a = ingest.ingest_file(p, _wav(tmp_path / "speech.wav"), "speech.wav", role="music")
    a, _ = stage_derive(p, a)
    asr = _StubASR()
    stage_asr(p, a, asr, vocabulary=["Acme Fitness", "Hinglish"])
    assert _gate(p, a.asset_id).status == "passed"
    path = p.analysis_path(f"asr_vocab_{a.asset_id}.json")
    original = read_json(path, {})

    def seed(**kw):
        atomic_write_json(path, {**original, **kw})

    path.unlink()
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and r.measured == "no vocabulary report"
    atomic_write_json(path, original)

    seed(terms=["x" * 45])
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and "bad term list" in r.measured
    seed(terms=[f"t{i}" for i in range(33)])
    assert _gate(p, a.asset_id).status == "failed" and "bad term list" in _gate(p, a.asset_id).measured

    seed(words=8)
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and r.measured == "report says 8 word(s), placeholder=False" and r.threshold == "transcript has 7 word(s), placeholder=False"

    seed(matched=["Hinglish"])
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and r.measured == "matched ['Hinglish']"

    seed(near_misses=[{"term": "Hinglish", "word": "nope", "start_ms": 400}])
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and "near miss" in r.measured

    seed(near_misses=[{"term": "Hinglish", "word": "Hinglishh", "start_ms": -5}])
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and r.measured == "near miss at -5 ms"

    seed(provider="")
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and r.measured == "no ASR provider recorded"

    atomic_write_json(path, original)
    assert _gate(p, a.asset_id).status == "passed"


def test_gate_skips_placeholder_transcripts(tmp_path):
    p = Workspace(tmp_path / "ws").create("placeholder")
    a = ingest.ingest_file(p, _wav(tmp_path / "speech.wav"), "speech.wav", role="music")
    a, _ = stage_derive(p, a)
    stage_asr(p, a, SidecarASR(), vocabulary=["Acme"])
    assert p.load_transcript(a.asset_id).is_placeholder
    assert _gate(p, a.asset_id).status == "skipped"

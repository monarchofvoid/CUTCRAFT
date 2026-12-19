"""Wave A transcriber: word-level language ID with code-switch handling (Hinglish), stage cache, gate and per-language WER."""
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
from cutcraft.analysis.pipeline import STAGES, stage_asr, stage_derive, stage_langid
from cutcraft.asr import language as lang
from cutcraft.asr.mock import SidecarASR
from cutcraft.core.schemas import EditPlan, Transcript, Word
from cutcraft.core.store import Workspace, atomic_write_json, read_json
from cutcraft.eval.asr import evaluate, report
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


def _words(texts=("Hello", "friends", "aaj", "hum", "hai", "batch")):
    return [Word(text=x, start_ms=250 + i * 350, end_ms=500 + i * 350, prob=0.9) for i, x in enumerate(texts)]


class _StubASR:
    name = "stub"

    def __init__(self, words=None):
        self.words, self.calls = words or _words(), []

    def transcribe(self, audio, asset_id, language=None, *, silences=None, duration_ms=0, sidecar_for=None, vocabulary="unset"):
        self.calls.append(vocabulary)
        return Transcript(asset_id=asset_id, language="en", model="stub", words=[w.model_copy() for w in self.words])


def test_words_are_tagged_by_script_and_roman_hindi_lexicon_with_neutral_inheritance():
    assert lang.tag_word("नमस्ते") == "hi"
    assert lang.tag_word("হ্যালো") == "bn"
    assert lang.tag_word("hai") == "hi-Latn" and lang.tag_word("Nahi") == "hi-Latn"
    assert lang.tag_word("Hello") == "en" and lang.tag_word("the") == "en"  # ambiguous English words stay English
    assert lang.tag_word("2024") == "und" and lang.tag_word("...") == "und"
    assert lang.tag_words(["Hello", "99", "hai", "kya", "the"]) == ["en", "en", "hi-Latn", "hi-Latn", "en"]
    assert lang.tag_words(["123", "hai"]) == ["hi-Latn", "hi-Latn"]  # leading neutral inherits the next word
    assert lang.tag_words(["7"]) == ["und"]
    assert lang.base_lang("hi-Latn") == "hi" and lang.base_lang("en") == "en"


def test_detect_reports_spans_shares_switches_and_never_relabels_words():
    mixed = Transcript(asset_id="a", language="en", words=_words())
    before = [w.text for w in mixed.words]
    rep = lang.detect(mixed)
    assert rep["provider"] == lang.PROVIDER and rep["placeholder"] is False and rep["words"] == 6
    assert rep["langs"] == ["en", "en", "hi-Latn", "hi-Latn", "hi-Latn", "en"]
    assert rep["spans"] == [
        {"lang": "en", "start_ms": 250, "end_ms": 500 + 350, "words": 2},
        {"lang": "hi", "start_ms": 250 + 2 * 350, "end_ms": 500 + 4 * 350, "words": 3},
        {"lang": "en", "start_ms": 250 + 5 * 350, "end_ms": 500 + 5 * 350, "words": 1},
    ]
    assert rep["languages"] == ["en", "hi"] and rep["dominant"] == "en"
    assert rep["share"] == {"en": round(3 / 6, 4), "hi": round(3 / 6, 4)}
    assert rep["switch_count"] == 2 and rep["code_switched"] is True
    assert [w.text for w in mixed.words] == before

    hindi = lang.detect(Transcript(asset_id="b", language="hi", words=_words(("नमस्ते", "दोस्त"))))
    assert hindi["languages"] == ["hi"] and hindi["dominant"] == "hi" and hindi["share"] == {"hi": 1.0}
    assert hindi["switch_count"] == 0 and hindi["code_switched"] is False
    assert lang.detect(Transcript(asset_id="c", is_placeholder=True, words=_words()))["provider"] == "none"
    assert lang.detect(Transcript(asset_id="d", words=[]))["code_switched"] is False


def test_stage_langid_caches_and_invalidates_when_asr_rewrites_the_transcript(tmp_path):
    p = Workspace(tmp_path / "ws").create("lang")
    a = ingest.ingest_file(p, _wav(tmp_path / "speech.wav"), "speech.wav", role="music")
    a, _ = stage_derive(p, a)
    asr = _StubASR()
    stage_asr(p, a, asr)
    rep, cached = stage_langid(p, a)
    assert cached is False and rep["code_switched"] is True and rep["languages"] == ["en", "hi"]
    again, cached = stage_langid(p, a)
    assert cached is True and again == rep
    assert read_json(p.analysis_path(f"langid_{a.asset_id}.json"), {}) == rep
    assert STAGES["langid"] == "1"

    asr.words = _words(("नमस्ते", "दोस्त"))
    stage_asr(p, a, asr, force=True)
    rep2, cached = stage_langid(p, a)
    assert cached is False and rep2["languages"] == ["hi"] and rep2["code_switched"] is False
    manifest = get_registry().get("transcriber").manifest
    assert "language_mix_valid" in {g.name for g in manifest.gates}
    assert "language ID" not in manifest.notes  # notes now list code-switch as implemented


def test_transcribe_tool_and_agent_expose_the_measured_language_mix(tmp_path):
    from cutcraft import demo

    p = Workspace(tmp_path / "ws").create("agent")
    src = demo.make_sample(tmp_path / "src", slot_s=1)
    a = ingest.ingest_file(p, src, src.name, move=False)
    a, _ = stage_derive(p, a)
    sidecar = p.resolve(a.relative_path).with_suffix(".transcript.json")
    sidecar.write_text(json.dumps({"language": "en", "words": [w.model_dump() for w in _words()]}), encoding="utf-8")
    belt = ToolBelt("transcriber", get_registry().get("transcriber").manifest.tools, p)
    r = belt.call("transcribe", asset_id=a.asset_id, force_fallback=True)
    assert r["languages"] == ["en", "hi"] and r["dominant_language"] == "en" and r["code_switched"] is True
    assert r["language_switches"] == 2 and r["language_share"] == {"en": 0.5, "hi": 0.5}
    assert r["cached"] is False and belt.call("transcribe", asset_id=a.asset_id, force_fallback=True)["cached"] is True

    ctx = AgentContext(project=p, run_id="r", task={"objective": {"brief": ""}}, plan=EditPlan(project_id=p.id), blackboard={}, toolbelt=belt,
                       rules=get_registry().get("transcriber").rules, skill="", settings=None, provider=None, attempt=1, feedback=[],
                       use_fallback=False, cancel=threading.Event(), deadline=time.time() + 60, emit=lambda *_a: None)
    out = Transcriber().run(ctx)
    stat = out.data["per"][a.asset_id]
    assert stat["code_switched"] is True and stat["dominant_language"] == "en" and stat["language_switches"] == 2
    assert any("code-switch: en 50%, hi 50% (2 switch(es))" in n for n in out.decision_notes)


def _gate(project, aid: str):
    return GATES["language_mix_valid"](GateContext(
        project=project, task={}, plan_before=None, plan_after=None,
        output=AgentOutput(data={"assets": [aid]}), rules=get_registry().get("transcriber").rules))


def test_gate_accepts_a_real_report_and_catches_seeded_defects(tmp_path):
    p = Workspace(tmp_path / "ws").create("lang_gate")
    a = ingest.ingest_file(p, _wav(tmp_path / "speech.wav"), "speech.wav", role="music")
    a, _ = stage_derive(p, a)
    stage_asr(p, a, _StubASR())
    assert _gate(p, a.asset_id).status == "failed"  # no report yet
    stage_langid(p, a)
    assert _gate(p, a.asset_id).status == "passed"
    path = p.analysis_path(f"langid_{a.asset_id}.json")
    original = read_json(path, {})

    def seed(**kw):
        atomic_write_json(path, {**original, **kw})

    path.unlink()
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and r.measured == "no language report"
    atomic_write_json(path, original)

    seed(words=5)
    assert _gate(p, a.asset_id).status == "failed"
    seed(langs=original["langs"][:-1])
    assert _gate(p, a.asset_id).status == "failed"
    seed(provider="")
    assert "no language provider" in _gate(p, a.asset_id).measured
    seed(placeholder=True)
    assert "placeholder=False" in _gate(p, a.asset_id).threshold
    seed(langs=["en", "en", "hi", "hi", "hi", "und"])
    assert _gate(p, a.asset_id).status == "failed"
    seed(spans=[{"lang": "en", "start_ms": 0, "end_ms": 500, "words": 6}])
    assert "spans do not match" in _gate(p, a.asset_id).measured
    seed(spans=[{"lang": "en", "start_ms": 900, "end_ms": 800, "words": 2}, *original["spans"][1:]])
    r = _gate(p, a.asset_id)
    assert r.status == "failed" and r.measured == "span en 900-800 (2 word(s))" and "ordered, in-clip" in r.threshold
    seed(spans=[{"lang": "en", "start_ms": 0, "end_ms": 999999, "words": 2}, *original["spans"][1:]])
    assert "ordered, in-clip" in _gate(p, a.asset_id).threshold
    seed(switch_count=0)
    assert "switch(es)" in _gate(p, a.asset_id).measured
    seed(code_switched=False)
    assert "code_switched" in _gate(p, a.asset_id).measured
    seed(share={"en": 0.9, "hi": 0.1})
    assert "shares match" in _gate(p, a.asset_id).threshold
    seed(dominant="hi")
    assert "dominant" in _gate(p, a.asset_id).threshold

    atomic_write_json(path, original)
    assert _gate(p, a.asset_id).status == "passed"


def test_gate_skips_placeholder_transcripts(tmp_path):
    p = Workspace(tmp_path / "ws").create("lang_placeholder")
    a = ingest.ingest_file(p, _wav(tmp_path / "speech.wav"), "speech.wav", role="music")
    a, _ = stage_derive(p, a)
    stage_asr(p, a, SidecarASR())
    stage_langid(p, a)
    assert p.load_transcript(a.asset_id).is_placeholder
    assert _gate(p, a.asset_id).status == "skipped"


def test_eval_wer_is_measured_and_gated_per_language(tmp_path):
    ref = [{"text": x, "start_ms": i * 400} for i, x in enumerate(["hello", "world", "hai", "kya"])]
    hyp = [{"text": x, "start_ms": i * 400} for i, x in enumerate(["hello", "world", "hai", "kya"])]
    r = evaluate(ref, hyp)
    assert r["wer"] == 0 and r["wer_by_language"]["en"]["wer"] == 0 and r["wer_by_language"]["hi"]["wer"] == 0
    assert r["wer_by_language"]["en"]["words_ref"] == 2 and r["wer_by_language"]["hi"]["words_ref"] == 2

    # substitution attributed to the reference word's language; insertion to the hypothesis word's language
    hyp = [{"text": x, "start_ms": i * 400} for i, x in enumerate(["hello", "world", "hai", "xyz", "extra"])]
    r = evaluate(ref, hyp)
    assert r["wer_by_language"]["hi"] == {"words_ref": 2, "errors": 1, "wer": 0.5}
    assert r["wer_by_language"]["en"] == {"words_ref": 2, "errors": 1, "wer": 0.5}
    assert evaluate([{"text": "नमस्ते", "lang": "hi"}], [{"text": "नमस्ते"}])["wer_by_language"]["hi"]["wer"] == 0

    # 20 English + 2 Hindi words: corrupting both Hindi words is 9% overall (passes overall) but 100% Hindi (must fail)
    ref = [{"text": w, "start_ms": i * 300} for i, w in enumerate(["hello"] * 20 + ["hai", "kya"])]
    hyp = [{"text": "hello", "start_ms": i * 300} for i in range(20)] + [{"text": "hello", "start_ms": 6000}, {"text": "hello", "start_ms": 6300}]
    ref_path, hyp_path = tmp_path / "ref.json", tmp_path / "hyp.json"
    ref_path.write_text(json.dumps({"words": ref}), encoding="utf-8")
    hyp_path.write_text(json.dumps({"words": hyp}), encoding="utf-8")
    rep = report(ref_path, hyp_path, max_wer=0.15)
    assert rep["wer"] <= 0.15 and rep["wer_by_language"]["hi"]["wer"] == 1.0
    assert rep["failed_languages"] == ["hi"] and rep["verdict"] != "usable"
    hyp[20]["text"] = "hai"; hyp[21]["text"] = "kya"
    hyp_path.write_text(json.dumps({"words": hyp}), encoding="utf-8")
    rep = report(ref_path, hyp_path, max_wer=0.15)
    assert rep["verdict"] == "usable" and rep["failed_languages"] == []

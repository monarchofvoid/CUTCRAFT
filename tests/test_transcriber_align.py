"""Wave A transcriber: energy-VAD word-edge alignment (align_words), its gate and measurable boundary error."""
import json
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from cutcraft.agents.base import AgentOutput
from cutcraft.agents.gates import GATES, GateContext
from cutcraft.agents.intake import gates as _intake_gates  # noqa: F401
from cutcraft.agents.registry import get_registry
from cutcraft.agents.transcriber import gates as _transcriber_gates  # noqa: F401
from cutcraft.analysis.pipeline import stage_align, stage_derive
from cutcraft.core.schemas import Transcript, Word
from cutcraft.core.store import Workspace, atomic_write_json, read_json
from cutcraft.media import align, ingest
from cutcraft.media.audio_events import link_events_to_words
from cutcraft.tools.registry import ToolBelt

BURSTS = [(200, 600), (1000, 1400), (1800, 2500)]
TRUTH = [(200, 600), (1000, 1400), (1800, 2500)]


def _speech_wav(path: Path, bursts=BURSTS, total_ms: int = 3000) -> Path:
    sr = 16000
    n = sr * total_ms // 1000
    x = np.zeros(n, dtype=np.float64)
    t = np.arange(n) / sr
    for a, b in bursts:
        s, e = sr * a // 1000, sr * b // 1000
        x[s:e] = 0.4 * np.sin(2 * np.pi * 440 * t[s:e])
    pcm = (x * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return path


def _words(truth=TRUTH, *, shift_start=55, shift_end=45, speaker=None):
    return [Word(text=f"w{i}", start_ms=a + shift_start, end_ms=b - shift_end,
                 speaker=speaker if speaker is not None else None) for i, (a, b) in enumerate(truth)]


def _transcript(words, *, placeholder=False, asset_id="a") -> Transcript:
    return Transcript(asset_id=asset_id, language="en", model="test", is_placeholder=placeholder, words=words)


def test_align_snaps_word_edges_to_measured_transitions_and_reports_error(tmp_path):
    wav = _speech_wav(tmp_path / "speech.wav")
    assert align.speech_regions(wav) == [(a, b) for a, b in BURSTS]
    before = align.measure(wav, _words())
    assert before["measured"] == 6 and before["median_error_ms"] > 30 and before["silent_words"] == 0

    aligned, report = align.align_transcript(wav, _transcript(_words(speaker="S1")))
    assert [(w.start_ms, w.end_ms) for w in aligned.words] == TRUTH
    assert all(w.speaker == "S1" for w in aligned.words)  # only timings change
    assert report["provider"] == "energy-vad" and report["regions"] == 3 and report["words_shifted"] == 3
    assert report["edges_snapped"] == 6 and report["median_shift_ms"] == 50.0 and report["max_shift_ms"] == 55
    assert report["median_edge_error_before_ms"] > 30 and report["median_edge_error_after_ms"] <= 5
    after = align.measure(wav, aligned.words)
    assert after["measured"] == 6 and after["median_error_ms"] <= 5 and after["silent_words"] == 0


def test_interior_word_boundary_inside_one_speech_run_is_left_alone(tmp_path):
    """No transition inside a speech run -> honest limit: only the outer edges snap."""
    wav = _speech_wav(tmp_path / "speech.wav", bursts=[(300, 900)], total_ms=1200)
    words = [Word(text="one", start_ms=350, end_ms=600), Word(text="two", start_ms=600, end_ms=855)]
    aligned, report = align.align_transcript(wav, _transcript(words))
    assert [(w.start_ms, w.end_ms) for w in aligned.words] == [(300, 600), (600, 900)]
    assert report["edges_snapped"] == 2 and report["words_shifted"] == 2


def test_acoustic_forced_alignment_snaps_inner_word_edges(tmp_path):
    """R3.3: inner word edges inside one speech run snap to measured energy dips,
    not just pause-adjacent transitions."""
    sr = 16000
    total_ms = 1200
    n = sr * total_ms // 1000
    t = np.arange(n) / sr
    x = np.zeros(n, dtype=np.float64)
    # speech region 300-900 with a 15ms quiet dip at 585-600 (below MIN_GAP_MS, so merged)
    x[sr * 300 // 1000:sr * 585 // 1000] = 0.4 * np.sin(2 * np.pi * 440 * t[sr * 300 // 1000:sr * 585 // 1000])
    x[sr * 585 // 1000:sr * 600 // 1000] = 0.03 * np.sin(2 * np.pi * 440 * t[sr * 585 // 1000:sr * 600 // 1000])
    x[sr * 600 // 1000:sr * 900 // 1000] = 0.4 * np.sin(2 * np.pi * 440 * t[sr * 600 // 1000:sr * 900 // 1000])
    wav = tmp_path / "dip.wav"
    pcm = (x * 32767).astype(np.int16)
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())

    # one region 300-900, interior boundary at 600 marked by the dip
    assert align.speech_regions(wav) == [(300, 900)]
    words = [Word(text="one", start_ms=300, end_ms=620), Word(text="two", start_ms=620, end_ms=900)]
    before = align.measure(wav, words)
    assert before["silent_words"] == 0  # both words inside the region
    aligned, report = align.align_transcript(wav, _transcript(words))
    # interior boundary snapped from 620 to the dip (~590-600), within MAX_SHIFT_MS
    assert abs(aligned.words[0].end_ms - 600) <= 30, aligned.words
    assert abs(aligned.words[1].start_ms - 600) <= 30, aligned.words
    # both edges moved to the same dip (shared boundary)
    assert aligned.words[0].end_ms == aligned.words[1].start_ms
    assert report["edges_snapped"] >= 2  # at least the two interior edges
    after = align.measure(wav, aligned.words)
    assert after["median_error_ms"] <= 5  # boundary error now at the dip


def test_align_skips_placeholder_and_continuous_audio(tmp_path):
    wav = _speech_wav(tmp_path / "speech.wav")
    t = _transcript(_words(), placeholder=True)
    out, report = align.align_transcript(wav, t)
    assert out is t and report["provider"] == "none" and report["edges_snapped"] == 0
    # steady tone: no dynamic range -> no transitions, timings untouched
    sr, n = 16000, 16000
    tone = tmp_path / "tone.wav"
    with wave.open(str(tone), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((0.3 * np.sin(2 * np.pi * 440 * np.arange(n) / sr) * 32767).astype(np.int16).tobytes())
    assert align.speech_regions(tone) == []
    out, report = align.align_transcript(tone, _transcript([Word(text="hi", start_ms=250, end_ms=700)]))
    assert [(w.start_ms, w.end_ms) for w in out.words] == [(250, 700)] and report["provider"] == "energy-vad" and report["regions"] == 0


def test_stage_align_persists_report_caches_and_the_align_words_tool_wraps_it(tmp_path):
    p = Workspace(tmp_path / "ws").create("align")
    a = ingest.ingest_file(p, _speech_wav(tmp_path / "speech.wav"), "speech.wav", role="music")
    a, _ = stage_derive(p, a)
    atomic_write_json(p.analysis_path(f"transcript_{a.asset_id}.json"), _transcript(_words(), asset_id=a.asset_id).model_dump())
    report, cached = stage_align(p, a)
    assert not cached and report["edges_snapped"] == 6 and report["median_edge_error_after_ms"] <= 5
    assert [(w.start_ms, w.end_ms) for w in p.load_transcript(a.asset_id).words] == TRUTH
    assert read_json(p.analysis_path(f"align_{a.asset_id}.json"), {})["median_edge_error_before_ms"] > 30
    again, cached = stage_align(p, a)
    assert cached and again == report
    belt = ToolBelt("transcriber", get_registry().get("transcriber").manifest.tools, p)
    tool = belt.call("align_words", asset_id=a.asset_id)
    assert tool["cached"] and tool["edges_snapped"] == 6 and tool["median_edge_error_after_ms"] <= 5


def test_transcribe_tool_aligns_an_imported_sidecar_transcript(tmp_path):
    p = Workspace(tmp_path / "ws").create("tool")
    a = ingest.ingest_file(p, _speech_wav(tmp_path / "speech.wav"), "speech.wav", role="music")
    a, _ = stage_derive(p, a)
    sidecar = p.resolve(a.relative_path).with_suffix(".transcript.json")
    sidecar.write_text(json.dumps({"language": "en", "words": [w.model_dump() for w in _words()]}), encoding="utf-8")
    belt = ToolBelt("transcriber", get_registry().get("transcriber").manifest.tools, p)
    r = belt.call("transcribe", asset_id=a.asset_id, force_fallback=True)
    assert r["words"] == 3 and not r["placeholder"] and r["aligned_edges"] == 6 and r["cached"] is False
    assert [(w.start_ms, w.end_ms) for w in p.load_transcript(a.asset_id).words] == TRUTH
    assert read_json(p.analysis_path(f"align_{a.asset_id}.json"), {})["edges_snapped"] == 6
    again = belt.call("transcribe", asset_id=a.asset_id, force_fallback=True)
    assert again["cached"] is True and again["words"] == 3


class _Proj:
    def __init__(self, wav: Path):
        self.wav = wav
        self.transcript: Transcript | None = None

    def asset(self, aid):
        return SimpleNamespace(asset_id=aid, original_filename="speech.wav", audio_path="a.wav")

    def load_transcript(self, aid):
        return self.transcript

    def resolve(self, rel):
        return self.wav


def _gate(proj: _Proj, tr: Transcript | None, rules: dict):
    proj.transcript = tr
    return GATES["word_edges_aligned"](GateContext(project=proj, task={}, plan_before=None, plan_after=None,
                                                   output=AgentOutput(data={"assets": ["a"]}), rules=rules))


def test_gate_fails_on_unaligned_or_silent_words_and_passes_after_alignment(tmp_path):
    wav = _speech_wav(tmp_path / "speech.wav")
    rules = get_registry().get("transcriber").rules
    assert rules["max_edge_error_ms"] == 30
    manifest = get_registry().get("transcriber").manifest
    assert "align_words" in manifest.tools and "word_edges_aligned" in {g.name for g in manifest.gates}

    proj = _Proj(wav)
    res = _gate(proj, _transcript(_words()), rules)
    assert res.status == "failed" and "median 50.0 ms" in res.measured and res.threshold == "<= 30 ms median"
    aligned, _ = align.align_transcript(wav, _transcript(_words()))
    res = _gate(proj, aligned, rules)
    assert res.status == "passed" and "median 0.0 ms" in res.measured and "6 pause-adjacent" in res.measured
    res = _gate(proj, _transcript([Word(text="ghost", start_ms=700, end_ms=900)]), rules)
    assert res.status == "failed" and res.measured == "speech.wav: 1 word(s) in silence"
    assert _gate(proj, _transcript(_words(), placeholder=True), rules).status == "skipped"
    assert _gate(_Proj(tmp_path / "missing.wav"), aligned, rules).status == "skipped"


def test_link_events_to_words_matches_overlaps_and_adjacency():
    """Audio events link to words they overlap or sit immediately beside."""
    words = [Word(text="hello", start_ms=0, end_ms=500, prob=0.9),
             Word(text="world", start_ms=600, end_ms=1100, prob=0.9)]
    events = [
        {"type": "breath", "start_ms": 450, "end_ms": 550, "duration_ms": 100},   # overlaps both words
        {"type": "lip_smack", "start_ms": 1120, "end_ms": 1180, "duration_ms": 60},  # right after "world"
        {"type": "emphasis", "start_ms": 200, "end_ms": 400, "duration_ms": 200},  # inside "hello"
        {"type": "breath", "start_ms": 5000, "end_ms": 5200, "duration_ms": 200},  # no nearby word
    ]
    linked = link_events_to_words(events, words)
    assert linked[0]["word"] == "hello" and set(linked[0]["word_ids"]) == {0, 1}
    assert linked[1]["word"] == "world" and linked[1]["word_ids"] == [1]
    assert linked[2]["word"] == "hello" and set(linked[2]["word_ids"]) == {0, 1}
    assert linked[3]["word"] is None and linked[3]["word_ids"] == []


def test_link_events_to_words_empty_inputs():
    """Empty events or words return empty/unchanged results."""
    words = [Word(text="a", start_ms=0, end_ms=100, prob=0.9)]
    assert link_events_to_words([], []) == []
    linked = link_events_to_words([{"type": "breath", "start_ms": 0, "end_ms": 50, "duration_ms": 50}], words)
    assert linked[0]["word"] == "a"

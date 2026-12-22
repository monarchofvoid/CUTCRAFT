import numpy as np
from cutcraft.asr import faster_whisper_asr as fw
from cutcraft.core.schemas import Span


def test_speech_segments_from_silences():
    """Complement of silences within duration -> speech regions; sub-200ms fragments dropped."""
    sil = [Span(start_ms=500, end_ms=600), Span(start_ms=1000, end_ms=1100)]
    assert fw._speech_segments_from_silences(sil, 3000) == [(0, 500), (600, 1000), (1100, 3000)]
    # silence at start/end
    assert fw._speech_segments_from_silences([Span(start_ms=0, end_ms=300)], 1000) == [(300, 1000)]
    assert fw._speech_segments_from_silences([Span(start_ms=700, end_ms=1000)], 1000) == [(0, 700)]
    # all silence -> no segments
    assert fw._speech_segments_from_silences([Span(start_ms=0, end_ms=1000)], 1000) == []


def test_vad_gated_asr_transcribes_only_speech_regions(env, monkeypatch):
    """R3.3: with silences, ASR transcribes only speech regions with offset-corrected timestamps."""
    calls = []

    class Seg:
        words = [type("W", (), {"word": " hello", "start": 0.1, "end": 0.5, "probability": 0.9})()]

    class FakeModel:
        def transcribe(self, audio, **kw):
            calls.append((int(len(audio) / 16000 * 1000), kw.get("vad_filter")))
            return iter([Seg()]), type("I", (), {"language": "en"})()

    asr = fw.FasterWhisperASR(env["settings"])
    asr._model = FakeModel()
    wav = env["project"].resolve(env["asset"].audio_path)
    # 3000ms file with silence 500-600 and 1000-1100 -> 3 speech segments
    t = asr.transcribe(wav, "a1", silences=[Span(start_ms=500, end_ms=600), Span(start_ms=1000, end_ms=1100)], duration_ms=3000)
    # 3 segments transcribed, segment lengths match speech regions
    assert len(calls) == 3, calls
    assert [c[0] for c in calls] == [500, 400, 1900], calls  # segment lengths: 0-500, 600-1000, 1100-3000
    assert all(c[1] is True for c in calls)  # VAD filter still on per segment
    # words from all 3 segments, timestamps shifted by segment start
    assert len(t.words) == 3
    assert [w.start_ms for w in t.words] == [100, 700, 1200]  # 100ms + segment offset
    assert t.language == "en"


def test_vad_gated_asr_no_silences_uses_whole_file(env, monkeypatch):
    """Without silences, ASR transcribes the whole file (existing behavior preserved)."""
    seen = {}

    class Seg:
        words = [type("W", (), {"word": " hello", "start": 0.1, "end": 0.5, "probability": 0.9})()]

    class FakeModel:
        def transcribe(self, audio, **kw):
            seen["audio"] = audio
            return iter([Seg()]), type("I", (), {"language": "en"})()

    asr = fw.FasterWhisperASR(env["settings"])
    asr._model = FakeModel()
    wav = env["project"].resolve(env["asset"].audio_path)
    t = asr.transcribe(wav, "a1")
    assert isinstance(seen["audio"], np.ndarray) and seen["audio"].dtype == np.float32
    assert t.words[0].text == "hello" and t.words[0].start_ms == 100 and t.language == "en"

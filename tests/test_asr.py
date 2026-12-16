import numpy as np
from cutcraft.asr import faster_whisper_asr as fw


def test_whisper_receives_samples_not_a_path(env, monkeypatch):
    """Regression: passing a path made faster-whisper call av.open(metadata_errors=...), which crashes on older PyAV."""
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
    assert isinstance(seen["audio"], np.ndarray) and seen["audio"].dtype == np.float32 and seen["audio"].size > 16000
    assert t.words[0].text == "hello" and t.words[0].start_ms == 100 and t.language == "en"

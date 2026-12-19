"""faster-whisper (MIT) with word timestamps + its built-in Silero VAD filter. Model weights are licensed separately (plan s.15)."""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel  # raises ImportError when not installed -> caller falls back

from ..config import Settings
from ..core.schemas import Span, Transcript, Word


def load_wav_16k(path: Path) -> np.ndarray:
    """Read our own 16 kHz mono PCM wav straight into float32. Bypasses faster-whisper's PyAV decoder, whose
    `av.open(metadata_errors=...)` call crashes on older `av` versions (and removes one dependency from the hot path)."""
    with wave.open(str(path), "rb") as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError("expected 16 kHz mono 16-bit wav")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def _cuda_count() -> int:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count()
    except Exception:
        return 0


class FasterWhisperASR:
    def __init__(self, s: Settings):
        gpu = s.whisper_device in ("auto", "cuda") and _cuda_count() > 0
        self.device = "cuda" if gpu else "cpu"
        self.compute = "float16" if gpu else "int8"
        self.model_name = s.whisper_model or ("large-v3" if gpu else "small")
        self.name = f"faster-whisper:{self.model_name}:{self.device}"
        self._s = s
        self._model: WhisperModel | None = None

    def _load(self) -> WhisperModel:
        if self._model is None:
            kw = {"device_index": self._s.whisper_gpu_index} if self.device == "cuda" else {"cpu_threads": 4}
            self._model = WhisperModel(self.model_name, device=self.device, compute_type=self.compute, **kw)
        return self._model

    def transcribe(self, audio: Path, asset_id: str, language: str | None = None, *, silences=None, duration_ms: int = 0, sidecar_for=None, vocabulary: list[str] | None = None) -> Transcript:
        hint = {"hotwords": ", ".join(vocabulary)} if vocabulary else {}
        segments, info = self._load().transcribe(load_wav_16k(audio), language=language, word_timestamps=True, vad_filter=True, vad_parameters={"min_silence_duration_ms": 300},
                                                 beam_size=5, condition_on_previous_text=False, **hint)
        words: list[Word] = []
        for seg in segments:
            for w in seg.words or []:
                t = w.word.strip()
                if t:
                    words.append(Word(text=t, start_ms=int(w.start * 1000), end_ms=max(int(w.end * 1000), int(w.start * 1000) + 20), prob=round(float(w.probability), 3)))
        return Transcript(asset_id=asset_id, language=info.language or "und", model=self.name, words=words)

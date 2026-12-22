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


def _speech_segments_from_silences(silences: list[Span], duration_ms: int) -> list[tuple[int, int]]:
    """Complement of silences within [0, duration_ms] -> speech regions to transcribe (VAD-gated ASR)."""
    sil = sorted((max(0, s.start_ms), min(duration_ms, s.end_ms)) for s in silences if s.end_ms > s.start_ms)
    segments: list[tuple[int, int]] = []
    cur = 0
    for start, end in sil:
        if start > cur:
            segments.append((cur, start))
        cur = max(cur, end)
    if cur < duration_ms:
        segments.append((cur, duration_ms))
    return [(a, b) for a, b in segments if b - a >= 200]  # drop sub-200 ms fragments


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

    def _transcribe_segment(self, samples: np.ndarray, language: str | None, hint: dict, offset_ms: int) -> tuple[list[Word], str | None]:
        """Transcribe one audio segment and return (word timestamps shifted by offset_ms, detected language)."""
        segments, info = self._load().transcribe(samples, language=language, word_timestamps=True,
                                                  vad_filter=True, vad_parameters={"min_silence_duration_ms": 300},
                                                  beam_size=5, condition_on_previous_text=False, **hint)
        words: list[Word] = []
        for seg in segments:
            for w in seg.words or []:
                t = w.word.strip()
                if t:
                    words.append(Word(text=t, start_ms=offset_ms + int(w.start * 1000),
                                      end_ms=offset_ms + max(int(w.end * 1000), int(w.start * 1000) + 20),
                                      prob=round(float(w.probability), 3)))
        return words, info.language or None

    def transcribe(self, audio: Path, asset_id: str, language: str | None = None, *, silences=None, duration_ms: int = 0, sidecar_for=None, vocabulary: list[str] | None = None) -> Transcript:
        hint = {"hotwords": ", ".join(vocabulary)} if vocabulary else {}
        samples = load_wav_16k(audio)
        sr = 16000
        total_ms = duration_ms or int(len(samples) / sr * 1000)
        if silences:
            # VAD-gated ASR: transcribe only measured speech regions, skip silence.
            segs = _speech_segments_from_silences(silences, total_ms)
            words: list[Word] = []
            detected: str | None = None
            for start_ms, end_ms in segs:
                s = int(start_ms / 1000 * sr)
                e = int(end_ms / 1000 * sr)
                seg_words, lang = self._transcribe_segment(samples[s:e], language, hint, start_ms)
                words.extend(seg_words)
                if lang and not detected:
                    detected = lang
            return Transcript(asset_id=asset_id, language=detected or language or "und", model=self.name, words=words)
        # Whole-file transcription (no silences available).
        segments, info = self._load().transcribe(samples, language=language, word_timestamps=True,
                                                  vad_filter=True, vad_parameters={"min_silence_duration_ms": 300},
                                                  beam_size=5, condition_on_previous_text=False, **hint)
        words: list[Word] = []
        for seg in segments:
            for w in seg.words or []:
                t = w.word.strip()
                if t:
                    words.append(Word(text=t, start_ms=int(w.start * 1000), end_ms=max(int(w.end * 1000), int(w.start * 1000) + 20), prob=round(float(w.probability), 3)))
        return Transcript(asset_id=asset_id, language=info.language or "und", model=self.name, words=words)

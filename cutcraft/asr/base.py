"""ASR provider interface + auto-selection. Local PC -> faster-whisper on CPU; Kaggle T4 -> faster-whisper on CUDA."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..config import Settings, get_settings
from ..core.schemas import Span, Transcript


class ASRProvider(Protocol):
    name: str

    def transcribe(self, audio: Path, asset_id: str, language: str | None = None, *, silences: list[Span] | None = None, duration_ms: int = 0, sidecar_for: Path | None = None, vocabulary: list[str] | None = None) -> Transcript: ...


MAX_WORD_MS = 3000  # same limit as the transcriber's word_timing_sane gate


def repair_word_timings(t: Transcript, silences: list[Span]) -> int:
    """Whisper can stretch a word's end across a pause (e.g. 4.2 s for one syllable). End such a word where
    the silence starts so cuts and captions see real speech timing. Returns how many words were fixed."""
    if t.is_placeholder or not silences:
        return 0
    starts = sorted(s.start_ms for s in silences)
    fixed = 0
    for w in t.words:
        if w.end_ms - w.start_ms <= MAX_WORD_MS:
            continue
        cut = next((s for s in starts if w.start_ms + 120 <= s < w.end_ms), None)
        if cut is not None:
            w.end_ms = cut
            fixed += 1
    return fixed
def get_asr(settings: Settings | None = None) -> ASRProvider:
    s = settings or get_settings()
    from .mock import SidecarASR

    if s.asr_provider == "mock":
        return SidecarASR()
    try:
        from .faster_whisper_asr import FasterWhisperASR

        return FasterWhisperASR(s)
    except ImportError:
        if s.asr_provider == "faster_whisper":
            raise
        return SidecarASR()

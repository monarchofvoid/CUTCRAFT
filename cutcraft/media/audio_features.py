"""Stage 2 - measured audio signals: silences (FFmpeg silencedetect) and a 100 ms RMS energy track (numpy)."""
from __future__ import annotations

import re
import wave
from pathlib import Path

import numpy as np

from ..core.schemas import Span
from .ffmpeg import ffmpeg


def load_mono(wav: Path) -> tuple[np.ndarray, int]:
    """Decoded mono float samples (16 kHz WAV from the derive stage) and the sample rate."""
    with wave.open(str(wav), "rb") as w:
        sr, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
        data = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    return data, sr


def detect_silences(wav: Path, noise_db: float = -32.0, min_s: float = 0.3) -> list[Span]:
    r = ffmpeg(["-i", str(wav), "-af", f"silencedetect=noise={noise_db}dB:d={min_s}", "-f", "null", "-"])
    starts = [float(x) for x in re.findall(r"silence_start: (-?[0-9.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", r.stderr)]
    spans = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else None
        if e is not None:
            spans.append(Span(start_ms=max(0, int(s * 1000)), end_ms=int(e * 1000)))
    return spans


def rms_track(wav: Path, hop_ms: int = 100) -> list[float]:
    """dBFS per hop (clamped to -80). Real signal for energy/emphasis scoring."""
    data, sr = load_mono(wav)
    hop = max(1, int(sr * hop_ms / 1000))
    n = data.size // hop
    if n == 0:
        return []
    frames = data[: n * hop].reshape(n, hop)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    return [round(float(max(-80.0, 20 * np.log10(r))), 1) for r in rms]

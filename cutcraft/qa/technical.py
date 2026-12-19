"""Objective audio measurement for QA and for the Mixer's measure-then-correct loop (EBU R128 via FFmpeg ebur128)."""
from __future__ import annotations

from pathlib import Path

from ..media.loudness import measure


def measure_audio(path: Path) -> dict:
    """-> {'lufs': float|None, 'true_peak': float|None, 'lra': float|None}. Integrated loudness over the whole file."""
    return measure(path)

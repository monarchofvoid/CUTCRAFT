"""Objective audio measurement for QA and for the Mixer's measure-then-correct loop (EBU R128 via FFmpeg ebur128)."""
from __future__ import annotations

import re
from pathlib import Path

from ..media.ffmpeg import ffmpeg


def measure_audio(path: Path) -> dict:
    """-> {'lufs': float|None, 'true_peak': float|None, 'lra': float|None}. Integrated loudness over the whole file."""
    r = ffmpeg(["-i", str(path), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"])
    s = r.stderr
    tail = s[s.rfind("Summary:"):] if "Summary:" in s else s
    lufs = re.findall(r"\bI:\s+(-?[0-9.]+)\s+LUFS", tail)
    peak = re.findall(r"\bPeak:\s+(-?[0-9.]+)\s+dBFS", tail)
    lra = re.findall(r"\bLRA:\s+(-?[0-9.]+)\s+LU\b", tail)
    f = lambda x: float(x[-1]) if x else None  # noqa: E731
    return {"lufs": f(lufs), "true_peak": f(peak), "lra": f(lra)}

"""Measured loudness via FFmpeg EBU R128 (`ebur128=peak=true`): integrated LUFS, true peak, loudness range.

The single measurement implementation shared by the long-running `loudness_measure` tool, the audio analyst and QA's
technical check. It measures, never normalises. Silent audio has an integrated floor around -70 LUFS and no true peak.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .ffmpeg import ffmpeg


def measure(path: Path) -> dict:
    """-> {'lufs': float|None, 'true_peak': float|None, 'lra': float|None} over the whole file."""
    r = ffmpeg(["-i", str(path), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"])
    s = r.stderr
    tail = s[s.rfind("Summary:"):] if "Summary:" in s else s
    lufs = re.findall(r"\bI:\s+(-?[0-9.]+)\s+LUFS", tail)
    peak = re.findall(r"\bPeak:\s+(-?[0-9.]+)\s+dBFS", tail)
    lra = re.findall(r"\bLRA:\s+(-?[0-9.]+)\s+LU\b", tail)
    f = lambda x: float(x[-1]) if x else None  # noqa: E731
    return {"lufs": f(lufs), "true_peak": f(peak), "lra": f(lra)}


LOUDNORM_KEYS = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")


def parse_loudnorm_json(stderr: str) -> dict | None:
    """Parse the JSON loudnorm prints in `print_format=json` (first-pass measurement). None if absent/unreadable."""
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr)
    if not m:
        return None
    try:
        raw = json.loads(m.group(0))
        return {k: float(raw[k]) for k in LOUDNORM_KEYS}
    except (ValueError, KeyError, TypeError):
        return None

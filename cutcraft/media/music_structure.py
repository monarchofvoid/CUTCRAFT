"""Music sections and downbeats from the beat grid plus the level envelope - numpy only.

Downbeats: each beat is scored by the energy jump around it, meters 2/3/4 are tried, and the phase with the
strongest accent contrast wins (meter 0 when no phase stands out). Sections: boundaries where the 1 s mean level
before and after a point differ by >= 4 dB, spaced at least 4 s apart; the first section is the intro, the loudest
the drop, anything after the drop the outro and the rest verses. This reads level and accents only, not musical
content: a quiet verse or a loud intro will be labelled wrong.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from ..core.schemas import BeatGrid, MusicSection
from .audio_features import load_mono

HOP_MS = 10
BOUNDARY_WIN_MS = 1000
SECTION_DB = 4.0
MIN_SECTION_MS = 4000
MIN_METER_ACCENT = 0.08  # accent-vs-weak level-jump contrast; below this no meter is claimed
SECTION_KINDS = ("intro", "verse", "drop", "outro")


def _levels(wav: Path) -> np.ndarray:
    data, sr = load_mono(wav)
    hop = max(1, int(sr * HOP_MS / 1000))
    n = data.size // hop
    if n < 1:
        return np.zeros(0, np.float32)
    rms = np.sqrt(np.mean(data[: n * hop].reshape(n, hop) ** 2, axis=1) + 1e-12)
    return np.maximum(20.0 * np.log10(rms), -80.0)


def _strengths(level: np.ndarray, beats_ms: list[int]) -> np.ndarray:
    """Level jump at each beat: peak around the beat minus the mean level 100-40 ms before it."""
    out = []
    for b in beats_ms:
        i = b // HOP_MS
        peak = float(level[max(0, i - 2): min(len(level), i + 3)].max()) if level.size else -80.0
        before = float(level[max(0, i - 10): max(1, i - 4)].mean()) if i >= 5 else -80.0
        out.append(max(0.0, peak - before))
    return np.array(out)


def _meter(strengths: np.ndarray) -> tuple[int, list[int]]:
    """(beats per bar, downbeat indices) from the accent contrast of each candidate phase."""
    n = len(strengths)
    if n < 8 or float(strengths.mean()) <= 0:
        return 0, []
    best = (0.0, 0, 0)
    for m in (2, 3, 4):
        if n < 2 * m:
            continue
        for p in range(m):
            idx = np.arange(p, n, m)
            rest = np.setdiff1d(np.arange(n), idx)
            if rest.size == 0:
                continue
            contrast = float((strengths[idx].mean() - strengths[rest].mean()) / (strengths.mean() + 1e-9))
            if contrast > best[0]:
                best = (contrast, m, p)
    contrast, m, p = best
    if contrast < MIN_METER_ACCENT:
        return 0, []
    return m, list(range(p, n, m))


def _power(a: np.ndarray, b: int, c: np.ndarray) -> float:
    return float((c[b] - c[a]) / max(1, b - a))


def _db(p: float) -> float:
    return 10.0 * float(np.log10(max(p, 1e-12)))


def _boundaries(power: np.ndarray, duration_ms: int) -> list[int]:
    """Frames where the 1 s mean level before and after differ by >= SECTION_DB, kept MIN_SECTION_MS apart."""
    win = BOUNDARY_WIN_MS // HOP_MS
    if len(power) < 3 * win or duration_ms < 2 * MIN_SECTION_MS:
        return []
    c = np.concatenate([[0.0], np.cumsum(power, dtype=np.float64)])
    cand = []
    for i in range(win, len(power) - win + 1, 5):
        if MIN_SECTION_MS <= i * HOP_MS <= duration_ms - MIN_SECTION_MS:
            d = abs(_db(_power(i, i + win, c)) - _db(_power(i - win, i, c)))
            if d >= SECTION_DB:
                cand.append((d, i))
    cand.sort(reverse=True)
    gap = MIN_SECTION_MS // HOP_MS
    picked: list[int] = []
    for _d, i in cand:
        if all(abs(i - j) >= gap for j in picked):
            picked.append(i)
    return sorted(i * HOP_MS for i in picked)


def _sections(power: np.ndarray, duration_ms: int) -> list[MusicSection]:
    edges = [0] + _boundaries(power, duration_ms) + [duration_ms]
    c = np.concatenate([[0.0], np.cumsum(power, dtype=np.float64)])
    secs = []
    for s, e in zip(edges, edges[1:]):
        a, b = s // HOP_MS, min(len(power), e // HOP_MS)
        db = _db(_power(a, b, c)) if b > a else -80.0
        secs.append(MusicSection(kind="verse", start_ms=s, end_ms=e, mean_db=round(db, 1)))
    loud = max(range(len(secs)), key=lambda i: secs[i].mean_db)
    for i, sec in enumerate(secs):
        sec.kind = "intro" if i == 0 else "drop" if i == loud else "outro" if i > loud else "verse"
    return secs


def annotate(wav: Path, grid: BeatGrid, duration_ms: int = 0) -> BeatGrid:
    """BeatGrid plus meter, downbeats and sections; unchanged when the grid has no pulse."""
    if not grid.beats_ms:
        return grid
    level = _levels(wav)
    if level.size == 0:
        return grid
    total = duration_ms or int(level.size * HOP_MS)
    meter, down = _meter(_strengths(level, grid.beats_ms))
    return grid.model_copy(update={"meter": meter, "downbeats_ms": [grid.beats_ms[i] for i in down],
                                   "sections": _sections(10.0 ** (level / 10.0), total)})

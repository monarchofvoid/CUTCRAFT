"""Beat grid for music: spectral-flux onsets, autocorrelation tempo, DP beat tracking - numpy only.

Known limit: on swung or odd-meter material the tracker can still choose a subdivision or a half-tempo pulse;
the beats it reports always land on measured onsets, so beat-synced edits stay aligned.
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

from ..core.schemas import BeatGrid

HOP_MS = 10
WIN = 512  # 32 ms at 16 kHz: short enough that beat times stay well inside the 40 ms budget
MIN_BPM, MAX_BPM = 40.0, 220.0
MIN_ONSET = 0.15  # raw log-energy jump; below this the track has no usable pulse (e.g. a steady tone)
SNAP_FRAMES = 4  # +-40 ms around the tracked frame


def _load(wav: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(wav), "rb") as w:
        sr, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
        data = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    return data, sr


def _energy_onset(data: np.ndarray, sr: int) -> np.ndarray:
    """Positive log-energy jumps per 10 ms frame. Used to reject material with no pulse and to snap beat times."""
    hop = max(1, int(sr * HOP_MS / 1000))
    n = len(data) // hop
    if n < 2:
        return np.zeros(0)
    e = np.sqrt(np.mean(data[: n * hop].reshape(n, hop) ** 2, axis=1) + 1e-12)
    return np.maximum(0.0, np.log(e[1:] + 1e-6) - np.log(e[:-1] + 1e-6))


def _spectral_onset(data: np.ndarray, sr: int) -> np.ndarray:
    """Normalised spectral flux with the slow loudness envelope removed."""
    hop = max(1, int(sr * HOP_MS / 1000))
    if data.size < WIN:
        return np.zeros(0)
    frames = np.lib.stride_tricks.sliding_window_view(data, WIN)[::hop]
    win = np.hanning(WIN).astype(np.float32)
    spec = np.empty((len(frames), WIN // 2 + 1), np.float32)
    for i in range(0, len(frames), 1024):
        spec[i : i + 1024] = np.abs(np.fft.rfft(frames[i : i + 1024] * win, axis=1))
    flux = np.maximum(0.0, np.diff(np.log1p(10.0 * spec), axis=0)).sum(axis=1)
    local = np.convolve(flux, np.ones(100) / 100, mode="same")  # 1 s
    flux = np.maximum(0.0, flux - local)
    m = float(flux.max()) if flux.size else 0.0
    return flux / m if m > 0 else flux


def _acf(x: np.ndarray) -> np.ndarray:
    x = x - x.mean()
    n = len(x)
    size = 1 << (2 * n - 1).bit_length()
    f = np.fft.rfft(x, size)
    return np.fft.irfft(f * np.conj(f), size)[:n]


def _tempo(flux: np.ndarray) -> tuple[float, float, float]:
    """(period in frames, confidence, bpm). Fractional lags keep 375 ms (160 BPM) from collapsing to its octave."""
    ac = _acf(flux)
    if ac[0] <= 0 or len(flux) < 10:
        return 0.0, 0.0, 0.0
    lo, hi = 60000 / (MAX_BPM * HOP_MS), min(60000 / (MIN_BPM * HOP_MS), len(ac) - 1)
    lags = np.arange(lo, hi, 0.25)
    acs = np.interp(lags, np.arange(len(ac)), ac)
    bpm = 60000 / (lags * HOP_MS)
    score = acs * np.exp(-0.5 * (np.log2(bpm / 120.0) / 1.1) ** 2)
    i = int(np.argmax(score))
    return float(lags[i]), float(acs[i] / ac[0]), float(bpm[i])


def _snap(t: int, onset: np.ndarray) -> int:
    """Move a tracked frame to the strongest nearby energy onset (removes the spectral window's early bias)."""
    lo, hi = max(0, t - SNAP_FRAMES), min(len(onset), t + SNAP_FRAMES + 1)
    return lo + int(np.argmax(onset[lo:hi]))


def _track(flux: np.ndarray, period: float) -> list[int]:
    """Dynamic programming beat sequence (Ellis): onset support minus a log-ratio tempo penalty."""
    n, p = len(flux), max(2.0, period)
    lo, hi = max(1, int(round(p * 0.5))), max(2, int(round(p * 2.0)))
    cum = flux.astype(np.float64).copy()
    back = np.full(n, -1, dtype=np.int64)
    for t in range(n):
        b = t - lo
        if b < 0:
            continue
        prev = np.arange(max(0, t - hi), b + 1)
        vals = cum[prev] - 100.0 * np.log((t - prev) / p) ** 2
        i = int(np.argmax(vals))
        if vals[i] > 0:  # continue a chain only when it beats starting a new one here
            cum[t] += vals[i]
            back[t] = int(prev[i])
    last = min(int(round(p)), n)
    end = int(np.argmax(cum[-last:]) + n - last)
    beats, t = [], end
    while t >= 0:
        beats.append(t)
        t = int(back[t])
    return beats[::-1]


def _double_if_subdivided(flux: np.ndarray, beats: list[int], period: float) -> tuple[list[int], float]:
    """A pulse that is present on every midpoint means the tracker locked to half tempo (e.g. 160 BPM -> 80)."""
    if len(beats) < 4:
        return beats, period
    mid = np.round((np.array(beats[:-1]) + np.array(beats[1:])) / 2).astype(int)
    strength = float(np.median(flux[beats]))
    if strength <= 0 or np.mean(flux[mid] >= 0.5 * strength) < 0.7:
        return beats, period
    return _track(flux, period / 2.0), period / 2.0


def detect_beats(wav: Path, asset_id: str, duration_ms: int = 0) -> BeatGrid:
    data, sr = _load(wav)
    flux, onset = _spectral_onset(data, sr), _energy_onset(data, sr)
    if flux.size < 100 or onset.size < 100 or float(onset.max()) < MIN_ONSET:
        return BeatGrid(asset_id=asset_id, provider="none")
    period, conf, _ = _tempo(flux)
    if period <= 0 or conf < 0.05:
        return BeatGrid(asset_id=asset_id, provider="none", confidence=round(conf, 3))
    tracked, period = _double_if_subdivided(flux, _track(flux, period), period)
    frames = [_snap(t, onset) for t in tracked]
    strength = np.array([onset[f] for f in frames]) if frames else np.zeros(0)
    positive = strength[strength > 0]
    floor = 0.08 * float(np.median(positive)) if positive.size else float("inf")
    beats = sorted({(f + 1) * HOP_MS for f, s in zip(frames, strength) if s >= floor})
    if duration_ms:
        beats = [b for b in beats if b <= duration_ms]
    bpm = round(60000 / float(np.median(np.diff(beats))), 1) if len(beats) > 1 else 0.0
    return BeatGrid(asset_id=asset_id, bpm=bpm, beats_ms=beats, provider="onset_dp", confidence=round(conf, 3))


def nearest_beat(beats_ms: list[int], t_ms: int) -> tuple[int, int]:
    """(closest beat, t - beat) in milliseconds; (0, 0) when there is no grid."""
    if not beats_ms:
        return 0, 0
    b = min(beats_ms, key=lambda x: abs(x - t_ms))
    return b, t_ms - b


def grid_problem(g: BeatGrid, duration_ms: int, rules: dict) -> str | None:
    """Why this grid cannot be trusted (None = valid). Used by the audio analyst's beat_grid_valid gate."""
    b = g.beats_ms
    if len(b) < 4:
        return f"{len(b)} beat(s): too few to trust"
    if b[-1] > duration_ms + 50:
        return f"last beat {b[-1]} ms is past the source ({duration_ms} ms)"
    if any(y <= x for x, y in zip(b, b[1:])):
        return "beats are not strictly increasing"
    if not rules["bpm_min"] <= g.bpm <= rules["bpm_max"]:
        return f"{g.bpm:.1f} BPM outside {rules['bpm_min']}-{rules['bpm_max']}"
    gaps = np.diff(b)
    med = float(np.median(gaps))
    if min(gaps) < med * 0.5 or max(gaps) > med * 2.0:
        return "irregular beat spacing"
    return None

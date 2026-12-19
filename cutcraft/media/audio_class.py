"""Speech/music/noise/silence classification on 1-second windows (spectral + envelope features, numpy only).

Heuristic classifier, not a trained model: spectral flatness separates broadband noise, envelope modulation and
spectral flux separate syllable-rate speech from steady music, and periodicity leans steady harmonic audio toward
music. Labels are signals, not truth; synthetic golden clips are in tests/test_audio_class.py and accuracy on real
labelled clips is still unmeasured (v0.5 plan section 4).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from .audio_features import load_mono

WINDOW_MS = 1000
FRAME = 1024  # 64 ms at 16 kHz
HOP = 256     # 16 ms
NFFT = 2048
SILENCE_DB = -50.0
CLASSES = ("speech", "music", "noise")
LABELS = (*CLASSES, "silence")
PROVIDER = "spectral"


def empty_report(duration_ms: int = 0) -> dict:
    return {"provider": "none", "window_ms": WINDOW_MS, "hop_ms": WINDOW_MS, "duration_ms": duration_ms, "windows": [],
            "segments": [], "shares": {k: 0.0 for k in LABELS}, "mean_confidence": 0.0}


def _features(x: np.ndarray, sr: int) -> dict:
    if x.size == 0:
        x = np.zeros(FRAME, dtype=np.float32)
    rms_all = float(np.sqrt(np.mean(x * x) + 1e-12))
    rms_db = max(-80.0, 20 * np.log10(rms_all))
    if rms_db < SILENCE_DB:
        return {"rms_db": round(rms_db, 1), "silent": True}
    if x.size < FRAME:
        x = np.pad(x, (0, FRAME - x.size))
    frames = np.lib.stride_tricks.sliding_window_view(x, FRAME)[::HOP]
    win = np.hanning(FRAME).astype(np.float32)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    spec = np.abs(np.fft.rfft(frames * win, axis=1)) ** 2
    ps = spec[:, 1:] + 1e-12
    flat = float(np.mean(np.exp(np.mean(np.log(ps), axis=1)) / np.mean(ps, axis=1)))
    nfft = max(NFFT, 1 << (2 * FRAME - 1).bit_length())
    ac = np.fft.irfft(np.abs(np.fft.rfft(frames, n=nfft, axis=1)) ** 2, n=nfft, axis=1)
    lag_lo, lag_hi = max(1, int(sr / 400)), min(int(sr / 80), max(1, ac.shape[1] - 1))
    period = (float(np.mean(np.clip(np.max(ac[:, lag_lo:lag_hi + 1] / (ac[:, :1] + 1e-12), axis=1), 0.0, 1.0)))
              if lag_lo < lag_hi else 0.0)
    mag = np.abs(np.fft.rfft(frames * win, axis=1))
    band_count = 32
    width = max(1, (mag.shape[1] - 1) // band_count)
    bands = mag[:, 1:1 + band_count * width].reshape(len(frames), band_count, width).mean(axis=2)
    bands = bands / (bands.sum(axis=1, keepdims=True) + 1e-12)
    flux = float(np.mean(np.abs(np.diff(bands, axis=0)).sum(axis=1) / 2)) if len(bands) > 1 else 0.0
    env = rms - np.mean(rms)
    mod = 0.0
    if env.size > 4 and np.std(env) > 1e-6:
        e = np.abs(np.fft.rfft(env * np.hanning(env.size)))
        f = np.fft.rfftfreq(env.size, d=HOP / sr)
        mod = float(np.sum(e[(f >= 2.5) & (f <= 8)] ** 2) / (np.sum(e[f > 0] ** 2) + 1e-12))
    return {"rms_db": round(rms_db, 1), "flatness": round(flat, 3), "periodicity": round(period, 3),
            "flux": round(flux, 3), "modulation": round(mod, 3), "silent": False}


def scores(f: dict) -> tuple[dict, str, float]:
    """Class probabilities, chosen label and its confidence from one window's measured features."""
    if f["silent"]:
        return {k: 0.0 for k in CLASSES}, "silence", 1.0
    flat_n = min(1.0, f["flatness"] / 0.5)
    flux_n = min(1.0, f["flux"] / 0.16)
    mod_n = min(1.0, max(0.0, (f["modulation"] - 0.15) / 0.55))
    per_n = min(1.0, f["periodicity"] / 0.6)
    gate = 1.0 - 0.8 * flat_n
    raw = {
        "noise": 0.1 + 2.0 * flat_n,
        "speech": max(0.0, (0.05 + 0.55 * mod_n + 0.55 * flux_n) * gate),
        "music": max(0.0, (0.05 + 0.55 * (1 - mod_n) + 0.55 * (1 - flux_n) + 0.25 * per_n) * gate),
    }
    total = sum(raw.values()) or 1.0
    norm = {k: raw[k] / total for k in CLASSES}
    out = {k: round(norm[k], 3) for k in CLASSES}
    top = max(CLASSES, key=lambda k: out[k])
    out[top] = round(1.0 - sum(out[k] for k in CLASSES if k != top), 3)
    return out, top, out[top]


def classify_window(x: np.ndarray, sr: int) -> dict:
    f = _features(x, sr)
    sc, label, conf = scores(f)
    return {"label": label, "confidence": conf, **sc, "rms_db": f["rms_db"]}


def classify_windows(wav: Path, duration_ms: int = 0) -> dict:
    """Classify each non-overlapping WINDOW_MS slice of wav; persistable report with windows, segments and shares."""
    data, sr = load_mono(wav)
    sample_ms = int(round(data.size * 1000 / sr)) if sr else 0
    total_ms = int(duration_ms) if duration_ms > 0 else sample_ms
    if total_ms <= 0:
        return empty_report(max(0, total_ms))
    windows: list[dict] = []
    for start_ms in range(0, total_ms, WINDOW_MS):
        end_ms = min(total_ms, start_ms + WINDOW_MS)
        a, b = int(start_ms * sr / 1000), min(data.size, int(end_ms * sr / 1000))
        w = classify_window(data[a:b], sr)
        windows.append({"start_ms": start_ms, "end_ms": end_ms, **w})
    segments: list[dict] = []
    for w in windows:
        if segments and segments[-1]["label"] == w["label"] and segments[-1]["end_ms"] == w["start_ms"]:
            segments[-1]["end_ms"] = w["end_ms"]
        else:
            segments.append({"start_ms": w["start_ms"], "end_ms": w["end_ms"], "label": w["label"]})
    total = sum(w["end_ms"] - w["start_ms"] for w in windows) or 1
    raw = {k: sum(w["end_ms"] - w["start_ms"] for w in windows if w["label"] == k) / total for k in LABELS}
    shares = {k: round(raw[k], 3) for k in LABELS}
    dominant = max(LABELS, key=lambda k: raw[k])
    shares[dominant] = round(1.0 - sum(shares[k] for k in LABELS if k != dominant), 3)
    return {"provider": PROVIDER, "window_ms": WINDOW_MS, "hop_ms": WINDOW_MS, "duration_ms": total_ms, "windows": windows,
            "segments": segments, "shares": shares,
            "mean_confidence": round(float(np.mean([w["confidence"] for w in windows])), 3)}

"""Per-shot saliency for non-face subjects (plan section 4 visual_analyst).

numpy only: spectral-residual saliency (log-amplitude minus its local average) on sampled grey frames, averaged over
a shot. The salient region's weighted centre, area share and contrast strength are signals for non-face subjects, not
truth. Flat frames have no salient subject: they report the frame centre with zero strength and zero area.
"""
from __future__ import annotations

import numpy as np

MIN_STD = 1.0  # luma std on 0..255: a flat frame has no subject to find
MIN_THRESHOLD = 0.25


def _box_blur(a: np.ndarray, r: int) -> np.ndarray:
    k = 2 * r + 1
    p = np.pad(a, r, mode="edge")
    c = np.cumsum(np.cumsum(p, axis=0), axis=1)
    c = np.pad(c, ((1, 0), (1, 0)))
    h, w = a.shape
    return (c[k:k + h, k:k + w] - c[:h, k:k + w] - c[k:k + h, :w] + c[:h, :w]) / (k * k)


def saliency_map(frame: np.ndarray) -> np.ndarray | None:
    """Normalised spectral-residual saliency map 0..1, or None for a flat frame."""
    f = frame.astype(np.float32)
    if float(f.std()) < MIN_STD:
        return None
    spec = np.fft.fft2(f)
    amp, phase = np.abs(spec), np.angle(spec)
    logamp = np.log(amp + 1e-6)
    residual = logamp - _box_blur(logamp, 3)
    sal = np.abs(np.fft.ifft2(np.exp(residual + 1j * phase))) ** 2
    sal = _box_blur(sal, 5)
    peak = float(sal.max())
    return sal / peak if peak > 1e-12 else None


def shot_saliency(frames: np.ndarray) -> dict:
    """Salient centre (normalised 0..1), strength, area share for one shot's grey frames."""
    maps = [m for m in (saliency_map(f) for f in frames) if m is not None]
    if not maps:
        return {"salient_x": 0.5, "salient_y": 0.5, "saliency_strength": 0.0, "saliency_area": 0.0}
    sal = np.mean(maps, axis=0)
    peak = float(sal.max())
    if peak <= 1e-12:
        return {"salient_x": 0.5, "salient_y": 0.5, "saliency_strength": 0.0, "saliency_area": 0.0}
    sal = sal / peak
    p95, p50 = np.percentile(sal, [95, 50])
    strength = float(np.clip((p95 - p50) / (p95 + 1e-9), 0.0, 1.0))
    thr = max(MIN_THRESHOLD, float(sal.mean() + sal.std()))
    mask = sal >= thr
    if not mask.any():
        mask = sal >= peak
    ys, xs = np.nonzero(mask)
    h, w = sal.shape
    weights = sal[ys, xs].astype(np.float64)
    x = float((xs * weights).sum() / weights.sum() / (w - 1)) if w > 1 else 0.5
    y = float((ys * weights).sum() / weights.sum() / (h - 1)) if h > 1 else 0.5
    return {"salient_x": round(x, 3), "salient_y": round(y, 3),
            "saliency_strength": round(strength, 3), "saliency_area": round(float(mask.mean()), 4)}

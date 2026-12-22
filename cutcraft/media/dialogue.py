"""Dialogue cleanup: measured problems -> a fixed, ordered FFmpeg chain -> measured before/after.

The chain steps are a closed set (never a free-form filter string from a model). Measurement is an honest
approximation on the 16 kHz mono derivative: frame RMS for levels, a quiet-frame spectrum for hum/hiss/rumble and a
sample-difference counter for clicks. It is not a perceptual audio quality meter.
"""
from __future__ import annotations

import shutil
import tempfile
from functools import lru_cache
from pathlib import Path

import numpy as np

from .audio_features import load_mono
from .ffmpeg import ffmpeg

STEPS = ("declick", "dehum", "dehiss", "highpass", "eq", "compress", "deess")
CHAIN_FILTERS = {
    "declick": "adeclick",
    "dehum": "bandreject=f=60:width_type=q:w=30,bandreject=f=50:width_type=q:w=30",
    "dehiss": "afftdn=nr=10:nf=-35",
    "highpass": "highpass=f=90",
    "eq": "equalizer=f=3500:t=q:w=1.2:g=2",
    "compress": "acompressor=threshold=0.2:ratio=2.5:attack=8:release=120",
    "deess": "deesser=i=0.5",
}


def chain_filter(steps: list[str]) -> str:
    """Filters in the plan's order (cleanup -> EQ -> compression -> de-ess), unknown steps ignored."""
    return ",".join(CHAIN_FILTERS[s] for s in STEPS if s in steps)


def measure_wav(path: Path) -> dict:
    data, sr = load_mono(path)
    if data.size < sr // 20:
        return {"speech_db": -60.0, "noise_floor_db": -60.0, "peak_db": -60.0, "intelligibility_db": 0.0,
                "hum_db": 0.0, "hiss_db": -40.0, "rumble_db": -40.0, "clicks": 0}
    frame = max(1, int(0.02 * sr))
    n = len(data) // frame
    frames = data[: n * frame].reshape(n, frame)
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms + 1e-9)
    speech_db = float(np.mean(db[db >= np.percentile(db, 70)])) if n else -60.0
    floor = float(np.percentile(db, 10))
    peak = 20 * np.log10(float(np.max(np.abs(data))) + 1e-9)

    quiet = frames[np.argsort(db)[: max(1, min(50, n))]].reshape(-1)
    if floor < -70:  # digital silence has no spectrum worth reading
        hum, hiss, rumble = 0.0, -60.0, -60.0
    elif quiet.size >= 512:
        win = np.hanning(quiet.size)
        mag = np.abs(np.fft.rfft(quiet * win)) + 1e-9
        freqs = np.fft.rfftfreq(quiet.size, 1 / sr)

        def band(lo: float, hi: float) -> float:
            return float(np.mean(mag[(freqs >= lo) & (freqs < hi)] ** 2)) if np.any((freqs >= lo) & (freqs < hi)) else 1e-12

        low = band(20, 200)
        hum = max(20 * np.log10(band(45, 65) / low + 1e-9), 20 * np.log10(band(55, 65) / low + 1e-9))
        hiss = 10 * np.log10(band(5000, sr / 2) / band(200, 4000) + 1e-9)
        rumble = 10 * np.log10(band(20, 80) / band(80, 4000) + 1e-9)
    else:
        hum, hiss, rumble = 0.0, -40.0, -40.0

    d = np.abs(np.diff(data))
    clicks = int(np.sum(d > max(0.25, 10 * float(np.median(d) + 1e-9))))

    # spectral flatness: ratio of geometric to arithmetic mean of the spectrum.
    # Musical noise from aggressive denoising raises flatness (more noise-like).
    sf_list = []
    win = np.hanning(frame)  # Hann window applied per audio frame
    wl = len(win)
    for i in range(0, max(1, n - wl + 1), max(1, wl // 2)):
        seg = frames[i:i + wl] * win
        mag = np.abs(np.fft.rfft(seg)) + 1e-9
        gm = np.exp(np.mean(np.log(mag + 1e-12)))
        am = np.mean(mag)
        sf_list.append(gm / (am + 1e-12))
    spectral_flatness = float(np.mean(sf_list)) if sf_list else 0.0

    return {"speech_db": round(float(speech_db), 1), "noise_floor_db": round(float(floor), 1), "peak_db": round(float(peak), 1),
            "intelligibility_db": round(float(speech_db - floor), 1), "hum_db": round(float(hum), 1), "hiss_db": round(float(hiss), 1),
            "rumble_db": round(float(rumble), 1), "clicks": clicks, "spectral_flatness": round(spectral_flatness, 3),
            "has_audio": True}


@lru_cache(maxsize=512)
def _measure_range(project, asset_id: str, start_ms: int, end_ms: int, steps: tuple[str, ...], gain_db: float) -> dict | None:
    asset = project.asset(asset_id)
    if not asset.has_audio:
        return None
    src = project.resolve(asset.audio_path or asset.proxy_path or asset.relative_path)
    tmp = Path(tempfile.mkdtemp(prefix="cutcraft_dialogue_"))
    try:
        out = tmp / "clip.wav"
        args = ["-y", "-ss", f"{start_ms / 1000:.3f}", "-t", f"{(end_ms - start_ms) / 1000:.3f}", "-i", str(src)]
        chain = chain_filter(list(steps))
        if gain_db:
            chain = f"{chain},volume={gain_db}dB" if chain else f"volume={gain_db}dB"
        if chain:
            args += ["-af", chain]
        ffmpeg(args + ["-ac", "1", "-ar", "16000", str(out)])
        return measure_wav(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def measure_range(project, asset_id: str, start_ms: int = 0, end_ms: int = 0, steps: list[str] = (), gain_db: float = 0.0) -> dict | None:
    """Measure a source range, optionally through a chain. end_ms 0 = to the end of the asset."""
    asset = project.asset(asset_id)
    end = end_ms or asset.duration_ms
    return _measure_range(project, asset_id, start_ms, end, tuple(steps), float(gain_db))


def measure_clip(project, clip, steps: list[str] = (), gain_db: float = 0.0) -> dict | None:
    return measure_range(project, clip.asset_id, clip.src_in_ms, clip.src_out_ms, steps, gain_db)

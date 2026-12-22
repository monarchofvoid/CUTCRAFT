"""Per-shot colour measurement and the grade model shared by the colorist, its gates, the renderer and QA.

Frames are decoded at 2 fps / 160x90 in sRGB and averaged per shot; the skin sample is only taken when a real face
detector ran (the motion fallback has no face box to sample). Each shot also gets a luma histogram and vectorscope
summary (mean Cb/Cr, chroma radius/spread, 12-bin hue histogram and clipped highlight/shadow shares). The gate
prediction (`apply_rgb`) is an approximation of the FFmpeg `eq`/`colorbalance` chain - good enough to compare shots
and protect skin hue, not a calibrated colourimeter.
"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import numpy as np

from ..core.schemas import ColorSpec, FaceTrack, MediaAsset, Scene, ShotColour
from ..core.store import Project
from .ffmpeg import ffmpeg

FPS = 2.0
W, H = 160, 90
LUMA_BINS, HUE_BINS = 16, 12
CHROMA_HUE_MIN = 0.02  # chroma magnitude below this counts as neutral on the vectorscope
CLIP_HIGH, CLIP_LOW = 0.98, 0.02
# look -> (brightness, contrast multiplier, saturation multiplier, temperature)
LOOKS: dict[str, tuple[float, float, float, float]] = {
    "none": (0.0, 1.0, 1.0, 0.0),
    "natural": (0.02, 1.03, 1.02, 0.03),
    "warm": (0.03, 1.03, 1.06, 0.25),
    "clean": (0.05, 1.05, 0.97, 0.0),
    "cinematic": (-0.04, 1.12, 0.88, -0.15),
    "luxury": (0.01, 1.07, 1.04, 0.10),
    "moody": (-0.06, 1.10, 0.78, -0.22),
    "pastel": (0.09, 0.93, 0.84, 0.06),
}


def _frames(project: Project, asset: MediaAsset) -> tuple[np.ndarray, int]:
    step = round(1000 / FPS)
    tmp = Path(tempfile.mkdtemp(prefix="cutcraft_colour_"))
    raw = tmp / "frames.raw"
    src = project.resolve(asset.proxy_path or asset.relative_path)
    try:
        ffmpeg(["-y", "-i", str(src), "-vf", f"fps={FPS:g},scale={W}:{H},format=rgb24", "-f", "rawvideo", str(raw)])
        data = np.fromfile(raw, dtype=np.uint8)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    n = data.size // (W * H * 3)
    return data[: n * W * H * 3].reshape(n, H, W, 3).astype(np.float32) / 255.0, step


def _skin(frame: np.ndarray, box) -> tuple[float, float, float] | None:
    x0 = int(max(0.0, box.x - box.w * 0.25) * W)
    x1 = int(min(1.0, box.x + box.w * 0.25) * W)
    y0 = int(max(0.0, box.y - box.h * 0.25) * H)
    y1 = int(min(1.0, box.y + box.h * 0.25) * H)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    m = frame[y0:y1, x0:x1].reshape(-1, 3).mean(axis=0)
    return float(m[0]), float(m[1]), float(m[2])


def measure_scopes(frames: np.ndarray) -> dict:
    """Luma histogram + vectorscope summary over a shot's sampled RGB frames (N x H x W x 3, 0..1)."""
    flat = frames.reshape(-1, 3).astype(np.float64)
    r, g, b = flat[:, 0], flat[:, 1], flat[:, 2]
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    cb = (b - y) / 1.8556
    cr = (r - y) / 1.5748
    total = max(1, y.size)
    luma_hist, _ = np.histogram(y, bins=LUMA_BINS, range=(0.0, 1.0))
    radius = np.sqrt(cb * cb + cr * cr)
    chroma = radius >= CHROMA_HUE_MIN
    hue_counts = np.zeros(HUE_BINS, dtype=np.int64)
    if np.any(chroma):
        hue = np.degrees(np.arctan2(cr[chroma], cb[chroma])) % 360.0
        bins = np.minimum((hue / (360.0 / HUE_BINS)).astype(int), HUE_BINS - 1)
        np.add.at(hue_counts, bins, 1)
    return {
        "luma_hist": [round(float(v) / total, 5) for v in luma_hist],
        "chroma_u": round(float(cb.mean()), 4),
        "chroma_v": round(float(cr.mean()), 4),
        "chroma_radius": round(float(radius.mean()), 4),
        "chroma_spread": round(float(np.sqrt(cb.var() + cr.var())), 4),
        "hue_hist": [round(float(v) / total, 5) for v in hue_counts],
        "clipped_highlights": round(float(np.mean(y >= CLIP_HIGH)), 4),
        "crushed_shadows": round(float(np.mean(y <= CLIP_LOW)), 4),
    }


def measure_colour(project: Project, asset: MediaAsset) -> tuple[str, list[ShotColour]]:
    """Returns (provider, shots); 'none' means no scenes or frames - callers must not pretend."""
    scenes = sorted((s for s in project.load_scenes() if s.asset_id == asset.asset_id), key=lambda s: s.start_ms)
    frames, step = _frames(project, asset)
    if not scenes or len(frames) == 0:
        return "none", []
    provider, tracks = project.load_faces(asset.asset_id)
    shots: list[ShotColour] = []
    for sc in scenes:
        idx = [i for i in range(len(frames)) if sc.start_ms <= i * step < sc.end_ms] or [min(len(frames) - 1, sc.start_ms // step)]
        fs = frames[idx]
        flat = fs.reshape(-1, 3)
        mean = flat.mean(axis=0)
        mx, mn = flat.max(axis=1), flat.min(axis=1)
        sat = float(np.mean((mx - mn) / np.maximum(mx, 1e-6)))
        skin = None
        if provider == "yunet":
            boxes = [b for t in tracks for b in t.boxes if sc.start_ms <= b.t_ms < sc.end_ms]
            samples = [s for b in boxes for s in [_skin(frames[min(len(frames) - 1, max(0, round(b.t_ms / step)))], b)] if s]
            if samples:
                skin = tuple(float(x) for x in np.mean(samples, axis=0))  # type: ignore[assignment]
        shots.append(ShotColour(shot_id=sc.scene_id, asset_id=asset.asset_id, start_ms=sc.start_ms, end_ms=sc.end_ms,
                                r=round(float(mean[0]), 4), g=round(float(mean[1]), 4), b=round(float(mean[2]), 4),
                                luma=round(float(0.2126 * mean[0] + 0.7152 * mean[1] + 0.0722 * mean[2]), 4),
                                saturation=round(sat, 4),
                                skin_r=None if skin is None else round(skin[0], 4), skin_g=None if skin is None else round(skin[1], 4),
                                skin_b=None if skin is None else round(skin[2], 4), **measure_scopes(fs)))
    return "rgb_frames", shots


def effective(color: ColorSpec) -> tuple[float, float, float, float]:
    """(brightness, contrast, saturation, temperature) after applying the look at its intensity."""
    b, c, s, t = color.exposure, color.contrast, color.saturation, color.temperature
    if color.look != "none" and color.intensity > 0:
        lb, lc, ls, lt = LOOKS[color.look]
        w = color.intensity
        b, c, s, t = b + w * lb, c * (1 + w * (lc - 1)), s * (1 + w * (ls - 1)), t + w * lt
    return (round(max(-0.30, min(0.30, b)), 3), round(max(0.5, min(1.8, c)), 3),
            round(max(0.0, min(2.0, s)), 3), round(max(-1.0, min(1.0, t)), 3))


def apply_rgb(rgb: tuple[float, float, float], color: ColorSpec) -> tuple[float, float, float]:
    """Approximate the render grade on one measured sRGB sample (order: temperature -> contrast -> brightness -> saturation)."""
    b, c, s, t = effective(color)
    r, g, bl = (max(0.0, min(1.0, v + (0.12 * t if i == 0 else -0.12 * t if i == 2 else 0.0))) for i, v in enumerate(rgb))
    r, g, bl = ((v - 0.5) * c + 0.5 + b for v in (r, g, bl))
    luma = 0.2126 * r + 0.7152 * g + 0.0722 * bl
    out = tuple(round(max(0.0, min(1.0, luma + (v - luma) * s)), 4) for v in (r, g, bl))  # type: ignore[return-value]
    if color.lut:
        try:
            _size, _lut = load_cube(color.lut)
            out = apply_lut(out, _lut, color.lut_intensity)
        except Exception:  # noqa: BLE001 - a bad LUT never crashes grading
            pass
    return out  # type: ignore[return-value]


def _lab(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    def lin(v: float) -> float:
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(v) for v in rgb)
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
    f = lambda v: v ** (1 / 3) if v > 0.008856 else 7.787 * v + 16 / 116  # noqa: E731
    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def delta_e(rgb1: tuple[float, float, float], rgb2: tuple[float, float, float]) -> float:
    """CIE76 colour difference between two sRGB samples (~2.3 is a just-noticeable difference)."""
    a, b = _lab(rgb1), _lab(rgb2)
    return round(float(sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5), 2)


def clip_colour(project: Project, clip) -> tuple[tuple[float, float, float], float, float, tuple[float, float, float] | None] | None:
    """Overlap-weighted measured colour of a clip's source range: ((r,g,b), luma, saturation, skin or None)."""
    _p, shots = project.load_colour(clip.asset_id)
    hits = [(s, min(s.end_ms, clip.src_out_ms) - max(s.start_ms, clip.src_in_ms)) for s in shots if min(s.end_ms, clip.src_out_ms) > max(s.start_ms, clip.src_in_ms)]
    if not hits:
        return None
    total = sum(w for _s, w in hits)
    rgb = tuple(sum(getattr(s, k) * w for s, w in hits) / total for k in ("r", "g", "b"))
    skin_hits = [(s, w) for s, w in hits if s.skin_r is not None]
    skin = None
    if skin_hits:
        tw = sum(w for _s, w in skin_hits)
        skin = tuple(sum(getattr(s, k) * w for s, w in skin_hits) / tw for k in ("skin_r", "skin_g", "skin_b"))
    luma = sum(s.luma * w for s, w in hits) / total
    sat = sum(s.saturation * w for s, w in hits) / total
    return rgb, luma, sat, skin  # type: ignore[return-value]


def hex_rgb(value: str) -> tuple[float, float, float]:
    """#RRGGBB -> sRGB 0..1 (graphics contrast uses the same colour space as the measurements)."""
    return tuple(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]


def contrast_ratio(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    """WCAG contrast ratio of two sRGB colours (1..21). Graphics text is only legible above ~4.5:1."""
    def lum(c: tuple[float, float, float]) -> float:
        r, g, bl = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c)
        return 0.2126 * r + 0.7152 * g + 0.0722 * bl

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return round((hi + 0.05) / (lo + 0.05), 2)


def hue_sat(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    """(hue degrees, saturation 0..1, value 0..1) of an sRGB sample."""
    r, g, b = rgb
    mx, mn = max(rgb), min(rgb)
    d = mx - mn
    if d <= 1e-6:
        h = 0.0
    elif mx == r:
        h = (60 * ((g - b) / d)) % 360
    elif mx == g:
        h = 60 * ((b - r) / d) + 120
    else:
        h = 60 * ((r - g) / d) + 240
    return round(h, 1), round(d / mx, 3) if mx > 0 else 0.0, round(mx, 3)


def load_cube(path: Path | str) -> tuple[int, np.ndarray]:
    """Parse an Adobe .cube 3D LUT file.

    Returns (size, lut) where lut has shape (size, size, size, 3) with values in 0..1.
    Entries are ordered with blue varying fastest, then green, then red (the .cube convention).
    Raises ValueError on malformed files. shortcut: only LUT_3D_SIZE grids are supported;
    1D LUTs and domain/range min/max blocks are rejected.
    """
    size = None
    values: list[float] = []
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.upper().startswith("TITLE ") or line.upper().startswith("DOMAIN_"):
            continue
        if line.upper().startswith("LUT_3D_SIZE"):
            parts = line.split()
            if len(parts) != 2:
                raise ValueError(f"malformed LUT_3D_SIZE: {raw!r}")
            size = int(parts[1])
            continue
        if size is None:
            raise ValueError(".cube has no LUT_3D_SIZE before data")
        nums = [float(x) for x in line.split()]
        if len(nums) != 3:
            raise ValueError(f"expected 3 values per LUT entry, got {len(nums)}: {raw!r}")
        values.extend(nums)
    if size is None:
        raise ValueError(".cube is missing LUT_3D_SIZE")
    expected = size * size * size * 3
    if len(values) != expected:
        raise ValueError(f".cube expects {expected} values for size {size}, found {len(values)}")
    arr = np.array(values, dtype=np.float32).reshape(size, size, size, 3)
    # .cube order: index = r * size^2 + g * size + b  (blue fastest)
    if np.any((arr < 0.0) | (arr > 1.0)):
        raise ValueError(".cube values must be in 0..1")
    return size, arr


def apply_lut(rgb: tuple[float, float, float], lut: np.ndarray, intensity: float = 1.0) -> tuple[float, float, float]:
    """Apply a 3D LUT to one sRGB sample via trilinear interpolation, then blend with intensity.

    intensity=1.0 gives the full LUT result; intensity=0.0 returns the input unchanged.
    """
    size = lut.shape[0]
    if size < 2:
        return rgb
    r, g, b = (max(0.0, min(1.0, v)) for v in rgb)
    # lattice coordinates in 0..(size-1)
    x = r * (size - 1)
    y = g * (size - 1)
    z = b * (size - 1)
    x0, y0, z0 = int(x), int(y), int(z)
    x1, y1, z1 = min(x0 + 1, size - 1), min(y0 + 1, size - 1), min(z0 + 1, size - 1)
    xd, yd, zd = x - x0, y - y0, z - z0
    c000 = lut[x0, y0, z0]
    c100 = lut[x1, y0, z0]
    c010 = lut[x0, y1, z0]
    c001 = lut[x0, y0, z1]
    c110 = lut[x1, y1, z0]
    c101 = lut[x1, y0, z1]
    c011 = lut[x0, y1, z1]
    c111 = lut[x1, y1, z1]
    out = (
        c000 * (1 - xd) * (1 - yd) * (1 - zd)
        + c100 * xd * (1 - yd) * (1 - zd)
        + c010 * (1 - xd) * yd * (1 - zd)
        + c001 * (1 - xd) * (1 - yd) * zd
        + c110 * xd * yd * (1 - zd)
        + c101 * xd * (1 - yd) * zd
        + c011 * (1 - xd) * yd * zd
        + c111 * xd * yd * zd
    )
    if intensity <= 0.0:
        return tuple(round(float(v), 4) for v in rgb)
    if intensity >= 1.0:
        return tuple(round(float(v), 4) for v in out)
    blended = tuple(r + (o - r) * intensity for r, o in zip(rgb, out))
    return tuple(round(float(v), 4) for v in blended)

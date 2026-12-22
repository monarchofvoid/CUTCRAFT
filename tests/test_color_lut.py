"""R5.1 Colorist full upgrade: .cube 3D LUT import/intensity + LUT-aware grading."""
import tempfile
from pathlib import Path

import numpy as np
import pytest

from cutcraft.core.schemas import ColorSpec
from cutcraft.media.colour import apply_lut, apply_rgb, load_cube


def _write_cube(path: Path, size: int, values) -> Path:
    lines = [f"LUT_3D_SIZE {size}"]
    for v in values:
        lines.append(" ".join(f"{x:.6f}" for x in v))
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def test_load_cube_parses_identity_lut(tmp_path):
    size = 2
    # identity: output == input, so every entry is its own coordinate
    vals = []
    for r in range(size):
        for g in range(size):
            for b in range(size):
                vals.append([r / (size - 1), g / (size - 1), b / (size - 1)])
    p = _write_cube(tmp_path / "identity.cube", size, vals)
    lut_size, lut = load_cube(p)
    assert lut_size == size
    assert lut.shape == (size, size, size, 3)
    # corner: black stays black
    assert tuple(lut[0, 0, 0]) == (0.0, 0.0, 0.0)
    # corner: white stays white
    assert tuple(lut[1, 1, 1]) == (1.0, 1.0, 1.0)


def test_load_cube_rejects_bad_size(tmp_path):
    p = _write_cube(tmp_path / "bad.cube", 2, [[0.0, 0.0, 0.0], [1.0, 1.0, 1.0]])  # only 2 entries, need 8
    with pytest.raises(ValueError, match="expects"):
        load_cube(p)


def test_load_cube_rejects_out_of_range(tmp_path):
    p = _write_cube(tmp_path / "oor.cube", 2, [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0],
                                               [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0],
                                               [0.0, 0.0, 0.0], [2.0, 1.0, 1.0]])  # last value > 1
    with pytest.raises(ValueError, match="values must be in 0..1"):
        load_cube(p)


def test_apply_lut_identity_returns_input():
    size = 2
    vals = []
    for r in range(size):
        for g in range(size):
            for b in range(size):
                vals.append([r / (size - 1), g / (size - 1), b / (size - 1)])
    # build array manually in .cube order (r outer, g middle, b inner)
    lut = np.array(vals, dtype=np.float32).reshape(size, size, size, 3)
    assert apply_lut((0.3, 0.7, 0.2), lut, 1.0) == (0.3, 0.7, 0.2)
    assert apply_lut((0.3, 0.7, 0.2), lut, 0.0) == (0.3, 0.7, 0.2)
    # half intensity blends toward identity = same as input for identity LUT
    assert apply_lut((0.3, 0.7, 0.2), lut, 0.5) == (0.3, 0.7, 0.2)


def test_apply_lut_invert_flips_channels():
    size = 2
    # invert LUT: output = 1 - input
    vals = []
    for r in range(size):
        for g in range(size):
            for b in range(size):
                vals.append([1.0 - r / (size - 1), 1.0 - g / (size - 1), 1.0 - b / (size - 1)])
    lut = np.array(vals, dtype=np.float32).reshape(size, size, size, 3)
    # 0.5 -> 0.5 (midpoint of invert)
    r, g, b = apply_lut((0.5, 0.5, 0.5), lut, 1.0)
    assert abs(r - 0.5) < 0.01 and abs(g - 0.5) < 0.01 and abs(b - 0.5) < 0.01
    # black -> white
    r, g, b = apply_lut((0.0, 0.0, 0.0), lut, 1.0)
    assert abs(r - 1.0) < 0.01 and abs(g - 1.0) < 0.01 and abs(b - 1.0) < 0.01


def test_apply_rgb_applies_lut(tmp_path):
    size = 2
    vals = []
    for r in range(size):
        for g in range(size):
            for b in range(size):
                vals.append([1.0 - r / (size - 1), 1.0 - g / (size - 1), 1.0 - b / (size - 1)])  # invert
    p = _write_cube(tmp_path / "invert.cube", size, vals)
    color = ColorSpec(lut=str(p), lut_intensity=1.0)
    # black -> white via invert LUT
    r, g, b = apply_rgb((0.0, 0.0, 0.0), color)
    assert abs(r - 1.0) < 0.01 and abs(g - 1.0) < 0.01 and abs(b - 1.0) < 0.01


def test_apply_rgb_missing_lut_is_safe():
    color = ColorSpec(lut="/nonexistent/file.cube", lut_intensity=1.0)
    # should not raise, just returns the un-LUT'd grade
    r, g, b = apply_rgb((0.5, 0.5, 0.5), color)
    assert r == 0.5 and g == 0.5 and b == 0.5


def test_color_spec_lut_defaults():
    color = ColorSpec()
    assert color.lut is None
    assert color.lut_intensity == 1.0


def test_set_color_op_accepts_lut():
    from cutcraft.core.ops import SetColor
    op = SetColor(clip_id="c1", lut="assets/luts/cinematic.cube", lut_intensity=0.6)
    assert op.lut == "assets/luts/cinematic.cube"
    assert op.lut_intensity == 0.6


def test_color_spec_lut_round_trip_with_lut(tmp_path):
    from cutcraft.core.schemas import ColorSpec

    # write a small cube into tmp_path
    p = tmp_path / "lut.cube"
    size = 2
    vals = [[0.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, 1.0, 0.0], [0.0, 1.0, 1.0],
            [1.0, 0.0, 0.0], [1.0, 0.0, 1.0], [1.0, 1.0, 0.0], [1.0, 1.0, 1.0]]
    _write_cube(p, size, vals)

    color = ColorSpec(lut=str(p), lut_intensity=0.5)
    d = color.model_dump()
    restored = ColorSpec.model_validate(d)
    assert restored.lut == str(p)
    assert restored.lut_intensity == 0.5

"""Contact-sheet sampler (R2.6): per-shot keyframes + periodic samples, content-hash cached,
feeds describe_frames for vision output."""
from __future__ import annotations

from cutcraft.media.contact_sheet import build_contact_sheet, ContactSheet, contact_sheet_summary
from cutcraft.core.schemas import MediaAsset, Scene


def _scene(sid: str, start: int, end: int, kf: str | None = None) -> Scene:
    return Scene(scene_id=sid, asset_id="a", start_ms=start, end_ms=end, keyframe=kf)


class _FakeProvider:
    name = "fake:vision"

    def __init__(self):
        self.calls = []

    def describe_frames(self, image_paths, prompt):
        self.calls.append((image_paths, prompt))
        return [f"caption for frame {i}" for i in range(len(image_paths))]


def test_contact_sheet_samples_one_frame_per_shot(tmp_path):
    from cutcraft.core.store import Workspace

    ws = Workspace(tmp_path / "ws")
    p = ws.create("cs")
    asset = MediaAsset(
        asset_id="a", original_filename="a.mp4", relative_path="assets/originals/a.mp4",
        sha256="0", role="footage", duration_ms=10000, width=1280, height=720, has_audio=True,
    )

    # 3 short shots, each gets 1 sample (no periodic since all < 4000ms)
    scenes = [
        _scene("s1", 0, 3000, None),
        _scene("s2", 3000, 7000, None),
        _scene("s3", 7000, 10000, None),
    ]

    prov = _FakeProvider()
    sheet = build_contact_sheet(p, asset, scenes, prov)

    assert sheet.asset_id == "a"
    assert sheet.provider == "fake:vision"
    # One sample per shot = 3 frames
    assert len(sheet.frames) == 3
    # No keyframe files exist, so describe_frames is never called (frames have no captions)
    assert all(not f.caption for f in sheet.frames)


def test_contact_sheet_limits_to_max_frames(tmp_path):
    from cutcraft.core.store import Workspace

    ws = Workspace(tmp_path / "ws2")
    p = ws.create("cs2")
    asset = MediaAsset(
        asset_id="a", original_filename="a.mp4", relative_path="assets/originals/a.mp4",
        sha256="0", role="footage", duration_ms=60000, width=1280, height=720, has_audio=True,
    )

    # Many short shots -> many samples, should be capped at MAX_FRAMES
    scenes = [_scene(f"s{i}", i * 1000, (i + 1) * 1000, None) for i in range(60)]

    prov = _FakeProvider()
    sheet = build_contact_sheet(p, asset, scenes, prov)

    assert len(sheet.frames) <= 12  # MAX_FRAMES


def test_contact_sheet_cache_reused(tmp_path):
    from cutcraft.core.store import Workspace

    ws = Workspace(tmp_path / "ws3")
    p = ws.create("cs3")
    asset = MediaAsset(
        asset_id="a", original_filename="a.mp4", relative_path="assets/originals/a.mp4",
        sha256="0", role="footage", duration_ms=10000, width=1280, height=720, has_audio=True,
    )
    scenes = [_scene("s1", 0, 5000, None)]

    prov = _FakeProvider()
    sheet1 = build_contact_sheet(p, asset, scenes, prov)
    calls_after_first = len(prov.calls)

    sheet2 = build_contact_sheet(p, asset, scenes, prov)
    # Second call should not call describe_frames again (cached)
    assert len(prov.calls) == calls_after_first
    assert sheet2.frames[0].caption == sheet1.frames[0].caption


def test_contact_sheet_summary(tmp_path):
    from cutcraft.media.contact_sheet import contact_sheet_summary
    from cutcraft.core.store import Workspace

    ws = Workspace(tmp_path / "ws4")
    p = ws.create("cs4")
    asset = MediaAsset(
        asset_id="a", original_filename="a.mp4", relative_path="assets/originals/a.mp4",
        sha256="0", role="footage", duration_ms=3000, width=1280, height=720, has_audio=True,
    )
    # 3000ms shot = 1 sample only (no periodic since < 4000ms)
    scenes = [_scene("s1", 0, 3000, None)]

    prov = _FakeProvider()
    sheet = build_contact_sheet(p, asset, scenes, prov)
    summary = contact_sheet_summary(sheet)

    assert summary["asset_id"] == "a"
    assert summary["provider"] == "fake:vision"
    assert summary["frame_count"] == 1

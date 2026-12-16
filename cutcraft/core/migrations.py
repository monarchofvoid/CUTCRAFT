"""Schema migrations. Projects must never break because the EditPlan grew a field (plan section 2.3 / risk table)."""
from __future__ import annotations

from .schemas import SCHEMA_VERSION


def _v10_to_v11(d: dict) -> dict:
    d.setdefault("locks", [])  # scope-aware locks arrived in 1.1
    d["schema_version"] = "1.1"
    return d


def _v11_to_v12(d: dict) -> dict:
    d.setdefault("word_fixes", [])  # caption-text corrections arrived in 1.2
    d["schema_version"] = "1.2"
    return d


def _v12_to_v13(d: dict) -> dict:
    for c in d.get("clips", []):  # animated crop paths arrived in 1.3
        c.setdefault("crop", {}).setdefault("path", [])
    d["schema_version"] = "1.3"
    return d


def _v13_to_v14(d: dict) -> dict:
    for c in d.get("clips", []):  # per-clip colour correction + look arrived in 1.4
        c.setdefault("color", {})
    d["schema_version"] = "1.4"
    return d


def _v14_to_v15(d: dict) -> dict:
    for o in d.get("overlays", []):  # overlay size/colour/font/animation arrived in 1.5
        if o.get("kind") == "lower_third":  # 1.4 always drew lower thirds at the bottom, whatever position said
            o["position"] = "bottom"
        o.setdefault("size", 0)
        o.setdefault("color", None)
        o.setdefault("font", None)
        o.setdefault("animation", "fade")
        o.setdefault("animation_ms", 180)
    d["schema_version"] = "1.5"
    return d


def _v15_to_v16(d: dict) -> dict:
    for c in d.get("clips", []):  # measured dialogue cleanup arrived in 1.6
        c.setdefault("audio_chain", [])
    d["schema_version"] = "1.6"
    return d


def _v16_to_v17(d: dict) -> dict:
    a = d.setdefault("audio", {})  # music-bed section start and fade-in arrived in 1.7
    a.setdefault("music_src_in_ms", 0)
    a.setdefault("music_fade_in_ms", 0)
    d["schema_version"] = "1.7"
    return d


MIGRATIONS = {"1.0": _v10_to_v11, "1.1": _v11_to_v12, "1.2": _v12_to_v13, "1.3": _v13_to_v14, "1.4": _v14_to_v15, "1.5": _v15_to_v16,
              "1.6": _v16_to_v17}


def migrate_plan(d: dict) -> tuple[dict, bool]:
    """Returns (plan dict at the current version, changed?). Pure: never touches disk."""
    changed = False
    v = d.get("schema_version", "1.0")
    while v != SCHEMA_VERSION:
        fn = MIGRATIONS.get(v)
        if fn is None:
            raise ValueError(f"cannot open a plan with schema_version {v}: this CUTCRAFT understands up to {SCHEMA_VERSION}")
        d = fn(dict(d))
        v = d["schema_version"]
        changed = True
    return d, changed

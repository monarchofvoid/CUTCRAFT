"""Schema migrations. Projects must never break because the EditPlan grew a field (plan section 2.3 / risk table)."""
from __future__ import annotations

import copy

from .schemas import (
    SCHEMA_VERSION, SCHEMA_VERSION_V3, TRACK_KINDS, ClipItem, EditPlan, EditPlanV3, GraphicItem, Provenance,
    SoundTrackItem, Transform,
)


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


# ----------------------------------------------------------------------------- draft data model v3 (plan section 5)
def _v17_to_v3(d: dict) -> dict:
    """1.7 -> 3.0: clips become the video track, overlays the titles (graphics) track, sounds the music/sfx tracks.

    Global captions stay the plan-level default style because word timings live in the transcript, not the plan;
    the `captions` and `dialogue` tracks exist and start empty. Later 3.x steps add the newer fields.
    """
    out = {k: v for k, v in d.items() if k not in ("clips", "overlays", "sounds")}
    items: dict[str, list[dict]] = {tid: [] for tid in TRACK_KINDS}
    for c in d.get("clips") or []:
        items["video"].append({**c, "item_type": "clip"})
    for o in d.get("overlays") or []:
        items["titles"].append({**o, "item_type": "graphic"})
    for s in d.get("sounds") or []:
        items["music" if s.get("kind") == "music" else "sfx"].append({**s, "item_type": "sound"})
    out["tracks"] = [{"id": tid, "kind": kind, "items": items[tid]} for tid, kind in TRACK_KINDS.items()]
    out["schema_version"] = "3.0"
    return out


def _v30_to_v31(d: dict) -> dict:
    """3.0 -> 3.1: keyframed volume/speed/colour/graphic/adjustment params, caption emphasis/emoji, graphic
    template/image/shape and sound volume/ducking depth/envelope defaults."""
    for t in d.get("tracks", []):
        for it in t.get("items", []):
            kind = it.get("item_type")
            if kind == "clip":
                it.setdefault("volume", 1.0)
                it.setdefault("speed_curve", None)
                it.setdefault("color_keys", {})
            elif kind == "caption":
                for w in it.get("words", []):
                    w.setdefault("emphasis", False)
                    w.setdefault("emoji", "")
            elif kind == "graphic":
                it.setdefault("template", "")
                it.setdefault("image_asset_id", None)
                it.setdefault("shape", None)
                it.setdefault("params", {})
                it.setdefault("animation_ease", "linear")
            elif kind == "sound":
                it.setdefault("volume", 1.0)
                it.setdefault("ducking_depth_db", -12.0)
                it.setdefault("ducking_envelope", [])
            elif kind == "adjustment":
                it.setdefault("keyframes", {})
                it.setdefault("curves", {})
    d["schema_version"] = "3.1"
    return d


V3_MIGRATIONS = {"3.0": _v30_to_v31}


def is_v3_schema(v: str | None) -> bool:
    return isinstance(v, str) and v.startswith("3.")


def migrate_plan_v3(d: dict) -> tuple[dict, bool]:
    """Returns (plan dict at the current 3.x version, changed?). Pure. Project.plan_v3() persists this;
    v3 is now the default data model (legacy 1.7 view available via CUTCRAFT_PLAN_V3=0)."""
    v = d.get("schema_version", "1.0")
    out = copy.deepcopy(d)  # migrations mutate nested tracks/items; never touch the caller's dict
    changed = False
    if v != SCHEMA_VERSION_V3 and v not in V3_MIGRATIONS:
        if v != SCHEMA_VERSION and v not in MIGRATIONS:
            raise ValueError(f"cannot open a plan with schema_version {v}: this CUTCRAFT understands up to {SCHEMA_VERSION_V3}")
        legacy, _ = migrate_plan(out)
        out = _v17_to_v3(legacy)
        changed = True
        v = out["schema_version"]
    while v != SCHEMA_VERSION_V3:
        fn = V3_MIGRATIONS.get(v)
        if fn is None:
            raise ValueError(f"cannot open a plan with schema_version {v}: this CUTCRAFT understands up to {SCHEMA_VERSION_V3}")
        out = fn(dict(out))
        v = out["schema_version"]
        changed = True
    return out, changed


def legacy_from_v3(d: dict | EditPlanV3) -> dict:
    """3.x -> 1.7 compatibility view for migrated/1.7-representable plans. Raises ValueError otherwise, so
    nothing is silently dropped. Sound item order becomes music then sfx; ids and contents are untouched."""
    plan = d if isinstance(d, EditPlanV3) else EditPlanV3.model_validate(d)
    # markers are v3-only metadata; strip for the legacy 1.7 compat view
    if plan.markers:
        plan = plan.model_copy(update={"markers": []})
    by_id = {t.id: t for t in plan.tracks}
    if len(by_id) != len(plan.tracks) or any(tid not in TRACK_KINDS for tid in by_id):
        raise ValueError("extra or duplicate tracks cannot be shown in schema 1.7")
    for t in plan.tracks:
        if t.kind != TRACK_KINDS[t.id]:
            raise ValueError(f"track {t.id!r} has kind {t.kind!r}; 1.7 expects {TRACK_KINDS[t.id]!r}")
        if t.locked or t.muted:
            raise ValueError(f"locked/muted track {t.id!r} cannot be shown in schema 1.7")
    clips: list[dict] = []
    overlays: list[dict] = []
    sounds: list[dict] = []
    want = {"video": (ClipItem, clips), "titles": (GraphicItem, overlays), "music": (SoundTrackItem, sounds), "sfx": (SoundTrackItem, sounds)}
    for tid, (cls, out) in want.items():
        for it in (by_id[tid].items if tid in by_id else []):
            if not isinstance(it, cls):
                raise ValueError(f"{it.item_type} item {it.id!r} on track {tid!r} cannot be shown in schema 1.7")
            # provenance is v3-only metadata; strip it for the legacy 1.7 compat view
            # (v3 storage retains it; the legacy view is lossy by design)
            if isinstance(it, ClipItem):
                if it.transform != Transform():
                    raise ValueError(f"transform on {it.id!r} cannot be shown in schema 1.7")
                if it.volume != 1.0 or it.speed_curve is not None or it.color_keys:
                    raise ValueError(f"clip keyframes/volume on {it.id!r} cannot be shown in schema 1.7")
                strip = {"item_type", "provenance", "transform", "volume", "speed_curve", "color_keys"}
            elif isinstance(it, GraphicItem):
                if it.template or it.image_asset_id is not None or it.shape is not None or it.params or it.animation_ease != "linear":
                    raise ValueError(f"graphic template/shape/params on {it.id!r} cannot be shown in schema 1.7")
                strip = {"item_type", "provenance", "template", "image_asset_id", "shape", "params", "animation_ease"}
            else:
                if it.volume != 1.0 or it.ducking_depth_db != -12.0 or it.ducking_envelope:
                    raise ValueError(f"sound volume/ducking envelope on {it.id!r} cannot be shown in schema 1.7")
                strip = {"item_type", "provenance", "volume", "ducking_depth_db", "ducking_envelope"}
            out.append(it.model_dump(exclude=strip))
    for tid in ("dialogue", "captions"):
        if tid in by_id and by_id[tid].items:
            raise ValueError(f"items on the {tid} track cannot be shown in schema 1.7")
    out_d = plan.model_dump(exclude={"tracks", "markers"})
    out_d.update({"schema_version": SCHEMA_VERSION, "clips": clips, "overlays": overlays, "sounds": sounds})
    EditPlan.model_validate(out_d)  # the legacy runtime must be able to open the result
    return out_d

"""Per-shot vision-model captions (plan section 4 visual_analyst / vlm_describe).

Each shot's existing keyframe is sent to the configured vision provider (`CUTCRAFT_VLM` / role "vision").
The prompt asks for a short factual description only: the model never supplies timestamps, ids or edit decisions.
Results are cached per shot by keyframe SHA-256 and provider name, so changing one keyframe only recaptions that shot.
No provider (offline mock) degrades honestly to provider "none" with a note instead of inventing captions.
"""
from __future__ import annotations

from ..core.schemas import MediaAsset, ShotCaption
from ..core.store import Project, atomic_write_json, read_json, sha256_file

PROMPT = ("Describe this video shot in one or two short factual sentences: the subject, the setting and the main "
          "action or on-screen text. Do not guess identities or brand names. Reply with plain text only.")
MAX_CAPTION_CHARS = 280


def _clean(text: str) -> str:
    return " ".join((text or "").split())[:MAX_CAPTION_CHARS].strip()


def describe_shots(project: Project, asset: MediaAsset, provider, force: bool = False) -> dict:
    """Caption every shot of one asset. Returns the cached report dict and writes it to analysis/vlm_captions_<asset>.json."""
    scenes = sorted((s for s in project.load_scenes() if s.asset_id == asset.asset_id), key=lambda s: s.start_ms)
    pname = getattr(provider, "name", "none") or "none"
    cache_path = project.analysis_path(f"vlm_captions_{asset.asset_id}.json")
    old = {} if force else read_json(cache_path, {})
    reuse = {s.get("shot_id"): s for s in old.get("shots", []) if isinstance(s, dict)} if old.get("provider") == pname else {}
    shots: list[ShotCaption] = []
    note, successes = "", 0
    for sc in scenes:
        kf = project.resolve(sc.keyframe) if sc.keyframe else None
        sha = sha256_file(kf) if kf is not None and kf.is_file() else ""
        base = {"shot_id": sc.scene_id, "asset_id": asset.asset_id, "start_ms": sc.start_ms, "end_ms": sc.end_ms}
        prev = reuse.get(sc.scene_id)
        if prev and sha and prev.get("keyframe_sha256") == sha and prev.get("caption") and not prev.get("error"):
            shots.append(ShotCaption.model_validate(prev))
            successes += 1
            continue
        if not sha:
            shots.append(ShotCaption(**base, error="no keyframe"))
            continue
        try:
            caption = _clean(provider.describe_frames([kf], PROMPT))
        except Exception as e:  # noqa: BLE001 - provider unavailable or request failed
            note = f"{type(e).__name__}: {str(e)[:160]}"
            if not successes:  # nothing worked yet: report the provider as unavailable and keep per-shot errors
                shots.append(ShotCaption(**base, error=note))
                shots += [ShotCaption(shot_id=s.scene_id, asset_id=asset.asset_id, start_ms=s.start_ms, end_ms=s.end_ms, error="not attempted")
                          for s in scenes[len(shots):]]
                break
            shots.append(ShotCaption(**base, error=note))
            continue
        if not caption:
            shots.append(ShotCaption(**base, error="empty caption"))
            continue
        shots.append(ShotCaption(**base, caption=caption, provider=pname, keyframe_sha256=sha))
        successes += 1
    label = pname if successes else "none"
    report = {"provider": label, "requested": pname, "note": note, "shots": [s.model_dump() for s in shots]}
    atomic_write_json(cache_path, report)
    return report

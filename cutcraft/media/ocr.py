"""Per-shot on-screen text (plan section 4 visual_analyst / ocr_frames).

Each shot's existing keyframe is read by the configured vision provider (`CUTCRAFT_VLM` / role "vision").
The prompt asks for only the text that appears; the model never supplies timestamps, ids or edit decisions.
Results are cached per shot by keyframe SHA-256 and provider name. No provider (offline mock) degrades honestly
to provider "none" with a note instead of inventing text. An empty text with no error means no on-screen text.
"""
from __future__ import annotations

from ..core.schemas import MediaAsset, ShotText
from ..core.store import Project, atomic_write_json, read_json, sha256_file

PROMPT = ("Read all on-screen text in this video frame exactly as it appears. Return only the text, one line per "
          "text block, no commentary. If there is no text, reply exactly NONE.")
MAX_OCR_CHARS = 300


def _clean(text: str) -> str:
    raw = (text or "").strip()
    if raw.strip(" .\"'`").upper() == "NONE":
        return ""
    lines = [" ".join(line.split()) for line in raw.splitlines()]
    return "\n".join(line for line in lines if line)[:MAX_OCR_CHARS].strip()


def read_shots(project: Project, asset: MediaAsset, provider, force: bool = False) -> dict:
    """Read on-screen text in every shot of one asset. Returns the report dict and writes analysis/ocr_<asset>.json."""
    scenes = sorted((s for s in project.load_scenes() if s.asset_id == asset.asset_id), key=lambda s: s.start_ms)
    pname = getattr(provider, "name", "none") or "none"
    cache_path = project.analysis_path(f"ocr_{asset.asset_id}.json")
    old = {} if force else read_json(cache_path, {})
    reuse = {s.get("shot_id"): s for s in old.get("shots", []) if isinstance(s, dict)} if old.get("provider") == pname else {}
    shots: list[ShotText] = []
    note, successes = "", 0
    for sc in scenes:
        kf = project.resolve(sc.keyframe) if sc.keyframe else None
        sha = sha256_file(kf) if kf is not None and kf.is_file() else ""
        base = {"shot_id": sc.scene_id, "asset_id": asset.asset_id, "start_ms": sc.start_ms, "end_ms": sc.end_ms}
        prev = reuse.get(sc.scene_id)
        if prev and sha and prev.get("keyframe_sha256") == sha and not prev.get("error"):
            shots.append(ShotText.model_validate(prev))
            successes += 1
            continue
        if not sha:
            shots.append(ShotText(**base, error="no keyframe"))
            continue
        try:
            text = _clean(provider.describe_frames([kf], PROMPT))
        except Exception as e:  # noqa: BLE001 - provider unavailable or request failed
            note = f"{type(e).__name__}: {str(e)[:160]}"
            if not successes:  # nothing worked yet: report the provider as unavailable and keep per-shot errors
                shots.append(ShotText(**base, error=note))
                shots += [ShotText(shot_id=s.scene_id, asset_id=asset.asset_id, start_ms=s.start_ms, end_ms=s.end_ms, error="not attempted")
                          for s in scenes[len(shots):]]
                break
            shots.append(ShotText(**base, error=note))
            continue
        shots.append(ShotText(**base, text=text, provider=pname, keyframe_sha256=sha))
        successes += 1
    label = pname if successes else "none"
    report = {"provider": label, "requested": pname, "note": note, "shots": [s.model_dump() for s in shots]}
    atomic_write_json(cache_path, report)
    return report

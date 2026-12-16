"""Media Intelligence pipeline (plan section 8). Every stage is independently runnable, cached and versioned:
if transcription succeeded but a later stage failed, a retry does NOT transcribe again."""
from __future__ import annotations

from typing import Callable

from ..asr.base import ASRProvider, get_asr, repair_word_timings
from ..core.schemas import Brief, Diarisation, MulticamGroup
from ..core.store import Project, atomic_write_json, read_json
from ..media import audio_features, beats as beats_mod, colour as colour_mod, diarisation as diar_mod, faces as faces_mod, ingest, multicam as multicam_mod, scenes as scenes_mod, shots as shots_mod
from .candidates import build_candidates, rank_all

STAGES = {"derive": "1", "audio": "1", "scenes": "1", "asr": "1", "faces": "1", "beats": "1", "diar": "1", "shots": "1", "colour": "1"}
Progress = Callable[[str, float, str], None]


def _done(project: Project, asset_id: str, stage: str) -> bool:
    return read_json(project.analysis_path("manifest.json"), {}).get(asset_id, {}).get(stage) == STAGES[stage]


def _mark(project: Project, asset_id: str, stage: str) -> None:
    m = read_json(project.analysis_path("manifest.json"), {})
    m.setdefault(asset_id, {})[stage] = STAGES[stage]
    atomic_write_json(project.analysis_path("manifest.json"), m)


def _unmark(project: Project, asset_id: str, stage: str) -> None:
    """A stage that depends on the transcript must re-run when the transcript is rewritten."""
    m = read_json(project.analysis_path("manifest.json"), {})
    if m.get(asset_id, {}).pop(stage, None) is not None:
        atomic_write_json(project.analysis_path("manifest.json"), m)


def stage_derive(project: Project, asset, force: bool = False):
    """Proxy, thumbnail, 16 kHz audio. Returns (asset, cached)."""
    if not force and _done(project, asset.asset_id, "derive"):
        return project.asset(asset.asset_id), True
    asset = ingest.build_derivatives(project, asset, force=force)
    _mark(project, asset.asset_id, "derive")
    return project.asset(asset.asset_id), False


def stage_audio(project: Project, asset, force: bool = False) -> bool:
    """Silence map, energy track, waveform. Returns cached."""
    wav = project.resolve(asset.audio_path) if asset.audio_path else None
    if not wav or (not force and _done(project, asset.asset_id, "audio")):
        return True
    sil = audio_features.detect_silences(wav)
    atomic_write_json(project.analysis_path(f"silences_{asset.asset_id}.json"), [x.model_dump() for x in sil])
    atomic_write_json(project.analysis_path(f"rms_{asset.asset_id}.json"), audio_features.rms_track(wav))
    atomic_write_json(project.analysis_path(f"waveform_{asset.asset_id}.json"), ingest.waveform_peaks(wav))
    _mark(project, asset.asset_id, "audio")
    return False


def stage_beats(project: Project, asset, force: bool = False) -> tuple[float, bool]:
    """Music beat grid. Returns (bpm, cached); bpm is 0 when the track has no usable pulse."""
    if not force and _done(project, asset.asset_id, "beats"):
        g = project.load_beats(asset.asset_id)
        return (g.bpm if g else 0.0), True
    asset, _ = stage_derive(project, asset)  # music assets need the decoded WAV too
    wav = project.resolve(asset.audio_path) if asset.audio_path else None
    if not wav:
        return 0.0, True
    grid = beats_mod.detect_beats(wav, asset.asset_id, asset.duration_ms)
    atomic_write_json(project.analysis_path(f"beats_{asset.asset_id}.json"), grid.model_dump())
    _mark(project, asset.asset_id, "beats")
    return grid.bpm, False


def stage_scenes(project: Project, asset, force: bool = False) -> bool:
    if not force and _done(project, asset.asset_id, "scenes"):
        return True
    sc = scenes_mod.detect_scenes(project, asset)
    old = [x for x in project.load_scenes() if x.asset_id != asset.asset_id]
    atomic_write_json(project.analysis_path("scene_index.json"), [x.model_dump() for x in old + sc])
    _unmark(project, asset.asset_id, "shots")  # shot labels and quality are keyed to these shots
    _unmark(project, asset.asset_id, "colour")
    _mark(project, asset.asset_id, "scenes")
    return False


def stage_faces(project: Project, asset, force: bool = False) -> tuple[str, bool]:
    """Face/subject tracks. Returns (provider, cached)."""
    if not force and _done(project, asset.asset_id, "faces"):
        return project.load_faces(asset.asset_id)[0], True
    provider, tracks = faces_mod.detect_face_tracks(project, asset)
    atomic_write_json(project.analysis_path(f"faces_{asset.asset_id}.json"), {"provider": provider, "tracks": [t.model_dump() for t in tracks]})
    _unmark(project, asset.asset_id, "shots")  # the shot type is read off the face tracks
    _unmark(project, asset.asset_id, "colour")  # the skin sample is read off the face tracks
    _mark(project, asset.asset_id, "faces")
    return provider, False


def stage_shots(project: Project, asset, force: bool = False) -> tuple[str, bool]:
    """Per-shot label + quality scores. Returns (provider, cached)."""
    if not force and _done(project, asset.asset_id, "shots"):
        return project.load_shots(asset.asset_id)[0], True
    stage_scenes(project, asset)
    stage_faces(project, asset)
    provider, shots = shots_mod.measure_shots(project, asset)
    atomic_write_json(project.analysis_path(f"shots_{asset.asset_id}.json"), {"provider": provider, "shots": [s.model_dump() for s in shots]})
    _mark(project, asset.asset_id, "shots")
    return provider, False


def stage_colour(project: Project, asset, force: bool = False) -> tuple[str, bool]:
    """Per-shot colour means (and skin sample with a face detector). Returns (provider, cached)."""
    if not force and _done(project, asset.asset_id, "colour"):
        return project.load_colour(asset.asset_id)[0], True
    stage_scenes(project, asset)
    stage_faces(project, asset)
    provider, shots = colour_mod.measure_colour(project, asset)
    atomic_write_json(project.analysis_path(f"colour_{asset.asset_id}.json"), {"provider": provider, "shots": [s.model_dump() for s in shots]})
    _mark(project, asset.asset_id, "colour")
    return provider, False


def stage_asr(project: Project, asset, asr: ASRProvider, force: bool = False) -> bool:
    wav = project.resolve(asset.audio_path) if asset.audio_path else None
    if not wav:
        return True
    if not force and _done(project, asset.asset_id, "asr"):
        t = project.load_transcript(asset.asset_id)
        if t and repair_word_timings(t, project.load_silences(asset.asset_id)):
            atomic_write_json(project.analysis_path(f"transcript_{asset.asset_id}.json"), t.model_dump())  # upgrade a cached transcript in place
        return True
    t = asr.transcribe(wav, asset.asset_id, None, silences=project.load_silences(asset.asset_id), duration_ms=asset.duration_ms, sidecar_for=project.resolve(asset.relative_path))
    repair_word_timings(t, project.load_silences(asset.asset_id))
    atomic_write_json(project.analysis_path(f"transcript_{asset.asset_id}.json"), t.model_dump())
    _unmark(project, asset.asset_id, "diar")  # a new transcript needs new speaker turns
    _mark(project, asset.asset_id, "asr")
    return False


def stage_diar(project: Project, asset, force: bool = False) -> tuple[str, bool]:
    """Measure speaker turns and label the transcript's words. Cached; no words means provider 'none'."""
    if not force and _done(project, asset.asset_id, "diar"):
        d = project.load_diarisation(asset.asset_id)
        return (d.provider if d else "none"), True
    t = project.load_transcript(asset.asset_id)
    wav = project.resolve(asset.audio_path) if asset.audio_path else None
    d = Diarisation(asset_id=asset.asset_id)
    if t and not t.is_placeholder and t.words and wav and wav.exists():
        d = diar_mod.diarise(wav, t)
        atomic_write_json(project.analysis_path(f"transcript_{asset.asset_id}.json"), diar_mod.label_words(t, d).model_dump())
    atomic_write_json(project.analysis_path(f"diar_{asset.asset_id}.json"), d.model_dump())
    _mark(project, asset.asset_id, "diar")
    return d.provider, False


def stage_multicam(project: Project, force: bool = False) -> list[MulticamGroup]:
    """Align footage whose audio matches. Project-level (not per asset), keyed by the source hashes."""
    footage = [a for a in project.footage() if a.audio_path]
    signature = "|".join(f"{a.asset_id}:{a.sha256}:{a.duration_ms}:{STAGES['derive']}" for a in footage)
    cached = read_json(project.analysis_path("multicam.json"), {})
    if not force and cached.get("signature") == signature:
        return [MulticamGroup.model_validate(g) for g in cached.get("groups", [])]
    groups = multicam_mod.detect_multicam(project) if len(footage) > 1 else []
    atomic_write_json(project.analysis_path("multicam.json"), {"signature": signature, "groups": [g.model_dump() for g in groups]})
    return groups


def run_analysis(project: Project, progress: Progress | None = None, asr: ASRProvider | None = None, force: bool = False) -> dict:
    prog = progress or (lambda *_: None)
    footage = project.footage()
    if not footage:
        raise ValueError("add at least one video clip before analysing")
    asr = asr or get_asr()
    total = len(footage) * 8 + (2 if len(footage) > 1 else 1)
    step = 0

    def tick(stage: str, msg: str) -> None:
        nonlocal step
        prog(stage, step / total, msg)
        step += 1

    summary: dict = {"assets": {}, "asr": asr.name}
    from ..config import get_settings

    for asset in footage:
        label = asset.original_filename
        if asset.duration_ms > get_settings().max_source_minutes * 60_000:
            raise ValueError(f"{label} is longer than {get_settings().max_source_minutes} minutes")
        tick("derive", f"proxy, thumbnail and audio for {label}")
        asset, _ = stage_derive(project, asset, force)
        tick("audio", f"silence and energy in {label}")
        stage_audio(project, asset, force)
        tick("scenes", f"shot boundaries in {label}")
        stage_scenes(project, asset, force)
        tick("faces", f"subject tracks in {label}")
        stage_faces(project, asset, force)
        tick("shots", f"shot labels and quality in {label}")
        stage_shots(project, asset, force)
        tick("colour", f"colour balance in {label}")
        stage_colour(project, asset, force)
        tick("asr", f"transcribing {label} ({asr.name})")
        stage_asr(project, asset, asr, force)
        tick("diar", f"speaker turns in {label}")
        stage_diar(project, asset, force)
        t = project.load_transcript(asset.asset_id)
        d = project.load_diarisation(asset.asset_id)
        _provider, shots = project.load_shots(asset.asset_id)
        summary["assets"][asset.asset_id] = {"words": len(t.words) if t else 0, "placeholder": bool(t and t.is_placeholder), "scenes": len([x for x in project.load_scenes() if x.asset_id == asset.asset_id]), "faces": len(project.load_faces(asset.asset_id)[1]), "shots": len(shots), "shot_types": sorted({s.shot_type for s in shots}), "speakers": len(d.speakers) if d else 0, "turns": len(d.turns) if d else 0}
    if len(footage) > 1:
        tick("sync", "aligning camera angles by their audio")
        summary["multicam"] = [len(g.cameras) for g in stage_multicam(project, force)]
    prog("candidates", step / total, "ranking candidate moments")
    cands = refresh_candidates(project, Brief())
    summary["candidates"] = len(cands)
    prog("done", 1.0, "analysis complete")
    return summary


def refresh_candidates(project: Project, brief: Brief) -> list:
    """Cheap, pure-CPU re-ranking against a specific brief. Called by analysis and by the planner."""
    per = []
    scenes = project.load_scenes()
    groups = project.load_multicam()
    reference = {g.reference_asset_id for g in groups}
    other_angles = {c.asset_id for g in groups for c in g.cameras} - reference
    for asset in project.footage():
        if asset.asset_id in other_angles:
            continue  # the same moment from another camera must not become a second candidate
        t = project.load_transcript(asset.asset_id)
        if not t:
            continue
        rms = read_json(project.analysis_path(f"rms_{asset.asset_id}.json"), [])
        per.append(build_candidates(asset, t, project.load_silences(asset.asset_id), rms, scenes, brief))
    ranked = rank_all(per)
    atomic_write_json(project.analysis_path("candidate_moments.json"), [c.model_dump() for c in ranked])
    return ranked

"""Media Intelligence pipeline (plan section 8). Every stage is independently runnable, cached and versioned:
if transcription succeeded but a later stage failed, a retry does NOT transcribe again."""
from __future__ import annotations

import threading
from typing import Callable

from ..asr import language as lang_mod, vocabulary as vocab_mod
from ..asr.base import ASRProvider, get_asr, repair_word_timings
from ..core.schemas import Brief, Diarisation, MulticamGroup
from ..core.store import Project, atomic_write_json, project_lock, read_json
from ..media import align as align_mod, audio_class as audio_class_mod, audio_events as audio_events_mod, audio_features, beats as beats_mod, colour as colour_mod, diarisation as diar_mod, faces as faces_mod, ingest, loudness as loudness_mod, multicam as multicam_mod, music_structure, ocr as ocr_mod, scenes as scenes_mod, shots as shots_mod, visual_speaker as speaker_mod, vlm_shots as vlm_mod
from .candidates import build_candidates, rank_all

STAGES = {"derive": "2", "audio": "1", "loudness": "1", "classify": "1", "audio_events": "1", "scenes": "1", "asr": "2", "align": "1", "faces": "3", "beats": "2", "diar": "1", "langid": "1", "shots": "2", "colour": "2", "vlm": "1", "ocr": "1", "active_speaker": "1"}
Progress = Callable[[str, float, str], None]


def _done(project: Project, asset_id: str, stage: str) -> bool:
    with project_lock(project.root):  # manifest updates are read-modify-write across the parallel ASR/proxy threads
        return read_json(project.analysis_path("manifest.json"), {}).get(asset_id, {}).get(stage) == STAGES[stage]


def _mark(project: Project, asset_id: str, stage: str) -> None:
    with project_lock(project.root):
        m = read_json(project.analysis_path("manifest.json"), {})
        m.setdefault(asset_id, {})[stage] = STAGES[stage]
        atomic_write_json(project.analysis_path("manifest.json"), m)


def _unmark(project: Project, asset_id: str, stage: str) -> None:
    """A stage that depends on the transcript must re-run when the transcript is rewritten."""
    with project_lock(project.root):
        m = read_json(project.analysis_path("manifest.json"), {})
        if m.get(asset_id, {}).pop(stage, None) is not None:
            atomic_write_json(project.analysis_path("manifest.json"), m)


def stage_derive(project: Project, asset, force: bool = False, *, skip_audio: bool = False):
    """Proxy, thumbnail, 16 kHz audio. Returns (asset, cached)."""
    if not force and _done(project, asset.asset_id, "derive"):
        return project.asset(asset.asset_id), True
    asset = ingest.build_derivatives(project, asset, force=force, audio=not skip_audio)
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


def stage_loudness(project: Project, asset, force: bool = False) -> tuple[dict, bool]:
    """EBU R128 loudness of an asset's audio (LUFS, true peak, LRA), cached. Missing audio -> provider none."""
    path = project.analysis_path(f"loudness_{asset.asset_id}.json")
    if not force and _done(project, asset.asset_id, "loudness"):
        r = read_json(path, None)
        if r is not None:
            return r, True
    if not asset.audio_path:
        asset, _ = stage_derive(project, asset)
        asset = project.asset(asset.asset_id)
    wav = project.resolve(asset.audio_path) if asset.audio_path else None
    provider, error = "none", ""
    lufs = true_peak = lra = None
    if wav and wav.exists():
        try:
            m = loudness_mod.measure(wav)
            lufs, true_peak, lra, provider = m["lufs"], m["true_peak"], m["lra"], "ebur128"
        except Exception as e:  # noqa: BLE001 - a failed ffmpeg probe degrades honestly, never guesses
            error = f"{type(e).__name__}: {str(e)[:160]}"
    else:
        error = "no audio"
    report = {"asset_id": asset.asset_id, "provider": provider, "lufs": lufs, "true_peak": true_peak,
              "lra": lra, "error": error}
    atomic_write_json(path, report)
    _mark(project, asset.asset_id, "loudness")
    return report, False


def stage_classify(project: Project, asset, force: bool = False) -> tuple[dict, bool]:
    """Speech/music/noise/silence labels per 1 s window. Returns (report, cached); missing audio -> provider none."""
    if not force and _done(project, asset.asset_id, "classify"):
        r = read_json(project.analysis_path(f"audio_class_{asset.asset_id}.json"), None)
        if r is not None:
            return r, True
    wav = project.resolve(asset.audio_path) if asset.audio_path else None
    if wav and wav.exists():
        report = audio_class_mod.classify_windows(wav, asset.duration_ms)
    else:
        report = audio_class_mod.empty_report(asset.duration_ms)
    atomic_write_json(project.analysis_path(f"audio_class_{asset.asset_id}.json"), report)
    _mark(project, asset.asset_id, "classify")
    return report, False


def stage_audio_events(project: Project, asset, force: bool = False) -> tuple[dict, bool]:
    """Breath and lip-smack candidates from broadband bursts. Returns (report, cached); missing audio -> provider none."""
    if not force and _done(project, asset.asset_id, "audio_events"):
        r = read_json(project.analysis_path(f"audio_events_{asset.asset_id}.json"), None)
        if r is not None:
            return r, True
    wav = project.resolve(asset.audio_path) if asset.audio_path else None
    if wav and wav.exists():
        report = audio_events_mod.detect_events(wav, asset.duration_ms)
    else:
        report = audio_events_mod.empty_report(asset.duration_ms)
    atomic_write_json(project.analysis_path(f"audio_events_{asset.asset_id}.json"), report)
    _mark(project, asset.asset_id, "audio_events")
    return report, False


def stage_beats(project: Project, asset, force: bool = False) -> tuple[float, bool]:
    """Music beat grid. Returns (bpm, cached); bpm is 0 when the track has no usable pulse."""
    if not force and _done(project, asset.asset_id, "beats"):
        g = project.load_beats(asset.asset_id)
        return (g.bpm if g else 0.0), True
    asset, _ = stage_derive(project, asset)  # music assets need the decoded WAV too
    wav = project.resolve(asset.audio_path) if asset.audio_path else None
    if not wav:
        return 0.0, True
    grid = music_structure.annotate(wav, beats_mod.detect_beats(wav, asset.asset_id, asset.duration_ms), asset.duration_ms)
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
    _unmark(project, asset.asset_id, "vlm")  # captions are keyed to these shots and keyframes
    _unmark(project, asset.asset_id, "ocr")  # on-screen text is keyed to these shots and keyframes
    _mark(project, asset.asset_id, "scenes")
    return False


def stage_faces(project: Project, asset, force: bool = False) -> tuple[str, bool]:
    """Face/subject tracks. Returns (provider, cached)."""
    if not force and _done(project, asset.asset_id, "faces"):
        return project.load_faces(asset.asset_id)[0], True
    provider, tracks, model = faces_mod.detect_face_tracks(project, asset)
    atomic_write_json(project.analysis_path(f"faces_{asset.asset_id}.json"), {"provider": provider, "tracks": [t.model_dump() for t in tracks], "model": model})
    _unmark(project, asset.asset_id, "shots")  # the shot type is read off the face tracks
    _unmark(project, asset.asset_id, "colour")  # the skin sample is read off the face tracks
    _unmark(project, asset.asset_id, "active_speaker")  # mouth boxes come from the face tracks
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


def stage_asr(project: Project, asset, asr: ASRProvider, force: bool = False, vocabulary: list[str] | None = None) -> bool:
    """Transcribe one asset. `vocabulary` is a hotword hint; passing a different list re-runs a cached transcript,
    None keeps whatever vocabulary the cached transcript was made with."""
    wav = project.resolve(asset.audio_path) if asset.audio_path else None
    if not wav:
        return True
    terms = None if vocabulary is None else vocab_mod.sanitize(vocabulary)
    cached = _done(project, asset.asset_id, "asr")
    if not force and cached and terms is not None:
        t = project.load_transcript(asset.asset_id)
        if t is not None and t.model == "imported":  # imported words are never re-transcribed; just refresh the match report
            rep = read_json(project.analysis_path(f"asr_vocab_{asset.asset_id}.json"), None)
            if not rep or rep.get("terms") != terms:
                atomic_write_json(project.analysis_path(f"asr_vocab_{asset.asset_id}.json"), vocab_mod.report(t, terms, "imported"))
        else:
            rep = read_json(project.analysis_path(f"asr_vocab_{asset.asset_id}.json"), None)
            cached = bool(rep) and rep.get("terms") == terms
    if not force and cached:
        t = project.load_transcript(asset.asset_id)
        if t and repair_word_timings(t, project.load_silences(asset.asset_id)):
            atomic_write_json(project.analysis_path(f"transcript_{asset.asset_id}.json"), t.model_dump())  # upgrade a cached transcript in place
            _unmark(project, asset.asset_id, "align")
            _unmark(project, asset.asset_id, "langid")
        return True
    hint = {"vocabulary": terms} if terms else {}
    t = asr.transcribe(wav, asset.asset_id, None, silences=project.load_silences(asset.asset_id), duration_ms=asset.duration_ms, sidecar_for=project.resolve(asset.relative_path), **hint)
    repair_word_timings(t, project.load_silences(asset.asset_id))
    atomic_write_json(project.analysis_path(f"transcript_{asset.asset_id}.json"), t.model_dump())
    atomic_write_json(project.analysis_path(f"asr_vocab_{asset.asset_id}.json"), vocab_mod.report(t, terms or [], asr.name))
    _unmark(project, asset.asset_id, "align")  # new word times need fresh edge alignment
    _unmark(project, asset.asset_id, "diar")  # a new transcript needs new speaker turns
    _unmark(project, asset.asset_id, "langid")  # and a new language mix
    _mark(project, asset.asset_id, "asr")
    return False


def stage_align(project: Project, asset, force: bool = False) -> tuple[dict, bool]:
    """Snap word edges to measured speech activity (energy VAD). Cached; no real transcript -> provider 'none'."""
    if not force and _done(project, asset.asset_id, "align"):
        r = read_json(project.analysis_path(f"align_{asset.asset_id}.json"), None)
        if r is not None:
            return r, True
    t = project.load_transcript(asset.asset_id)
    wav = project.resolve(asset.audio_path) if asset.audio_path else None
    if t is None or t.is_placeholder or not t.words or not wav or not wav.exists():
        report = {"provider": "none", "words": len(t.words) if t else 0, "regions": 0, "edges_snapped": 0, "words_shifted": 0,
                  "median_shift_ms": 0.0, "max_shift_ms": 0, "median_edge_error_before_ms": None, "median_edge_error_after_ms": None,
                  "silent_words_before": 0, "silent_words": 0}
    else:
        new_t, report = align_mod.align_transcript(wav, t)
        if report["words_shifted"]:
            atomic_write_json(project.analysis_path(f"transcript_{asset.asset_id}.json"), new_t.model_dump())
            _unmark(project, asset.asset_id, "diar")  # speaker turns/labels follow the moved edges
            _unmark(project, asset.asset_id, "langid")  # language spans follow the moved edges
        t = new_t  # use aligned words for event linking below
    # Link breath/lip-smack/emphasis events to nearby words once the transcript exists.
    ev_path = project.analysis_path(f"audio_events_{asset.asset_id}.json")
    ev_report = read_json(ev_path, None)
    if ev_report and t is not None and not t.is_placeholder and t.words:
        linked = audio_events_mod.link_events_to_words(ev_report.get("events", []), t.words)
        ev_report["events"] = linked
        ev_report["words_linked"] = sum(1 for ev in linked if ev.get("word_ids"))
        atomic_write_json(ev_path, ev_report)
    atomic_write_json(project.analysis_path(f"align_{asset.asset_id}.json"), report)
    _mark(project, asset.asset_id, "align")
    return report, False


def stage_diar(project: Project, asset, force: bool = False) -> tuple[str, bool]:
    """Measure speaker turns and label the transcript's words. Cached; no words means provider 'none'."""
    if not force and _done(project, asset.asset_id, "diar"):
        d = project.load_diarisation(asset.asset_id)
        return (d.provider if d else "none"), True
    t = project.load_transcript(asset.asset_id)
    wav = project.resolve(asset.audio_path) if asset.audio_path else None
    d = Diarisation(asset_id=asset.asset_id)
    if t and not t.is_placeholder and t.words and wav and wav.exists():
        # Optional pyannote (P3.4) when a HF token is configured; any failure falls back to MFCC clustering.
        from ..config import get_settings

        token = get_settings().hf_token
        d = diar_mod.diarise_pyannote(wav, t, token) if token else None
        if d is None:
            d = diar_mod.diarise(wav, t)
        atomic_write_json(project.analysis_path(f"transcript_{asset.asset_id}.json"), diar_mod.label_words(t, d).model_dump())
    atomic_write_json(project.analysis_path(f"diar_{asset.asset_id}.json"), d.model_dump())
    _unmark(project, asset.asset_id, "active_speaker")  # turn spans changed
    _mark(project, asset.asset_id, "diar")
    stage_active_speaker(project, asset)  # the visual report needs the new turns; recompute once here
    return d.provider, False


def stage_active_speaker(project: Project, asset, force: bool = False) -> tuple[dict, bool]:
    """Visual active speaker per diarised turn (mouth motion vs audio envelope); cached."""
    if not force and _done(project, asset.asset_id, "active_speaker"):
        r = read_json(project.analysis_path(f"active_speaker_{asset.asset_id}.json"), None)
        if r is not None:
            return r, True
    report = speaker_mod.analyze(project, asset)
    atomic_write_json(project.analysis_path(f"active_speaker_{asset.asset_id}.json"), report)
    _mark(project, asset.asset_id, "active_speaker")
    return report, False


def stage_vlm(project: Project, asset, force: bool = False, provider=None) -> tuple[dict, bool]:
    """Vision-model caption per shot, cached by provider name and keyframe hash. No provider -> provider 'none' with a note."""
    from ..brain.providers.base import get_provider
    from ..config import get_settings

    provider = provider or get_provider(get_settings(), role="vision")
    pname = getattr(provider, "name", "none") or "none"
    path = project.analysis_path(f"vlm_captions_{asset.asset_id}.json")
    if not force and _done(project, asset.asset_id, "vlm"):
        r = read_json(path, None)
        if r is not None and r.get("requested") == pname:
            return r, True
    stage_scenes(project, asset)
    report = vlm_mod.describe_shots(project, asset, provider, force=force)
    _mark(project, asset.asset_id, "vlm")
    return report, False


def stage_ocr(project: Project, asset, force: bool = False, provider=None) -> tuple[dict, bool]:
    """Vision-model on-screen text per shot, cached by provider name and keyframe hash. No provider -> provider 'none' with a note."""
    from ..brain.providers.base import get_provider
    from ..config import get_settings

    provider = provider or get_provider(get_settings(), role="vision")
    pname = getattr(provider, "name", "none") or "none"
    path = project.analysis_path(f"ocr_{asset.asset_id}.json")
    if not force and _done(project, asset.asset_id, "ocr"):
        r = read_json(path, None)
        if r is not None and r.get("requested") == pname:
            return r, True
    stage_scenes(project, asset)
    report = ocr_mod.read_shots(project, asset, provider, force=force)
    _mark(project, asset.asset_id, "ocr")
    return report, False


def stage_langid(project: Project, asset, force: bool = False) -> tuple[dict, bool]:
    """Word-level language mix with code-switch spans (script + Roman-Hindi lexicon); cached."""
    if not force and _done(project, asset.asset_id, "langid"):
        r = read_json(project.analysis_path(f"langid_{asset.asset_id}.json"), None)
        if r is not None:
            return r, True
    t = project.load_transcript(asset.asset_id)
    report = lang_mod.detect(t) if t is not None else {"provider": "none", "placeholder": False, "words": 0, "langs": [],
                                                       "spans": [], "languages": [], "dominant": "und", "share": {},
                                                       "switch_count": 0, "code_switched": False}
    atomic_write_json(project.analysis_path(f"langid_{asset.asset_id}.json"), report)
    _mark(project, asset.asset_id, "langid")
    return report, False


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
    # 13 ticks per asset: the 9 above plus the langid/vlm/ocr/active-speaker tail,
    # which previously ran unticked with the bar frozen on the "diar" fraction (#12).
    total = len(footage) * 13 + (2 if len(footage) > 1 else 1)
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
        tick("derive", f"audio extraction for {label}")
        asset = ingest.ensure_audio(project, asset, force=force)
        bg_error: list[BaseException] = []

        def _audio_and_asr(a=asset):
            try:  # audio features first (ASR reads silences), then transcribe, all while the proxy encodes
                stage_audio(project, a, force)
                stage_loudness(project, a, force)
                stage_classify(project, a, force)
                stage_audio_events(project, a, force)
                stage_asr(project, a, asr, force)
                stage_align(project, a, force)
            except BaseException as e:  # surfaced on the main thread after the proxy/scene work joins
                bg_error.append(e)

        worker = threading.Thread(target=_audio_and_asr, name=f"cutcraft-asr-{asset.asset_id}", daemon=True)
        worker.start()
        tick("audio", f"silence and energy in {label} (parallel with the proxy)")
        tick("asr", f"transcribing {label} ({asr.name}) in parallel with the proxy")
        try:
            tick("derive", f"proxy and thumbnail for {label}")
            asset, _ = stage_derive(project, asset, force, skip_audio=True)
            tick("scenes", f"shot boundaries in {label}")
            stage_scenes(project, asset, force)
            tick("faces", f"subject tracks in {label}")
            stage_faces(project, asset, force)
            tick("shots", f"shot labels and quality in {label}")
            stage_shots(project, asset, force)
            tick("colour", f"colour balance in {label}")
            stage_colour(project, asset, force)
        finally:
            # ASR is usually the long pole: while the join blocks, creep the bar
            # toward the next tick instead of freezing on the colour fraction (#12).
            waited = 0
            while worker.is_alive():
                worker.join(timeout=2.0)
                waited += 2
                if worker.is_alive():
                    creep = (step - 1) / total + (0.9 / total) * (1 - 0.5 ** (waited / 30))
                    prog("asr", creep, f"transcribing {label} ({asr.name})… {waited}s")
        if bg_error:
            raise bg_error[0]
        tick("diar", f"speaker turns in {label}")
        stage_diar(project, asset, force)
        tick("langid", f"language check in {label}")
        lm, _ = stage_langid(project, asset, force)
        tick("vlm", f"shot captions in {label}")
        vr, _ = stage_vlm(project, asset, force)
        tick("ocr", f"text spotting in {label}")
        or_, _ = stage_ocr(project, asset, force)
        tick("active_speaker", f"who is speaking in {label}")
        sr, _ = stage_active_speaker(project, asset, force)
        lr, _ = stage_loudness(project, asset, force)
        t = project.load_transcript(asset.asset_id)
        d = project.load_diarisation(asset.asset_id)
        _provider, shots = project.load_shots(asset.asset_id)
        summary["assets"][asset.asset_id] = {"words": len(t.words) if t else 0, "placeholder": bool(t and t.is_placeholder), "scenes": len([x for x in project.load_scenes() if x.asset_id == asset.asset_id]), "faces": len(project.load_faces(asset.asset_id)[1]), "shots": len(shots), "shot_types": sorted({s.shot_type for s in shots}), "speakers": len(d.speakers) if d else 0, "turns": len(d.turns) if d else 0, "languages": lm.get("languages", []), "code_switched": bool(lm.get("code_switched")), "shot_captions": sum(1 for s in vr.get("shots", []) if s.get("caption")), "ocr_shots": sum(1 for s in or_.get("shots", []) if s.get("text")), "loudness_lufs": lr.get("lufs"), "true_peak": lr.get("true_peak"), "speaker_tracks": len(sr.get("speaker_tracks", {}))}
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

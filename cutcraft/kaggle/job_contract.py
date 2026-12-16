"""Hybrid mode job contract (plan 6.4): the PC packs a small bundle, a Kaggle notebook runs the GPU work statelessly,
the PC validates checksums + schemas before accepting anything. No always-on tunnel needed."""
from __future__ import annotations

import json
import shutil
import tempfile
import time
import zipfile
from pathlib import Path

from ..core.schemas import Brief, Candidate, MediaAsset, Span, Transcript
from ..core.store import Project, atomic_write_json, new_id, read_json, sha256_file


def pack_job(project: Project, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    jid = new_id("job")
    root = Path(tempfile.mkdtemp()) / jid
    (root / "audio").mkdir(parents=True)
    assets = [a for a in project.footage() if a.audio_path]
    if not assets:
        raise ValueError("run local analysis first (it creates the 16 kHz audio the GPU job needs)")
    for a in assets:
        shutil.copy2(project.resolve(a.audio_path), root / "audio" / f"{a.asset_id}.wav")
    (root / "job.json").write_text(json.dumps({"job_id": jid, "project_id": project.id, "created": time.time(), "tasks": ["asr", "candidates"], "schema": "1.0"}, indent=2))
    (root / "media_manifest.json").write_text(json.dumps([a.model_dump() for a in assets], indent=2))
    (root / "model_config.json").write_text(json.dumps({"whisper_model": "large-v3", "language": None}, indent=2))
    sums = {str(p.relative_to(root)).replace("\\", "/"): sha256_file(p) for p in root.rglob("*") if p.is_file()}
    (root / "checksums.json").write_text(json.dumps(sums, indent=2))
    z = out_dir / f"{jid}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in root.rglob("*"):
            if p.is_file():
                zf.write(p, f"{jid}/{p.relative_to(root).as_posix()}")
    shutil.rmtree(root.parent, ignore_errors=True)
    return z


def run_bundle(bundle: Path, out_dir: Path) -> Path:
    """Runs INSIDE the Kaggle notebook. Idempotent: transcripts already in the output folder are reused after a session restart."""
    from ..analysis.candidates import build_candidates, rank_all
    from ..asr.base import get_asr
    from ..config import get_settings
    from ..media import audio_features

    work = Path(tempfile.mkdtemp())
    if bundle.is_file():
        with zipfile.ZipFile(bundle) as zf:
            zf.extractall(work)
        root = next(p for p in work.iterdir() if p.is_dir())
    else:
        root = bundle
    job = json.loads((root / "job.json").read_text())
    sums = json.loads((root / "checksums.json").read_text())
    for rel, h in sums.items():
        if sha256_file(root / rel) != h:
            raise ValueError(f"checksum mismatch in bundle: {rel}")
    assets = [MediaAsset.model_validate(a) for a in json.loads((root / "media_manifest.json").read_text())]
    res = out_dir / f"{job['job_id']}_result"
    res.mkdir(parents=True, exist_ok=True)
    asr = get_asr(get_settings())
    transcripts, silences, rms = {}, {}, {}
    t0 = time.time()
    for a in assets:
        wav = root / "audio" / f"{a.asset_id}.wav"
        cache = res / f"transcript_{a.asset_id}.json"
        silences[a.asset_id] = audio_features.detect_silences(wav)
        rms[a.asset_id] = audio_features.rms_track(wav)
        if cache.exists():
            transcripts[a.asset_id] = Transcript.model_validate_json(cache.read_text())
        else:
            transcripts[a.asset_id] = asr.transcribe(wav, a.asset_id, None, silences=silences[a.asset_id], duration_ms=a.duration_ms)
            cache.write_text(transcripts[a.asset_id].model_dump_json())
    per = [build_candidates(a, transcripts[a.asset_id], silences[a.asset_id], rms[a.asset_id], [], Brief()) for a in assets]
    cands = rank_all(per)
    (res / "analysis.json").write_text(json.dumps({"transcripts": {k: v.model_dump() for k, v in transcripts.items()}, "silences": {k: [s.model_dump() for s in v] for k, v in silences.items()}, "rms": rms}))
    (res / "candidate_moments.json").write_text(json.dumps([c.model_dump() for c in cands]))
    (res / "model_report.json").write_text(json.dumps({"asr": asr.name, "seconds": round(time.time() - t0, 1), "assets": len(assets)}, indent=2))
    (res / "checksums.json").write_text(json.dumps({p.name: sha256_file(p) for p in res.glob("*.json") if p.name != "checksums.json"}, indent=2))
    z = out_dir / f"{job['job_id']}_result.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in res.glob("*.json"):
            zf.write(p, p.name)
    return z


def ingest_result(project: Project, zip_path: Path) -> dict:
    """Validate checksums + schemas, then install. Nothing from a model/remote job is trusted unchecked."""
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
        if "checksums.json" not in names or "analysis.json" not in names:
            raise ValueError("not a CUTCRAFT result bundle")
        sums = json.loads(zf.read("checksums.json"))
        import hashlib

        for n, h in sums.items():
            if hashlib.sha256(zf.read(n)).hexdigest() != h:
                raise ValueError(f"checksum mismatch: {n}")
        an = json.loads(zf.read("analysis.json"))
    known = {a.asset_id for a in project.footage()}
    for aid, t in an["transcripts"].items():
        if aid not in known:
            raise ValueError(f"result references unknown asset {aid}")
        tr = Transcript.model_validate(t)
        atomic_write_json(project.analysis_path(f"transcript_{aid}.json"), tr.model_dump())
        atomic_write_json(project.analysis_path(f"silences_{aid}.json"), [Span.model_validate(s).model_dump() for s in an["silences"].get(aid, [])])
        atomic_write_json(project.analysis_path(f"rms_{aid}.json"), an["rms"].get(aid, []))
        m = read_json(project.analysis_path("manifest.json"), {})
        m.setdefault(aid, {})["asr"] = "1"
        atomic_write_json(project.analysis_path("manifest.json"), m)
    from ..analysis.pipeline import refresh_candidates

    c = refresh_candidates(project, Brief())
    return {"transcripts": len(an["transcripts"]), "candidates": len(c)}

"""Local API. Binds to 127.0.0.1 by default; set CUTCRAFT_TOKEN before exposing it through any tunnel (plan section 14)."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import subprocess
import tempfile
import zipfile
from ipaddress import ip_address
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.background import BackgroundTask
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

from .. import __version__
from .. import sfx as sfx_lib
from ..asr.base import get_asr
from ..brain import planner
from ..brain.providers.base import get_provider
from ..config import Settings, get_settings
from ..core import ops
from ..core.schemas import BrandKit, SCHEMA_VERSION_V3, Transcript, Treatment
from ..core.store import JobDB, PathEscape, Project, Workspace, atomic_write_json, read_json, safe_filename
from ..media import ingest
from ..media.ffmpeg import FFmpegError, run as run_cmd
from ..worker.runner import JobRunner
from ..core.txn import execute_one, plan_diff
from ..events.reducer import reduce_events

UI_DIR = Path(__file__).resolve().parent.parent / "ui"
SERVED = ("assets/proxies/", "assets/thumbnails/", "assets/keyframes/", "assets/music/", "renders/preview/", "renders/final/")


class NoCacheStatic(StaticFiles):
    """Always revalidate UI files (ETag makes that cheap). Without this Chrome may keep running an OLD main.js against a NEW page after an update."""

    async def get_response(self, path, scope):
        r = await super().get_response(path, scope)
        r.headers["Cache-Control"] = "no-cache"
        return r


def _temp_zip(dir: Path | None = None) -> Path:
    """mkstemp leaves its handle open (and the file locked on Windows), so close it right away."""
    fd, name = tempfile.mkstemp(suffix=".zip", dir=dir)
    os.close(fd)
    return Path(name)


def ui_version() -> str:
    """Changes whenever any UI file changes; appended to script/style URLs so a stale cached copy can never be used."""
    h = hashlib.sha1()
    for f in sorted(UI_DIR.rglob("*")):
        if f.is_file():
            st = f.stat()
            h.update(f"{f.relative_to(UI_DIR)}:{st.st_mtime_ns}:{st.st_size}".encode())
    return h.hexdigest()[:10]


class NewProject(BaseModel):
    name: str = Field(default="Untitled", max_length=80)


class OpBody(BaseModel):
    tool: str = Field(max_length=64)
    params: dict = Field(default_factory=dict)


class GenerateBody(BaseModel):
    brief: str = Field(default="", max_length=4000)
    target_duration_s: int | None = None
    aspect: str | None = None


class ReviseBody(BaseModel):
    feedback: str = Field(min_length=1, max_length=600)


class RenderBody(BaseModel):
    kind: str = "preview"
    platform: str | None = Field(default=None, pattern="^(shorts|reels|tiktok|long_form)$")
    start_ms: int = Field(default=0, ge=0)
    end_ms: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _range(self) -> "RenderBody":
        if self.end_ms is not None and self.end_ms <= self.start_ms:
            raise ValueError("end_ms must be after start_ms")
        return self


class ImportBody(BaseModel):
    path: str = Field(max_length=4096)
    role: str = Field(default="footage", max_length=16)


class SfxBody(BaseModel):
    name: str = Field(max_length=80)


class RenameBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class DuplicateBody(BaseModel):
    name: str | None = Field(default=None, max_length=80)


class CheckpointBody(BaseModel):
    label: str = Field(default="checkpoint", max_length=120)


class InstructBody(BaseModel):
    text: str = Field(default="", max_length=4000)
    tags: list[dict] = Field(default_factory=list, max_length=12)
    autonomy: str = Field(default="auto", pattern="^(auto|review_after|review_before)$")
    intent_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_\-]{1,64}$")
    answers: dict[str, str] = Field(default_factory=dict, max_length=20)
    render_kind: str = Field(default="preview", pattern="^(preview|final)$")
    auto_repair: bool | None = None


class ScopeBody(BaseModel):
    tags: list[dict] = Field(default_factory=list, max_length=12)


class RunBody(BaseModel):
    template: str = "shorts_talking_head"
    brief: str = Field(default="", max_length=4000)
    target_duration_s: int | None = Field(default=None, ge=5, le=180)
    aspect: str | None = None
    autonomy: str = Field(default="auto", pattern="^(auto|review_after|review_before)$")
    render_kind: str = Field(default="preview", pattern="^(preview|final)$")


class LockBody(BaseModel):
    scope: dict
    reason: str = Field(default="", max_length=120)


RUN_ID = re.compile(r"^run_[A-Za-z0-9]{8}$")


def _host_name(raw: str) -> str:
    raw = (raw or "").strip().lower()
    if not raw or any(c in raw for c in "/\\@ \t\r\n"):
        return ""
    try:
        return (urlsplit(f"//{raw}").hostname or "").rstrip(".")
    except ValueError:
        return ""


def _host_allowed(host: str, s: Settings, configured: set[str]) -> bool:
    """Host allowlist: stops DNS rebinding while still allowing local names, IP literals and explicit CUTCRAFT_ALLOWED_HOSTS."""
    hostname = _host_name(host)
    if not hostname:
        return False
    if hostname in ("localhost", "127.0.0.1", "::1") or hostname in configured:
        return True
    bound = (s.host or "").strip().lower().strip("[]")
    if bound and bound not in ("0.0.0.0", "::") and hostname == bound:
        return True
    try:
        ip_address(hostname)
        return True
    except ValueError:
        return False


def _same_origin(origin: str, host: str) -> bool:
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.netloc) and parts.netloc.lower() == (host or "").strip().lower()


def create_app(settings: Settings | None = None) -> FastAPI:
    s = settings or get_settings()
    ws = Workspace(s.home)
    db = JobDB(s.home / "cutcraft.db")
    runner = JobRunner(ws, db)
    # ---- agent platform (Phase 0). If PyYAML is missing the studio still works; the run endpoints explain what to install.
    engine = runs_store = registry = director = None
    agents_error = ""
    try:
        from ..agents.registry import get_registry
        from ..runs.engine import Engine
        from ..runs.store import RunStore

        registry = get_registry()
        runs_store = RunStore(s.home / "cutcraft.db")
        engine = Engine(ws, runs_store, registry, s, db, parallel_read_only=os.environ.get("CUTCRAFT_PARALLEL_ANALYSIS", "0") == "1")
        engine.recover()
        from ..orchestrator.director import Director

        director = Director(ws, engine, registry, s, provider_factory=lambda: get_provider(s, role="director"))

        def _instruct_via_director(pid_: str, params: dict, prog) -> dict:
            # Runs on the worker thread: intent interpretation can call an LLM for
            # minutes, so it must not hold the HTTP request open (#11).
            from ..orchestrator.constraints import PlanValidationError
            from ..runs.engine import EngineBusy

            try:
                result = director.instruct(pid_, params.get("text") or "", tags=params.get("tags") or [],
                                           autonomy=params.get("autonomy") or "auto", intent_id=params.get("intent_id"),
                                           answers=params.get("answers"), render_kind=params.get("render_kind"),
                                           auto_repair=params.get("auto_repair"))
                # Cancelled while the LLM interpreted: don't leave the run running (#11).
                jid = params.get("_jid")
                if jid and result.get("run_id") and (db.get(jid) or {}).get("status") == "cancelled":
                    engine.cancel(result["run_id"], "instruction cancelled by user")
                return result
            except PlanValidationError as e:
                raise ValueError("; ".join(e.problems)) from e
            except EngineBusy as e:
                raise ValueError(str(e)) from e

        runner.instruct_fn = _instruct_via_director
    except ImportError as e:
        agents_error = f"agent platform unavailable ({e}). Run: pip install pyyaml"
    app = FastAPI(title="CUTCRAFT", version=__version__)
    app.state.ws, app.state.db, app.state.runner, app.state.settings = ws, db, runner, s
    app.state.engine, app.state.runs, app.state.director = engine, runs_store, director

    allowed_hosts = {_host_name(h) for h in s.allowed_hosts} - {""}
    max_json_bytes = max(1, s.max_json_mb) * 1024 * 1024

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = request.headers.get("host", "")
        if not _host_allowed(host, s, allowed_hosts):
            return JSONResponse({"detail": "host not allowed"}, status_code=403)
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            origin = request.headers.get("origin")
            if origin and not _same_origin(origin, host):
                return JSONResponse({"detail": "cross-origin request blocked"}, status_code=403)
            ctype = request.headers.get("content-type", "")
            cl = request.headers.get("content-length", "")
            if ctype.lower().startswith("application/json") and cl.isdigit() and int(cl) > max_json_bytes:
                return JSONResponse({"detail": "request body is too large"}, status_code=413)
        via_query = False
        if s.token:
            given = request.headers.get("x-cutcraft-token") or request.cookies.get("cc_token")
            q = request.query_params.get("token")
            if not given and q:
                given, via_query = q, True
            if not given or not hmac.compare_digest(given, s.token):
                return JSONResponse({"detail": "token required. Open the link with ?token=... that the launcher printed."}, status_code=401)
        resp = await call_next(request)
        if via_query:
            resp.set_cookie("cc_token", s.token, httponly=True, samesite="strict")
        return resp

    def proj(pid: str) -> Project:
        try:
            return ws.open(pid)
        except (KeyError, PathEscape):
            raise HTTPException(404, "project not found")

    # ---------------------------------------------------------------- system
    @app.get("/api/system")
    def system() -> dict:
        ff = run_cmd([s.ffmpeg, "-version"])
        gpu = None
        try:
            g = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"], capture_output=True, text=True, timeout=3)
            gpu = [x.strip() for x in g.stdout.strip().splitlines()] if g.returncode == 0 and g.stdout.strip() else None
        except Exception:
            pass
        prov = get_provider(s)
        return {"version": __version__, "runtime": s.runtime, "ffmpeg": ff.stdout.splitlines()[0] if ff.returncode == 0 and ff.stdout else None, "gpu": gpu,
                "asr": get_asr(s).name, "llm": prov.name, "llm_is_mock": prov.name.startswith("mock"), "token_required": bool(s.token), "home": str(s.home / "projects"), "import_dirs": [str(p) for p in s.import_dirs]}

    @app.get("/api/profile")
    def style_memory() -> dict:
        """Style memory (plan 3.8), derived from committed revisions on every read and saved to profile.json."""
        from ..learning import notes, refresh

        prof = refresh(ws)
        return {**prof.model_dump(), "notes": notes(prof)}

    # ---------------------------------------------------------------- projects
    @app.get("/api/projects")
    def list_projects() -> list[dict]:
        return ws.list()

    @app.post("/api/projects")
    def create_project(b: NewProject) -> dict:
        p = ws.create(b.name)
        return ws.summary(p.id)

    @app.post("/api/projects/import")
    async def import_project(file: UploadFile = File(...)) -> dict:
        """Restore a project archive made by 'Export project' (a backup, or a project moved from another machine / Kaggle)."""
        tmp = _temp_zip(s.home)
        try:
            size, limit = 0, s.max_upload_mb * 1024 * 1024 * 5
            with open(tmp, "wb") as f:
                while chunk := await file.read(1 << 20):
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(413, "archive is too large")
                    f.write(chunk)
            try:
                p = ws.import_archive(tmp)
            except (ValueError, zipfile.BadZipFile, KeyError) as e:
                raise HTTPException(422, f"cannot import: {e}")
            return ws.summary(p.id)
        finally:
            tmp.unlink(missing_ok=True)

    @app.patch("/api/projects/{pid}")
    def rename_project(pid: str, b: RenameBody) -> dict:
        proj(pid)
        try:
            return ws.rename(pid, b.name)
        except ValueError as e:
            raise HTTPException(422, str(e))

    @app.post("/api/projects/{pid}/duplicate")
    def duplicate_project(pid: str, b: DuplicateBody) -> dict:
        proj(pid)
        return ws.summary(ws.duplicate(pid, b.name).id)

    @app.get("/api/projects/{pid}/usage")
    def usage(pid: str) -> dict:
        proj(pid)
        return {**ws.usage(pid), "summary": ws.summary(pid)}

    @app.post("/api/projects/{pid}/cleanup")
    def cleanup(pid: str) -> dict:
        """Delete preview renders and temp files. Everything removed here is rebuildable; edits and the final export are untouched."""
        proj(pid)
        return {"freed_bytes": ws.cleanup_previews(pid)}

    @app.delete("/api/projects/{pid}")
    def delete_project(pid: str, confirm: str = "") -> dict:
        """Permanent. Removes the footage, proxies, analysis, renders, history and job records of this project - nothing is kept."""
        proj(pid)
        if confirm != pid:
            raise HTTPException(400, "deleting is permanent: pass confirm=<project id>")
        if db.active_for_project(pid) or (runs_store and runs_store.active_run(pid)):
            raise HTTPException(409, "a job is still running for this project. Wait for it to finish, then delete.")
        try:
            freed = ws.delete(pid)
        except OSError as e:
            raise HTTPException(500, str(e))
        db.delete_project(pid)
        if runs_store:
            runs_store.delete_project_runs(pid)
        return {"deleted": pid, "freed_bytes": freed}

    @app.get("/api/projects/{pid}/archive")
    def archive(pid: str):
        p = proj(pid)
        tmp = _temp_zip(s.home)
        ws.archive(pid, tmp)
        return FileResponse(tmp, filename=f"{safe_filename(p.name())}.cutcraft.zip", media_type="application/zip",
                            background=BackgroundTask(lambda: tmp.unlink(missing_ok=True)))

    @app.get("/api/projects/{pid}")
    def get_project(pid: str) -> dict:
        p = proj(pid)
        return {"id": p.id, "name": p.name(), "assets": [a.model_dump() for a in p.assets()], "renders": p.renders(), "jobs": db.for_project(pid, 8)}

    @app.get("/api/projects/{pid}/brand")
    def get_brand(pid: str) -> dict:
        return proj(pid).brand().model_dump()

    @app.put("/api/projects/{pid}/brand")
    def set_brand(pid: str, body: BrandKit) -> dict:
        p = proj(pid)
        p.set_brand(body)
        return body.model_dump()

    @app.get("/api/projects/{pid}/treatment")
    def get_treatment(pid: str) -> dict | None:
        t = proj(pid).load_treatment()
        return t.model_dump() if t else None

    @app.put("/api/projects/{pid}/treatment")
    def set_treatment(pid: str, body: Treatment) -> dict:
        """The user may edit the plan before the story runs (plan 3.1). The project id always comes from the path."""
        p = proj(pid)
        t = body.model_copy(update={"project_id": p.id})
        p.save_treatment(t)
        return t.model_dump()

    # ---------------------------------------------------------------- assets
    @app.post("/api/projects/{pid}/assets")
    async def upload(pid: str, role: str = "footage", file: UploadFile = File(...)) -> dict:
        p = proj(pid)
        if role not in ("footage", "music", "sfx"):
            raise HTTPException(400, "role must be footage, music or sfx")
        name = safe_filename(file.filename or "upload")
        tmp = p.resolve(f"assets/.incoming_{os.getpid()}_{name}")
        limit, size = s.max_upload_mb * 1024 * 1024, 0
        try:
            with open(tmp, "wb") as f:
                while chunk := await file.read(1 << 20):
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(413, f"file is larger than the {s.max_upload_mb} MB limit")
                    f.write(chunk)
            asset = ingest.ingest_file(p, tmp, name, role=role)
        except (ValueError, FFmpegError) as e:
            raise HTTPException(422, str(e))
        finally:
            tmp.unlink(missing_ok=True)
        return asset.model_dump()

    # ---------------------------------------------------------------- sounds + waveforms
    @app.get("/api/sfx")
    def sfx_catalog() -> list[dict]:
        return sfx_lib.catalog()

    @app.post("/api/projects/{pid}/sfx")
    def add_sfx(pid: str, b: SfxBody) -> dict:
        """Materialise a built-in sound into the project (once) so it can be placed on the timeline."""
        p = proj(pid)
        try:
            return sfx_lib.materialise(p, b.name).model_dump()
        except KeyError:
            raise HTTPException(404, "unknown sound")
        except (ValueError, FFmpegError) as e:
            raise HTTPException(500, str(e))

    @app.get("/api/projects/{pid}/assets/{aid}/frame")
    def asset_frame(pid: str, aid: str, t_ms: int = 0, w: int = 192):
        """One filmstrip tile: the frame at source time t_ms, downscaled to width w.

        Cached under assets/frames/ keyed by (asset, second, width) — the timeline
        requests tiles lazily and the browser caches repeats. Source is the proxy
        when present (fast decode), else the original (read server-side only;
        originals themselves are never served)."""
        p = proj(pid)
        try:
            a = p.asset(aid)
        except KeyError:
            raise HTTPException(404, "asset not found")
        if not a.has_video:
            raise HTTPException(422, "asset has no video")
        w = max(48, min(320, int(w)))
        t_ms = max(0, min(int(t_ms), max(0, a.duration_ms - 1)))
        sec = t_ms // 1000
        cache = p.resolve(f"assets/frames/{aid}_{sec}_{w}.jpg")
        if not cache.exists():
            cache.parent.mkdir(parents=True, exist_ok=True)
            src = p.resolve(a.proxy_path or a.relative_path)
            tmp = cache.with_suffix(".part.jpg")
            try:
                from ..media.ffmpeg import ffmpeg

                ffmpeg(["-y", "-ss", f"{sec}", "-i", str(src), "-frames:v", "1",
                        "-vf", f"scale={w}:-2", "-q:v", "4", str(tmp)])
            except FFmpegError as e:
                raise HTTPException(422, str(e))
            tmp.replace(cache)
        return FileResponse(cache, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400, immutable"})

    @app.get("/api/projects/{pid}/waveform/{aid}")
    def waveform(pid: str, aid: str) -> dict:
        """Peak envelope at 50 points per second (0-255), cached. Created lazily for music/sfx assets."""
        p = proj(pid)
        try:
            a = p.asset(aid)
        except KeyError:
            raise HTTPException(404, "asset not found")
        cache = p.analysis_path(f"wavehi_{aid}.json")
        got = read_json(cache)
        if got:
            return got
        if not a.audio_path:
            wav = p.resolve(f"assets/audio/{aid}.wav")
            try:
                from ..media.ffmpeg import ffmpeg
                ffmpeg(["-y", "-i", str(p.resolve(a.relative_path)), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)])
            except FFmpegError as e:
                raise HTTPException(422, str(e))
            a = a.model_copy(update={"audio_path": p.rel(wav)})
            p.put_asset(a)
        import wave as _wave

        import numpy as np
        with _wave.open(str(p.resolve(a.audio_path)), "rb") as w:
            sr = w.getframerate()
            data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        hop = max(1, sr // 50)
        n = data.size // hop
        peaks = np.abs(data[: n * hop]).reshape(n, hop).max(axis=1) if n else np.zeros(1)
        top = float(peaks.max()) or 1.0
        out = {"step_ms": 20, "peaks": [int(round(float(x) / top * 255)) for x in peaks]}
        atomic_write_json(cache, out)
        return out

    @app.post("/api/projects/{pid}/import")
    def import_path(pid: str, b: ImportBody) -> dict:
        """Add a file that already sits on this machine (e.g. a Kaggle input dataset) without uploading it."""
        p = proj(pid)
        src = Path(b.path).expanduser().resolve()
        if not any(src == d.resolve() or d.resolve() in src.parents for d in s.import_dirs):
            raise HTTPException(403, "path is outside the allowed import folders (set CUTCRAFT_IMPORT_DIRS)")
        if not src.is_file():
            raise HTTPException(404, "file not found")
        try:
            return ingest.ingest_file(p, src, src.name, role=b.role, move=False).model_dump()
        except (ValueError, FFmpegError) as e:
            raise HTTPException(422, str(e))

    @app.put("/api/projects/{pid}/assets/{aid}/transcript")
    def put_transcript(pid: str, aid: str, t: Transcript) -> dict:
        p = proj(pid)
        try:
            p.asset(aid)
        except KeyError:
            raise HTTPException(404, "asset not found")
        t = t.model_copy(update={"asset_id": aid, "is_placeholder": False, "model": t.model if t.model != "unknown" else "imported"})
        atomic_write_json(p.analysis_path(f"transcript_{aid}.json"), t.model_dump())
        m = read_json(p.analysis_path("manifest.json"), {})
        ent = m.setdefault(aid, {})
        from ..analysis.pipeline import STAGES
        ent["asr"] = STAGES["asr"]  # mark transcription done so a later analysis never overwrites an imported transcript
        ent.pop("align", None)  # imported words need edge alignment
        ent.pop("diar", None)  # speaker turns belong to the previous transcript
        ent.pop("active_speaker", None)  # visual speaker matches belong to the previous turns
        ent.pop("langid", None)  # language mix belongs to the previous transcript
        atomic_write_json(p.analysis_path("manifest.json"), m)
        planner.refresh_candidates(p, planner.parse_brief(""))
        return {"words": len(t.words)}

    # ---------------------------------------------------------------- analysis
    @app.get("/api/projects/{pid}/analysis")
    def analysis(pid: str) -> dict:
        p = proj(pid)
        low = 0.5
        try:  # the agent platform is optional; keep the studio usable without pyyaml
            from ..agents.registry import get_registry

            low = float(get_registry().get("transcriber").rules.get("low_confidence", low))
        except Exception:
            pass
        return {"transcripts": {k: v.model_dump() for k, v in p.transcripts().items()}, "scenes": [x.model_dump() for x in p.load_scenes()],
                "candidates": [c.model_dump() for c in p.load_candidates()],
                "low_confidence": low,
                "waveforms": {a.asset_id: read_json(p.analysis_path(f"waveform_{a.asset_id}.json"), []) for a in p.footage()}}

    @app.post("/api/projects/{pid}/analyze")
    def analyze(pid: str, force: bool = False) -> dict:
        proj(pid)
        return {"job": runner.submit(pid, "analyze", {"force": force})}

    # ---------------------------------------------------------------- plan + ops
    def _editable_plan(p: Project):
        """Return the plan (legacy view or v3) that the runtime can edit, raising 409 when there is none."""
        try:
            stored = read_json(p.root / "editplan.json")
        except ValueError:
            stored = None
        if isinstance(stored, dict) and stored.get("schema_version") == SCHEMA_VERSION_V3:
            plan = p.plan_v3()
        else:
            try:
                plan = p.plan()
            except ValueError:  # v3-only content has no lossless 1.7 view
                plan = p.plan_v3()
        if plan is None:
            raise HTTPException(409, "no edit yet")
        return plan

    def plan_payload(p: Project) -> dict:
        pl = None
        try:
            pl = p.plan()
        except ValueError:  # v3-only content has no lossless 1.7 view
            pl = p.plan_v3()
        from ..core.ops_v3 import catalog_v3
        result = {"plan": pl.model_dump() if pl else None, "history": p.history(), "checkpoints": p.checkpoints(),
                "tools": [{"tool": t["tool"], "description": t["description"]} for t in ops.catalog()]
                + [{"tool": t["tool"], "description": t["description"]} for t in catalog_v3()]}
        # include v3-only markers in the plan payload (markers are not representable in legacy 1.7 view)
        try:
            stored = read_json(p.root / "editplan.json")
        except ValueError:
            stored = None
        if isinstance(stored, dict) and stored.get("schema_version") == SCHEMA_VERSION_V3:
            v3_plan = p.plan_v3()
            result["plan"]["markers"] = [m.model_dump() for m in v3_plan.markers]
        return result

    @app.get("/api/projects/{pid}/plan")
    def get_plan(pid: str) -> dict:
        return plan_payload(proj(pid))

    @app.post("/api/projects/{pid}/generate")
    def generate(pid: str, b: GenerateBody) -> dict:
        p = proj(pid)
        if not p.footage() or not p.load_candidates():
            raise HTTPException(409, "analyse the footage first")
        return {"job": runner.submit(pid, "generate", b.model_dump())}

    @app.post("/api/projects/{pid}/revise")
    def revise(pid: str, b: ReviseBody) -> dict:
        _editable_plan(proj(pid))  # 409 if there is no plan (robust to v3-only projects)
        return {"job": runner.submit(pid, "revise", b.model_dump())}

    @app.post("/api/projects/{pid}/ops")
    def apply_op(pid: str, b: OpBody) -> dict:
        p = proj(pid)
        plan = _editable_plan(p)
        try:
            new, msg, warnings = execute_one(plan, b.tool, b.params, planner.make_ctx(p, "user"))
        except ops.OpError as e:
            raise HTTPException(422, str(e))
        p.commit_plan(new, msg, "user", {"tool": b.tool, "params": b.params})
        return {"message": msg, "warnings": warnings, **plan_payload(p)}

    @app.post("/api/projects/{pid}/undo")
    def undo(pid: str) -> dict:
        p = proj(pid)
        if p.undo() is None:
            raise HTTPException(409, "nothing to undo")
        return plan_payload(p)

    @app.post("/api/projects/{pid}/redo")
    def redo(pid: str) -> dict:
        p = proj(pid)
        if p.redo() is None:
            raise HTTPException(409, "nothing to redo")
        return plan_payload(p)

    @app.post("/api/projects/{pid}/checkpoints")
    def make_checkpoint(pid: str, b: CheckpointBody) -> dict:
        p = proj(pid)
        try:
            p.checkpoint(b.label[:60])
        except ValueError as e:
            raise HTTPException(409, str(e))
        return plan_payload(p)

    @app.post("/api/projects/{pid}/checkpoints/{cid}/restore")
    def restore(pid: str, cid: str) -> dict:
        p = proj(pid)
        try:
            p.restore_checkpoint(cid)
        except (KeyError, PathEscape):
            raise HTTPException(404, "checkpoint not found")
        return plan_payload(p)

    # ---------------------------------------------------------------- render / jobs / files
    @app.post("/api/projects/{pid}/render")
    def render_(pid: str, b: RenderBody) -> dict:
        _editable_plan(proj(pid))  # 409 if there is nothing to render (robust to v3-only projects)
        return {"job": runner.submit(pid, "render", {"kind": b.kind, "platform": b.platform, "start_ms": b.start_ms, "end_ms": b.end_ms})}

    @app.get("/api/jobs/{jid}")
    def job(jid: str) -> dict:
        j = db.get(jid)
        if not j:
            raise HTTPException(404, "job not found")
        return j

    @app.get("/api/projects/{pid}/jobs")
    def jobs(pid: str) -> list[dict]:
        proj(pid)
        return db.for_project(pid)

    @app.get("/api/projects/{pid}/reports/{rid}")
    def report(pid: str, rid: str) -> Any:
        p = proj(pid)
        r = read_json(p.resolve(f"reports/qc_{safe_filename(rid)}.json"))
        if r is None:
            raise HTTPException(404, "report not found")
        return r

    @app.get("/media/{pid}/{path:path}")
    def media(pid: str, path: str):
        p = proj(pid)
        try:
            f = p.resolve(path)
        except PathEscape:
            raise HTTPException(403, "forbidden")
        rel = p.rel(f) if f.exists() else ""
        if not rel or not any(rel.startswith(x) for x in SERVED) or not f.is_file():
            raise HTTPException(404, "not found")
        return FileResponse(f)

    @app.get("/api/projects/{pid}/bundle")
    def bundle(pid: str):
        p = proj(pid)
        tmp = _temp_zip()
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for rel in ("project.json", "editplan.json", "oplog.jsonl"):
                if (p.root / rel).exists():
                    z.write(p.root / rel, rel)
            for sub in ("analysis", "reports"):
                for f in (p.root / sub).glob("*.json"):
                    z.write(f, f"{sub}/{f.name}")
            finals = sorted((p.root / "renders" / "final").glob("render_*.mp4")) + sorted((p.root / "renders" / "final").glob("*.mp4"))
            if finals:
                z.write(finals[-1], f"final/{finals[-1].name}")
        return FileResponse(tmp, filename=f"{safe_filename(p.name())}_project.zip", media_type="application/zip")

    # ---------------------------------------------------------------- agent platform
    def need_engine():
        if engine is None:
            raise HTTPException(503, agents_error or "the agent platform is not available")
        return engine

    def run_or_404(rid: str) -> dict:
        r = runs_store.get_run(rid) if runs_store and RUN_ID.match(rid) else None
        if r is None:
            raise HTTPException(404, "run not found")
        return r

    @app.get("/api/agents")
    def agents() -> dict:
        need_engine()
        from ..orchestrator.master import list_templates

        return {"agents": registry.capability_map(s), "templates": list_templates()}

    @app.get("/api/tools")
    def tools_catalog() -> list[dict]:
        from ..tools.registry import catalog

        return catalog()


    # ---------------------------------------------------------------- intent, instructions, QA, versions (Phase 1)
    @app.post("/api/projects/{pid}/instruct")
    def instruct(pid: str, b: InstructBody) -> dict:
        # Async (#11): validation happens here (fast, same status codes as before);
        # intent interpretation + run creation run on the worker queue and the
        # result lands in the job row, polled via GET /api/jobs/{jid}.
        need_engine()
        p = proj(pid)
        if not p.footage():
            raise HTTPException(409, "add at least one video before giving instructions")
        return {"job": runner.submit(pid, "instruct", b.model_dump())}

    @app.post("/api/jobs/{jid}/cancel")
    def cancel_job(jid: str) -> dict:
        j = db.get(jid)
        if not j:
            raise HTTPException(404, "job not found")
        if not db.cancel(jid):
            raise HTTPException(409, f"job already {j['status']}")
        return db.get(jid) or j

    @app.post("/api/projects/{pid}/scope/resolve")
    def scope_resolve(pid: str, b: ScopeBody) -> dict:
        from ..intent.scope import resolve_tags

        p = proj(pid)
        r = resolve_tags(p.plan(), b.tags, p.transcripts())
        return {"scope": r.scope.model_dump(), "clip_ids": r.clip_ids, "label": r.label, "warnings": r.warnings}

    @app.get("/api/projects/{pid}/intent")
    def get_intent(pid: str) -> dict:
        from ..intent import ledger as L

        p = proj(pid)
        spec = L.latest_intent(p)
        return {"intent": spec.model_dump() if spec else None, "ledger": [r.model_dump() for r in L.load_ledger(p)]}

    @app.delete("/api/projects/{pid}/ledger/{req_id}")
    def drop_requirement(pid: str, req_id: str) -> dict:
        from ..intent import ledger as L

        p = proj(pid)
        led = L.load_ledger(p)
        if not any(r.id == req_id for r in led):
            raise HTTPException(404, "no such requirement")
        L.save_ledger(p, L.merge_ledger(led, [], [req_id]))
        return {"removed": req_id}

    @app.get("/api/projects/{pid}/qa")
    def latest_qa(pid: str) -> dict:
        p = proj(pid)
        # Two QC writers exist: qc/checks.py writes reports/qc_<id>.json and
        # qa/suite.py writes reports/qa_<id>.json — accept both, newest first.
        files = sorted(
            list((p.root / "reports").glob("qc_*.json")) + list((p.root / "reports").glob("qa_*.json")),
            key=lambda f: f.stat().st_mtime, reverse=True,
        )
        if not files:
            raise HTTPException(404, "no QA report yet")
        return read_json(files[0])

    @app.get("/api/projects/{pid}/qa/{render_id}")
    def qa_report(pid: str, render_id: str) -> dict:
        p = proj(pid)
        if not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", render_id):
            raise HTTPException(404, "no such report")
        d = read_json(p.root / "reports" / f"qc_{render_id}.json") or read_json(p.root / "reports" / f"qa_{render_id}.json")
        if not d:
            raise HTTPException(404, "no QA report for that render")
        return d

    @app.get("/api/projects/{pid}/review")
    def latest_review(pid: str) -> dict:
        """The Reviewer's latest scorecard (plan 3.6): scores per dimension plus defects mapped to agents."""
        p = proj(pid)
        files = sorted((p.root / "reports").glob("review_*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
        if not files:
            raise HTTPException(404, "no review yet")
        return read_json(files[0])

    @app.get("/api/projects/{pid}/versions")
    def versions(pid: str) -> list[dict]:
        from ..core.versions import list_versions

        return list_versions(proj(pid))

    @app.get("/api/projects/{pid}/versions/compare")
    def versions_compare(pid: str, a: int, b: int) -> dict:
        from ..core.versions import compare_versions

        try:
            return compare_versions(proj(pid), a, b)
        except KeyError:
            raise HTTPException(404, "unknown revision")

    @app.post("/api/projects/{pid}/versions/{rev}/restore")
    def versions_restore(pid: str, rev: int) -> dict:
        from ..core.versions import restore_version

        p = proj(pid)
        if runs_store and runs_store.active_run(pid):
            raise HTTPException(409, "a run is in progress: pause or cancel it before restoring a version")
        try:
            plan = restore_version(p, rev)
        except KeyError:
            raise HTTPException(404, "unknown revision")
        return {"revision": plan.revision, "restored_from": rev}

    @app.post("/api/projects/{pid}/runs")
    def start_run(pid: str, b: RunBody) -> dict:
        from ..orchestrator.constraints import PlanValidationError
        from ..orchestrator.master import build_run
        from ..runs.engine import EngineBusy

        eng = need_engine()
        p = proj(pid)
        if not p.footage():
            raise HTTPException(409, "add at least one video before starting an edit")
        try:
            rp = build_run(p, registry, s, template=b.template, autonomy=b.autonomy, brief=b.brief, target_duration_s=b.target_duration_s, aspect=b.aspect, render_kind=b.render_kind)
            rid = eng.start(pid, rp, {"brief": b.brief, "target_duration_s": b.target_duration_s, "aspect": b.aspect})
        except PlanValidationError as e:
            raise HTTPException(422, "invalid workflow: " + "; ".join(e.problems))
        except EngineBusy as e:
            raise HTTPException(409, str(e))
        return {"run_id": rid}

    @app.get("/api/projects/{pid}/runs")
    def project_runs(pid: str) -> list[dict]:
        need_engine()
        proj(pid)
        return [{**{k: r[k] for k in ("id", "status", "template", "autonomy", "verdict", "created", "updated", "base_revision", "result_revision")},
                 "mode": (r.get("intent") or {}).get("mode", "create"), "cycle": (r.get("intent") or {}).get("cycle", 0), "parent_run_id": (r.get("intent") or {}).get("parent_run_id")}
                for r in runs_store.runs_for_project(pid)]

    @app.get("/api/runs/{rid}")
    def get_run(rid: str) -> dict:
        need_engine()
        run_or_404(rid)
        return runs_store.snapshot(rid)

    @app.get("/api/runs/{rid}/log")
    def run_log(rid: str, after: int = 0) -> dict:
        need_engine()
        run_or_404(rid)
        ev = runs_store.events(rid, after, 2000)
        return {"events": ev, "view": reduce_events(runs_store.events(rid, 0, 100000))}

    @app.get("/api/runs/{rid}/events")
    def run_events(rid: str, request: Request, after: int = 0):
        """Server-Sent Events. Reconnects resume from Last-Event-ID, so a dropped connection never loses or repeats an event."""
        need_engine()
        run_or_404(rid)
        last = int(request.headers.get("last-event-id") or after or 0)

        def gen():
            nonlocal last
            yield "retry: 1500\n\n"
            idle = 0
            while True:
                batch = runs_store.events(rid, last, 200)
                for e in batch:
                    last = e["seq"]
                    yield f"id: {e['seq']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n"
                if batch:
                    idle = 0
                    continue
                r = runs_store.get_run(rid)
                if r is None or r["status"] in ("completed", "failed", "cancelled"):
                    yield "event: end\ndata: {}\n\n"
                    return
                runs_store.wait_events(rid, last, 5.0)
                idle += 1
                if idle % 3 == 0:
                    yield ": keepalive\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    def control(rid: str, fn, *a):
        eng = need_engine()
        run_or_404(rid)
        try:
            r = getattr(eng, fn)(rid, *a)
        except ValueError as e:
            raise HTTPException(409, str(e))
        return {"ok": True, "result": r}

    @app.post("/api/runs/{rid}/pause")
    def run_pause(rid: str) -> dict:
        return control(rid, "pause")

    @app.post("/api/runs/{rid}/resume")
    def run_resume(rid: str) -> dict:
        return control(rid, "resume")

    @app.post("/api/runs/{rid}/cancel")
    def run_cancel(rid: str) -> dict:
        return control(rid, "cancel")

    @app.post("/api/runs/{rid}/tasks/{tid}/{action}")
    def task_action(rid: str, tid: str, action: str) -> dict:
        if action not in ("skip", "retry", "approve", "reject", "revert"):
            raise HTTPException(404, "unknown action")
        return control(rid, {"revert": "revert_task"}.get(action, action), tid)

    @app.post("/api/projects/{pid}/locks")
    def add_lock(pid: str, b: LockBody) -> dict:
        p = proj(pid)
        plan = _editable_plan(p)
        try:
            new, msg, _w = execute_one(plan, "add_lock", {"scope": b.scope, "reason": b.reason}, planner.make_ctx(p, "user"))
        except ops.OpError as e:
            raise HTTPException(422, str(e))
        p.commit_plan(new, msg, "user", {"tool": "add_lock"})
        return plan_payload(p)

    @app.delete("/api/projects/{pid}/locks/{lid}")
    def remove_lock(pid: str, lid: str) -> dict:
        p = proj(pid)
        plan = _editable_plan(p)
        try:
            new, msg, _w = execute_one(plan, "remove_lock", {"lock_id": lid}, planner.make_ctx(p, "user"))
        except ops.OpError as e:
            raise HTTPException(404, str(e))
        p.commit_plan(new, msg, "user", {"tool": "remove_lock"})
        return plan_payload(p)

    @app.post("/api/projects/{pid}/feedback")
    def log_feedback(pid: str, b: dict) -> dict:
        """Record user feedback on an AI edit: acceptance, rejection, re-roll, free-text comment.
        Used by the learning flywheel (R2.9)."""
        p = proj(pid)
        entry = p.log_feedback(
            label=b.get("label", "feedback"),
            actor=b.get("actor", "user"),
            op=b.get("op"),
            meta=b.get("meta"),
        )
        return {"ok": True, "entry": entry}

    @app.get("/api/projects/{pid}/feedback")
    def list_feedback(pid: str) -> dict:
        """Read all feedback entries (for the learning flywheel / profile derivation)."""
        p = proj(pid)
        return {"feedback": p.feedback()}

    @app.get("/api/projects/{pid}/profile")
    def project_profile(pid: str) -> dict:
        """Derive the learning profile from feedback: acceptance rates, common corrections,
        tuning effort. Used by R2.9 mining and UI panels."""
        p = proj(pid)
        return p.profile()

    @app.get("/api/projects/{pid}/markers")
    def list_markers(pid: str) -> dict:
        p = proj(pid)
        plan = _editable_plan(p)
        markers = getattr(plan, "markers", [])
        return {"markers": [m.model_dump() for m in markers]}

    @app.post("/api/projects/{pid}/markers")
    def add_marker(pid: str, b: dict) -> dict:
        p = proj(pid)
        plan = _editable_plan(p)
        params = {"t_ms": b.get("t_ms"), "label": b.get("label", ""), "kind": b.get("kind", "user")}
        try:
            new, msg, _w = execute_one(plan, "add_marker", params, planner.make_ctx(p, "user"))
        except ops.OpError as e:
            raise HTTPException(422, str(e))
        p.commit_plan(new, msg, "user", {"tool": "add_marker"})
        return plan_payload(p)

    @app.delete("/api/projects/{pid}/markers/{mid}")
    def remove_marker(pid: str, mid: str) -> dict:
        p = proj(pid)
        plan = _editable_plan(p)
        try:
            new, msg, _w = execute_one(plan, "remove_marker", {"marker_id": mid}, planner.make_ctx(p, "user"))
        except ops.OpError as e:
            raise HTTPException(404, str(e))
        p.commit_plan(new, msg, "user", {"tool": "remove_marker"})
        return plan_payload(p)

    def _index_html() -> str:
        # Prefer the built Vue app (ui/dist) when present; fall back to the source entry.
        dist_index = UI_DIR / "dist" / "index.html"
        src = dist_index if dist_index.exists() else UI_DIR / "index.html"
        return src.read_text(encoding="utf-8")

    @app.get("/")
    def index() -> Response:
        v = ui_version()
        html = _index_html()
        html = re.sub(r'(/static/[^"\']+\.(?:js|css))(["\'])', rf"\1?v={v}\2", html)
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    @app.get("/projects/{pid}")
    def editor_index(pid: str) -> Response:
        # SPA fallback so direct navigation/refresh on an editor URL works same-origin.
        return index()

    app.mount("/static", NoCacheStatic(directory=UI_DIR), name="static")
    return app

"""Project folder = source of truth (Phase 1 plan 7.3). Originals are immutable; everything else is rebuildable.

    workspace/projects/<id>/
        project.json  editplan.json  oplog.jsonl
        assets/{originals,proxies,audio,thumbnails,keyframes,music}
        analysis/*.json   renders/{preview,final}   reports/   history/   checkpoints/
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import zipfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterator

from ..config import get_settings
from .migrations import is_v3_schema, legacy_from_v3, migrate_plan, migrate_plan_v3
from .schemas import (
    AdjustmentItem, BeatGrid, BrandKit, Candidate, ClipItem, Diarisation, EditPlan, EditPlanV3,
    FaceTrack, GraphicItem, MediaAsset, MulticamGroup, Provenance, SCHEMA_VERSION,
    SCHEMA_VERSION_V3, Scene, ShotColour, ShotInfo, Span, SoundTrackItem, Transform, Transcript,
    Treatment,
)

ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SUBDIRS = [
    "assets/originals", "assets/proxies", "assets/audio", "assets/thumbnails", "assets/keyframes",
    "assets/music", "analysis", "renders/preview", "renders/final", "reports", "history", "checkpoints", "intent",
]


class PathEscape(ValueError):
    pass


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _append_jsonl(path: Path, obj: Any) -> None:
    """Append one JSON line; repair a torn trailing line first so a crash never corrupts the next entry."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
    with open(path, "a+b") as f:
        f.seek(0, os.SEEK_END)
        if f.tell() > 0:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                line = b"\n" + line
        f.write(line)
        f.flush()
        os.fsync(f.fileno())


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def safe_filename(name: str) -> str:
    name = os.path.basename(name.replace("\\", "/"))
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .") or "file"
    return name[:120]


_PROJECT_LOCKS: dict[str, threading.RLock] = {}
_PL_GUARD = threading.Lock()


def project_lock(root: Path) -> threading.RLock:
    with _PL_GUARD:
        return _PROJECT_LOCKS.setdefault(str(root), threading.RLock())


class Project:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.id = self.root.name
        self._lock = project_lock(self.root)  # shared by every Project object for this folder

    # ---- paths
    def resolve(self, rel: str | Path) -> Path:
        p = (self.root / rel).resolve()
        if p != self.root and self.root not in p.parents:
            raise PathEscape(f"path escapes project: {rel}")
        return p

    def rel(self, p: Path) -> str:
        return p.resolve().relative_to(self.root).as_posix()

    # ---- meta
    def meta(self) -> dict:
        return read_json(self.root / "project.json", {})

    def save_meta(self, meta: dict) -> None:
        atomic_write_json(self.root / "project.json", meta)

    def name(self) -> str:
        return self.meta().get("name", self.id)

    def brand(self) -> BrandKit:
        """Brand kit for graphics. Defaults (Arial, white/yellow) when the user has not set one."""
        return BrandKit.model_validate(self.meta().get("brand") or {})

    def set_brand(self, brand: BrandKit) -> None:
        with self._lock:
            meta = self.meta()
            meta["brand"] = brand.model_dump()
            self.save_meta(meta)

    # ---- assets
    def assets(self) -> list[MediaAsset]:
        return [MediaAsset.model_validate(a) for a in self.meta().get("assets", [])]

    def asset(self, asset_id: str) -> MediaAsset:
        for a in self.assets():
            if a.asset_id == asset_id:
                return a
        raise KeyError(f"unknown asset {asset_id}")

    def put_asset(self, asset: MediaAsset) -> None:
        with self._lock:
            meta = self.meta()
            lst = [a for a in meta.get("assets", []) if a["asset_id"] != asset.asset_id]
            lst.append(asset.model_dump())
            meta["assets"] = lst
            self.save_meta(meta)

    def footage(self) -> list[MediaAsset]:
        return [a for a in self.assets() if a.role == "footage"]

    # ---- analysis artefacts (versioned, individually cacheable)
    def analysis_path(self, name: str) -> Path:
        return self.root / "analysis" / name

    def load_transcript(self, asset_id: str) -> Transcript | None:
        d = read_json(self.analysis_path(f"transcript_{asset_id}.json"))
        return Transcript.model_validate(d) if d else None

    def load_beats(self, asset_id: str) -> BeatGrid | None:
        d = read_json(self.analysis_path(f"beats_{asset_id}.json"))
        return BeatGrid.model_validate(d) if d else None

    def load_diarisation(self, asset_id: str) -> Diarisation | None:
        d = read_json(self.analysis_path(f"diar_{asset_id}.json"))
        return Diarisation.model_validate(d) if d else None

    def load_multicam(self) -> list[MulticamGroup]:
        d = read_json(self.analysis_path("multicam.json"), {})
        return [MulticamGroup.model_validate(g) for g in d.get("groups", [])]

    def transcripts(self) -> dict[str, Transcript]:
        out = {}
        for a in self.footage():
            t = self.load_transcript(a.asset_id)
            if t:
                out[a.asset_id] = t
        return out

    def load_candidates(self) -> list[Candidate]:
        return [Candidate.model_validate(c) for c in read_json(self.analysis_path("candidate_moments.json"), [])]

    def load_treatment(self) -> Treatment | None:
        """The saved plan behind the edit. None when absent or written by a schema this build cannot open."""
        d = read_json(self.root / "treatment.json")
        if not d or d.get("schema_version") != SCHEMA_VERSION:
            return None
        return Treatment.model_validate(d)

    def save_treatment(self, treatment: Treatment) -> None:
        """Stamp the current schema so a hand-edited file cannot hide itself from load_treatment."""
        atomic_write_json(self.root / "treatment.json", treatment.model_copy(update={"schema_version": SCHEMA_VERSION}).model_dump())

    def load_faces(self, asset_id: str) -> tuple[str, list[FaceTrack]]:
        d = read_json(self.analysis_path(f"faces_{asset_id}.json"), {})
        return d.get("provider", "none"), [FaceTrack.model_validate(t) for t in d.get("tracks", [])]

    def load_scenes(self) -> list[Scene]:
        return [Scene.model_validate(s) for s in read_json(self.analysis_path("scene_index.json"), [])]

    def load_shots(self, asset_id: str) -> tuple[str, list[ShotInfo]]:
        d = read_json(self.analysis_path(f"shots_{asset_id}.json"), {})
        return d.get("provider", "none"), [ShotInfo.model_validate(s) for s in d.get("shots", [])]

    def load_colour(self, asset_id: str) -> tuple[str, list[ShotColour]]:
        d = read_json(self.analysis_path(f"colour_{asset_id}.json"), {})
        return d.get("provider", "none"), [ShotColour.model_validate(s) for s in d.get("shots", [])]

    def load_silences(self, asset_id: str) -> list[Span]:
        return [Span.model_validate(s) for s in read_json(self.analysis_path(f"silences_{asset_id}.json"), [])]

    # ---- edit plan + undo history
    def _migrate_to_v3(self, d: dict) -> dict:
        out, changed = migrate_plan_v3(d)
        if changed:
            bak = self.root / "editplan.pre-3.0.bak.json"
            if not bak.exists():
                shutil.copy2(self.root / "editplan.json", bak)
            atomic_write_json(self.root / "editplan.json", out)
        return out

    def _synced_plan_doc(self) -> dict | None:
        """History index is the commit point. If a crash happened after it moved but before editplan.json was
        replaced, rebuild editplan.json from that revision's snapshot before reading."""
        path = self.root / "editplan.json"
        try:
            d = read_json(path)
        except (ValueError, OSError):
            d = None
        h = self._hist()
        entries = h.get("entries") or []
        cur = h.get("cursor", -1)
        if 0 <= cur < len(entries):
            e = entries[cur]
            if not isinstance(d, dict) or d.get("revision") != e["rev"]:
                snap = read_json(self.root / "history" / e["file"], None)
                if isinstance(snap, dict):
                    atomic_write_json(path, snap)
                    return snap
        return d if isinstance(d, dict) else None

    def plan_v3(self) -> EditPlanV3 | None:
        """Load (and on first read migrate + back up, then persist) the plan as v3. Independent of the flag."""
        d = self._synced_plan_doc()
        if not d:
            return None
        if d.get("schema_version") != SCHEMA_VERSION_V3:
            d = self._migrate_to_v3(d)
        return EditPlanV3.model_validate(d)

    def plan(self) -> EditPlan | None:
        """Legacy 1.7 view for the existing API/ops/agents. With CUTCRAFT_PLAN_V3=1 (the default) a legacy file is
        migrated to v3 on first read; a stored v3 file is always shown through the lossless 1.7 compatibility view.
        With CUTCRAFT_PLAN_V3=0 legacy 1.7 plans are read directly without migration."""
        d = self._synced_plan_doc()
        if not d:
            return None
        if is_v3_schema(d.get("schema_version")):
            if d.get("schema_version") != SCHEMA_VERSION_V3:
                d = self._migrate_to_v3(d)
            return EditPlan.model_validate(legacy_from_v3(d))
        if get_settings().plan_v3:
            d = self._migrate_to_v3(d)
            return EditPlan.model_validate(legacy_from_v3(d))
        d, changed = migrate_plan(d)
        if changed:  # back up the old file once, then persist the migrated plan
            bak = self.root / f"editplan.pre-{SCHEMA_VERSION}.bak.json"
            if not bak.exists():
                shutil.copy2(self.root / "editplan.json", bak)
            atomic_write_json(self.root / "editplan.json", d)
        return EditPlan.model_validate(d)

    def load_snapshot(self, fname: str) -> EditPlan:
        d = read_json(self.root / "history" / fname)
        if is_v3_schema(d.get("schema_version")):
            d, _ = migrate_plan_v3(d)
            return EditPlan.model_validate(legacy_from_v3(d))
        d, _ = migrate_plan(d)
        return EditPlan.model_validate(d)

    def _hist(self) -> dict:
        return read_json(self.root / "history" / "index.json", {"cursor": -1, "entries": []})

    def commit_plan(self, plan: EditPlan | EditPlanV3, label: str, actor: str, op: dict | None = None,
                    meta: dict | None = None) -> EditPlan | EditPlanV3:
        """Persist a new revision. Truncates any redo tail, appends to oplog.jsonl. With CUTCRAFT_PLAN_V3=1 (the
        default) a legacy EditPlan is stored as v3 and the legacy view is returned so existing callers/APIs do not
        change."""
        legacy_in = isinstance(plan, EditPlan)
        with self._lock:
            h = self._hist()
            keep = h["entries"][: h["cursor"] + 1]
            if legacy_in and get_settings().plan_v3:
                plan = EditPlanV3.model_validate(migrate_plan_v3(plan.model_dump())[0])
            plan = plan.model_copy(update={"revision": (keep[-1]["rev"] + 1) if keep else 1})
            fname = f"{plan.revision:05d}.json"
            doc = plan.model_dump()
            # Snapshot -> oplog -> history index (commit point) -> editplan view. A crash before the index leaves
            # an unreferenced snapshot/oplog tail; a crash after it heals from the snapshot on next read.
            atomic_write_json(self.root / "history" / fname, doc)
            entry = {"rev": plan.revision, "file": fname, "label": label, "actor": actor, "ts": time.time(), **(meta or {})}
            _append_jsonl(self.root / "oplog.jsonl", {"rev": plan.revision, "label": label, "actor": actor, "op": op, "ts": time.time(), **(meta or {})})
            keep.append(entry)
            h = {"cursor": len(keep) - 1, "entries": keep}
            atomic_write_json(self.root / "history" / "index.json", h)
            atomic_write_json(self.root / "editplan.json", doc)
            if legacy_in and isinstance(plan, EditPlanV3):
                return EditPlan.model_validate(legacy_from_v3(doc))
            return plan

    # ------------------------------------------------------------------ feedback logging (R2.5 learning flywheel)
    def log_feedback(self, label: str, actor: str, op: dict | None = None,
                     meta: dict | None = None) -> dict:
        """Record user feedback on an AI edit: acceptance, rejection, re-roll, free-text comment.
        Appends to feedback.jsonl for the learning flywheel."""
        entry = {"label": label, "actor": actor, "ts": time.time(),
                 **(op or {}), **(meta or {})}
        _append_jsonl(self.root / "feedback.jsonl", entry)
        return entry

    def feedback(self) -> list[dict]:
        """Read all feedback entries (for the learning flywheel / profile derivation)."""
        p = self.root / "feedback.jsonl"
        if not p.exists():
            return []
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
        return out

    def profile(self) -> dict:
        """Derive the learning profile from feedback: per-op acceptance rates, common corrections,
        and tuning-effort trends. Used by R2.9 mining."""
        fb = self.feedback()
        total = len(fb)
        if total == 0:
            return {"revisions": 0, "accept_rate": None, "reject_rate": None,
                    "common_corrections": [], "tuning_effort": None}
        accepted = sum(1 for f in fb if f.get("accepted"))
        rejected = sum(1 for f in fb if f.get("rejected"))
        corrections: dict[str, int] = {}
        for f in fb:
            if f.get("correction"):
                corrections[f["correction"]] = corrections.get(f["correction"], 0) + 1
        common = sorted(corrections.items(), key=lambda kv: -kv[1])[:10]
        return {
            "revisions": total,
            "accept_rate": accepted / total,
            "reject_rate": rejected / total,
            "common_corrections": [{"correction": k, "count": v} for k, v in common],
            "tuning_effort": rejected / total if total else 0,
        }


    def _move(self, delta: int) -> EditPlan | None:
        with self._lock:
            h = self._hist()
            c = h["cursor"] + delta
            if c < 0 or c >= len(h["entries"]):
                return None
            h["cursor"] = c
            d = read_json(self.root / "history" / h["entries"][c]["file"])
            if is_v3_schema(d.get("schema_version")):
                d, _ = migrate_plan_v3(d)
                shared = EditPlanV3.model_validate(d)
                try:
                    view = EditPlan.model_validate(legacy_from_v3(shared))
                except ValueError:
                    # v3-only content (transforms, provenance, keyframes, etc.) can't be shown
                    # in the legacy 1.7 view; strip v3-only fields for the compat view.
                    safe = shared.model_copy(deep=True)
                    safe.markers = []
                    for t in safe.tracks:
                        for it in t.items:
                            if isinstance(it, ClipItem):
                                it.transform = Transform()
                                it.volume = 1.0
                                it.speed_curve = None
                                it.color_keys = {}
                                it.provenance = Provenance()
                            elif isinstance(it, GraphicItem):
                                it.template = ""
                                it.image_asset_id = None
                                it.shape = None
                                it.params = {}
                                it.animation_ease = "linear"
                                it.provenance = Provenance()
                            elif isinstance(it, SoundTrackItem):
                                it.volume = 1.0
                                it.ducking_depth_db = -12.0
                                it.ducking_envelope = []
                                it.provenance = Provenance()
                            elif isinstance(it, AdjustmentItem):
                                it.provenance = Provenance()
                    view = EditPlan.model_validate(legacy_from_v3(safe))
                doc = shared.model_dump()
            else:
                doc, _ = migrate_plan(d)
                view = EditPlan.model_validate(doc)
                if get_settings().plan_v3:  # keep editplan.json on v3 while the flag is on
                    doc = migrate_plan_v3(doc)[0]
            atomic_write_json(self.root / "history" / "index.json", h)
            atomic_write_json(self.root / "editplan.json", doc)
            return view

    def undo(self) -> EditPlan | None:
        return self._move(-1)

    def redo(self) -> EditPlan | None:
        return self._move(+1)

    def revision_plan(self, rev: int) -> EditPlan | None:
        for e in self._hist()["entries"]:
            if e["rev"] == rev:
                return self.load_snapshot(e["file"])
        return None

    def current_revision(self) -> int:
        h = self._hist()
        return h["entries"][h["cursor"]]["rev"] if h["cursor"] >= 0 else 0

    def history(self) -> dict:
        h = self._hist()
        return {"cursor": h["cursor"], "entries": h["entries"], "can_undo": h["cursor"] > 0, "can_redo": h["cursor"] < len(h["entries"]) - 1}

    def checkpoint(self, label: str) -> str:
        h = self._hist()
        if h["cursor"] < 0:
            raise ValueError("nothing to checkpoint yet")
        cid = new_id("ckpt")
        atomic_write_json(self.root / "checkpoints" / f"{cid}.json", {"id": cid, "label": label, "cursor": h["cursor"], "rev": h["entries"][h["cursor"]]["rev"], "ts": time.time()})
        return cid

    def checkpoints(self) -> list[dict]:
        d = self.root / "checkpoints"
        return sorted((read_json(p) for p in d.glob("ckpt_*.json")), key=lambda c: c["ts"])

    def restore_checkpoint(self, cid: str) -> EditPlan:
        if not ID_RE.match(cid):
            raise PathEscape("bad checkpoint id")
        ck = read_json(self.root / "checkpoints" / f"{cid}.json")
        if not ck:
            raise KeyError(cid)
        with self._lock:
            h = self._hist()
            plan = self.load_snapshot(h["entries"][ck["cursor"]]["file"])
            return self.commit_plan(plan, f"restore checkpoint: {ck['label']}", "user", {"restore": cid})

    # ---- renders
    def render_dir(self, kind: str) -> Path:
        return self.root / "renders" / ("final" if kind == "final" else "preview")

    def renders(self) -> list[dict]:
        out = []
        for kind in ("preview", "final"):
            for m in sorted((self.root / "renders" / kind).glob("render_*.json")):
                out.append(read_json(m))
        return sorted(out, key=lambda r: r.get("created", 0), reverse=True)


class Workspace:
    def __init__(self, home: Path):
        self.home = home
        self.projects_dir = home / "projects"
        self.projects_dir.mkdir(parents=True, exist_ok=True)

    def create(self, name: str) -> Project:
        pid = new_id("proj")
        root = self.projects_dir / pid
        for d in SUBDIRS:
            (root / d).mkdir(parents=True, exist_ok=True)
        p = Project(root)
        p.save_meta({"id": pid, "name": name.strip()[:80] or "Untitled", "created": time.time(), "schema_version": SCHEMA_VERSION, "assets": []})
        return p

    def open(self, pid: str) -> Project:
        if not ID_RE.match(pid):
            raise PathEscape("bad project id")
        root = self.projects_dir / pid
        if not (root / "project.json").exists():
            raise KeyError(pid)
        return Project(root)

    # ---- summaries (the Projects home screen)
    def summary(self, pid: str) -> dict:
        p = self.open(pid)
        meta = p.meta()
        assets = [MediaAsset.model_validate(a) for a in meta.get("assets", [])]
        foot = [a for a in assets if a.role == "footage"]
        plan = p.plan()
        finals = sorted((p.root / "renders" / "final").glob("render_*.json"))
        previews = list((p.root / "renders" / "preview").glob("render_*.json"))
        analysed = any((p.root / "analysis").glob("transcript_*.json"))
        status = "exported" if finals else "draft" if plan and plan.clips else "analysed" if analysed else "footage" if foot else "empty"
        mt = [f.stat().st_mtime for f in (p.root / "project.json", p.root / "editplan.json", p.root / "oplog.jsonl") if f.exists()]
        from .timebase import plan_duration_ms

        usage = dir_usage(p.root)
        last_final = read_json(finals[-1]) if finals else None
        return {
            "id": pid, "name": meta.get("name", pid), "created": meta.get("created", 0), "updated": max(mt) if mt else meta.get("created", 0), "status": status,
            "footage": len(foot), "music": sum(1 for a in assets if a.role == "music"), "footage_ms": sum(a.duration_ms for a in foot),
            "thumb": next((a.thumb_path for a in foot if a.thumb_path), None), "clips": len(plan.clips) if plan else 0, "plan_ms": plan_duration_ms(plan) if plan else 0,
            "aspect": plan.brief.aspect if plan else None, "size_bytes": usage["total"], "previews": len(previews), "finals": len(finals),
            "last_final": last_final["path"] if last_final else None, "revision": plan.revision if plan else 0,
        }

    def list(self) -> list[dict]:
        out = []
        for d in self.projects_dir.iterdir():
            if d.is_dir() and (d / "project.json").exists() and ID_RE.match(d.name):
                try:
                    out.append(self.summary(d.name))
                except Exception:  # a damaged project must never hide the others
                    try:
                        m = read_json(d / "project.json", {})
                        m = m if isinstance(m, dict) else {}
                    except ValueError:
                        m = {}
                    out.append({"id": d.name, "name": m.get("name", d.name), "created": m.get("created", 0), "updated": m.get("created", 0), "status": "damaged", "footage": 0, "music": 0,
                                "footage_ms": 0, "thumb": None, "clips": 0, "plan_ms": 0, "aspect": None, "size_bytes": 0, "previews": 0, "finals": 0, "last_final": None, "revision": 0})
        return sorted(out, key=lambda x: x["updated"], reverse=True)

    def rename(self, pid: str, name: str) -> dict:
        p = self.open(pid)
        name = " ".join(name.split())[:80]
        if not name:
            raise ValueError("a project needs a name")
        m = p.meta()
        m["name"] = name
        p.save_meta(m)
        return self.summary(pid)

    def usage(self, pid: str) -> dict:
        return dir_usage(self.open(pid).root)

    def duplicate(self, pid: str, name: str | None = None) -> Project:
        """Safe copy to experiment on. Large media is hard-linked where the filesystem allows it, so a copy costs almost no disk."""
        src = self.open(pid)
        new = new_id("proj")
        dst = self.projects_dir / new

        def link_or_copy(a: str, b: str) -> None:
            try:
                os.link(a, b)
            except OSError:
                shutil.copy2(a, b)

        ignore = shutil.ignore_patterns(".work_*", "*.part*", "*.tmp")
        shutil.copytree(src.root, dst, copy_function=link_or_copy, ignore=ignore)
        shutil.rmtree(dst / "renders" / "preview", ignore_errors=True)  # previews are rebuildable and tied to the old id
        (dst / "renders" / "preview").mkdir(parents=True, exist_ok=True)
        m = read_json(dst / "project.json", {})
        m.update({"id": new, "name": (name or f"{m.get('name', 'Project')} (copy)")[:80], "created": time.time()})
        atomic_write_json(dst / "project.json", m)
        self._rewrite_id(dst, pid, new)
        return Project(dst)

    @staticmethod
    def _rewrite_id(root: Path, old: str, new: str) -> None:
        """Plan snapshots mention their project id; keep them consistent after a copy / import."""
        files = [root / "editplan.json", *(root / "history").glob("*.json")]
        for f in files:
            if f.exists():
                t = f.read_text(encoding="utf-8")
                if old in t:
                    f.write_text(t.replace(old, new), encoding="utf-8")

    def cleanup_previews(self, pid: str) -> int:
        p = self.open(pid)
        freed = 0
        for d in (p.root / "renders" / "preview", p.root / "renders" / "final"):
            for w in d.glob(".work_*"):
                freed += dir_usage(w)["total"]
                shutil.rmtree(w, ignore_errors=True)
        for f in (p.root / "renders" / "preview").glob("*"):
            if f.is_file():
                freed += f.stat().st_size
                f.unlink()
        return freed

    def delete(self, pid: str) -> int:
        """Remove EVERYTHING for a project. Returns bytes freed. Raises if anything is left behind (e.g. a locked file)."""
        p = self.open(pid)
        u = dir_usage(p.root)
        freed = u["total"] - u["shared"]

        def onerror(func, path, exc):  # read-only / briefly-locked files on Windows
            try:
                os.chmod(path, stat.S_IWRITE)
                func(path)
            except OSError:
                pass

        for _ in range(3):
            shutil.rmtree(p.root, onerror=onerror)
            if not p.root.exists():
                return freed
            time.sleep(0.4)
        raise OSError("some files could not be removed (are they open in another program?). Close them and try again.")

    # ---- portable archives (move a project between a PC and a Kaggle notebook, or back it up)
    def archive(self, pid: str, out: Path) -> Path:
        p = self.open(pid)
        skip_dirs = {"preview"}
        with zipfile.ZipFile(out, "w", allowZip64=True) as z:
            for f in sorted(p.root.rglob("*")):
                rel = f.relative_to(p.root).as_posix()
                if not f.is_file() or ".work_" in rel or rel.startswith("renders/preview/") or f.name.endswith((".tmp", ".part.mp4")):
                    continue
                ct = zipfile.ZIP_DEFLATED if f.suffix in (".json", ".jsonl", ".txt", ".md") else zipfile.ZIP_STORED
                z.write(f, f"project/{rel}", compress_type=ct)
        return out

    ALLOWED_TOP = ("project.json", "editplan.json", "oplog.jsonl")
    ALLOWED_DIRS = ("assets/", "analysis/", "renders/final/", "reports/", "history/", "checkpoints/", "intent/")

    def import_archive(self, zpath: Path, max_bytes: int = 20 * 1024**3) -> Project:
        with zipfile.ZipFile(zpath) as z:
            infos = [i for i in z.infolist() if not i.is_dir()]
            names = []
            for i in infos:
                n = i.filename.replace("\\", "/")
                if not n.startswith("project/") or n.startswith("/") or ".." in n.split("/") or ":" in n.split("/")[0]:
                    raise ValueError(f"unsafe or foreign path in archive: {i.filename[:60]}")
                rel = n[len("project/"):]
                if rel not in self.ALLOWED_TOP and not rel.startswith(self.ALLOWED_DIRS) and not (
                    "/" not in rel and rel.startswith("editplan.pre-") and rel.endswith(".bak.json")
                ):
                    raise ValueError(f"unexpected file in archive: {rel[:60]}")
                names.append((i, rel))
            if sum(i.file_size for i, _ in names) > max_bytes:
                raise ValueError("archive is too large")
            if "project.json" not in {r for _, r in names}:
                raise ValueError("this is not a CUTCRAFT project archive (no project.json)")
            try:
                meta = json.loads(z.read("project/project.json"))
            except ValueError:
                raise ValueError("project.json is damaged")
            if not isinstance(meta, dict) or not isinstance(meta.get("assets"), list):
                raise ValueError("project.json is damaged")
            new = new_id("proj")
            root = self.projects_dir / new
            for d in SUBDIRS:
                (root / d).mkdir(parents=True, exist_ok=True)
            try:
                for i, rel in names:
                    dest = (root / rel).resolve()
                    if root.resolve() not in dest.parents:
                        raise ValueError("path escapes project")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(i) as src, open(dest, "wb") as out:
                        shutil.copyfileobj(src, out, 1 << 20)
            except Exception:
                shutil.rmtree(root, ignore_errors=True)
                raise
        old = meta.get("id", "")
        meta.update({"id": new, "name": f"{meta.get('name', 'Imported project')} (imported)"[:80], "created": time.time()})
        atomic_write_json(root / "project.json", meta)
        if old:
            self._rewrite_id(root, old, new)
        return Project(root)


def dir_usage(root: Path) -> dict:
    """Bytes per category, so the UI can say exactly what a delete frees (and what is rebuildable)."""
    cats = {"originals": 0, "music": 0, "proxies": 0, "analysis": 0, "previews": 0, "finals": 0, "other": 0}
    total = shared = 0  # shared = bytes also referenced by another project (hard-linked copy): they stay on disk after a delete
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(Path(e.path))
                    elif e.is_file(follow_symlinks=False):
                        sz = e.stat().st_size
                        total += sz
                        if sz > 1 << 20 and os.stat(e.path).st_nlink > 1:  # DirEntry.stat() has no link count on Windows
                            shared += sz
                        rel = Path(e.path).relative_to(root).as_posix()
                        key = ("originals" if rel.startswith("assets/originals/") else "music" if rel.startswith("assets/music/") else "proxies" if rel.startswith(("assets/proxies/", "assets/thumbnails/", "assets/keyframes/", "assets/audio/"))
                               else "analysis" if rel.startswith("analysis/") else "previews" if rel.startswith("renders/preview/") else "finals" if rel.startswith("renders/final/") else "other")
                        cats[key] += sz
        except OSError:
            continue
    return {**cats, "total": total, "shared": shared}


# ----------------------------------------------------------------------------- jobs (SQLite)
class JobDB:
    """Tiny durable job table. A restart marks running jobs 'interrupted' so the user can retry;
    every pipeline stage caches its artefact, so a retry resumes instead of redoing work."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._c = sqlite3.connect(str(path), check_same_thread=False)
        self._c.row_factory = sqlite3.Row
        self._c.execute(
            "CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, project_id TEXT, kind TEXT, status TEXT, stage TEXT, message TEXT,"
            " progress REAL, params TEXT, result TEXT, created REAL, updated REAL)"
        )
        self._c.execute("UPDATE jobs SET status='interrupted', updated=? WHERE status IN ('running','queued')", (time.time(),))
        self._c.commit()

    def create(self, project_id: str, kind: str, params: dict) -> str:
        jid = new_id("job")
        now = time.time()
        with self._lock:
            self._c.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?)", (jid, project_id, kind, "queued", "", "", 0.0, json.dumps(params), "{}", now, now))
            self._c.commit()
        return jid

    def update(self, jid: str, **kw: Any) -> None:
        kw["updated"] = time.time()
        for k in ("params", "result"):
            if k in kw and not isinstance(kw[k], str):
                kw[k] = json.dumps(kw[k])
        cols = ", ".join(f"{k}=?" for k in kw)
        with self._lock:
            self._c.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*kw.values(), jid))
            self._c.commit()

    def cancel(self, jid: str) -> bool:
        """Mark a queued/running job cancelled. The worker checks before starting
        work and again before writing its result, so a cancel that lands while a
        handler is running still wins over the handler's completion write."""
        with self._lock:
            cur = self._c.execute(
                "UPDATE jobs SET status='cancelled', updated=? WHERE id=? AND status IN ('queued','running')",
                (time.time(), jid),
            )
            self._c.commit()
        return cur.rowcount > 0

    def get(self, jid: str) -> dict | None:
        with self._lock:
            r = self._c.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        return self._row(r) if r else None

    def for_project(self, pid: str, limit: int = 20) -> list[dict]:
        with self._lock:
            rs = self._c.execute("SELECT * FROM jobs WHERE project_id=? ORDER BY created DESC LIMIT ?", (pid, limit)).fetchall()
        return [self._row(r) for r in rs]

    def active_for_project(self, pid: str) -> list[dict]:
        with self._lock:
            rs = self._c.execute("SELECT * FROM jobs WHERE project_id=? AND status IN ('running','queued')", (pid,)).fetchall()
        return [self._row(r) for r in rs]

    def delete_project(self, pid: str) -> int:
        with self._lock:
            n = self._c.execute("DELETE FROM jobs WHERE project_id=?", (pid,)).rowcount
            self._c.commit()
        return n

    @staticmethod
    def _row(r: sqlite3.Row) -> dict:
        d = dict(r)
        d["params"] = json.loads(d["params"] or "{}")
        d["result"] = json.loads(d["result"] or "{}")
        return d

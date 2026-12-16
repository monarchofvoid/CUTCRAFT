"""Versions (plan 11.4): every committed plan is a revision. This module only READS history and re-commits snapshots - it never edits a plan
directly, so a restore is itself a normal, undoable revision."""
from __future__ import annotations

import json

from .schemas import EditPlan
from .store import Project, read_json
from .timebase import plan_duration_ms
from .txn import plan_diff


def list_versions(project: Project) -> list[dict]:
    h = project.history()
    cur = h["entries"][h["cursor"]]["rev"] if h["cursor"] >= 0 else 0
    renders = project.renders()
    out = []
    for e in h["entries"]:
        plan = project.revision_plan(e["rev"])
        r = next((m for m in renders if m.get("plan_revision") == e["rev"]), None)
        qa = None
        if r:
            f = project.resolve(f"reports/qa_{r['render_id']}.json")
            if f.exists():
                try:
                    qa = json.loads(f.read_text(encoding="utf-8")).get("verdict")
                except Exception:  # noqa: BLE001
                    qa = None
        out.append({"rev": e["rev"], "label": e.get("label", ""), "actor": e.get("actor", ""), "ts": e.get("ts"), "run": e.get("run"), "task": e.get("task"), "agent": e.get("agent"),
                    "current": e["rev"] == cur, "clips": len(plan.clips) if plan else 0, "duration_ms": plan_duration_ms(plan) if plan else 0,
                    "render_id": r["render_id"] if r else None, "qa": qa})
    return out


def compare_versions(project: Project, a: int, b: int) -> dict:
    pa, pb = project.revision_plan(a), project.revision_plan(b)
    if pa is None or pb is None:
        raise KeyError("unknown revision")
    da, db = plan_duration_ms(pa), plan_duration_ms(pb)
    return {"a": a, "b": b, "changes": plan_diff(pa, pb), "duration_ms": {"a": da, "b": db, "delta": db - da}, "clips": {"a": len(pa.clips), "b": len(pb.clips)},
            "captions_changed": pa.captions != pb.captions, "audio_changed": pa.audio != pb.audio, "identical": pa.model_dump(exclude={"revision", "provenance"}) == pb.model_dump(exclude={"revision", "provenance"})}


def restore_version(project: Project, rev: int, actor: str = "user") -> EditPlan:
    """Re-commit an older snapshot as a NEW revision (history stays linear and undoable). Locks are carried over from the snapshot as it was."""
    old = project.revision_plan(rev)
    if old is None:
        raise KeyError("unknown revision")
    return project.commit_plan(old, f"Restored version {rev}", actor, meta={"restored_from": rev})

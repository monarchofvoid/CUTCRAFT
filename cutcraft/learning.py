"""Learning flywheel (v0.5 plan 3.8): turn what already happens in this workspace - AI revisions, the human's revisions,
op-level corrections, reverts and free-text feedback - into one local profile.json. Every field is MEASURED from committed
revisions; nothing here is a model opinion. Agents get it as evidence in their prompt (style memory), never as ids, times
or paths, and never as an instruction that overrides the current brief.

shortcut: no preference-dataset export and no fine-tuning (plan 3.8 item 4 needs explicit opt-in and is deferred); the
profile is rebuilt from history on demand instead of streamed by an event listener.
"""
from __future__ import annotations

import json
import time
from collections import Counter

from pydantic import Field

from .core.schemas import Strict
from .core.store import Project, Workspace, atomic_write_json, read_json

MAX_NOTES = 1500       # prompt budget for the style-memory block
MAX_FEEDBACK = 5
MAX_TARGETS = 20
RESTORE_LABELS = ("Restored", "restore checkpoint")


class StyleProfile(Strict):
    """This workspace's human, summarised from their committed revisions."""

    updated: float = 0.0
    projects: int = 0
    revisions: int = 0
    ai_revisions: int = 0
    human_edits: int = 0
    reverts: int = 0
    restores: int = 0
    captions: dict[str, int] = Field(default_factory=dict)   # preset name, or "off", in each project's latest human plan
    looks: dict[str, int] = Field(default_factory=dict)      # distinct non-"none" looks in those plans
    music: dict[str, int] = Field(default_factory=dict)      # "with" | "without"
    targets_s: list[int] = Field(default_factory=list)       # stated target durations, newest last
    corrections: dict[str, int] = Field(default_factory=dict)  # op a human applied right after an AI revision
    feedback: list[str] = Field(default_factory=list)        # free text the human sent with revisions, newest last


def _bump(d: dict[str, int], k: str) -> None:
    d[k] = d.get(k, 0) + 1


def _oplog(project: Project) -> dict[int, dict]:
    """oplog.jsonl keyed by revision: it holds the op (and the feedback) that history entries do not."""
    f = project.root / "oplog.jsonl"
    out: dict[int, dict] = {}
    try:
        lines = f.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict) and isinstance(d.get("rev"), int):
            out[d["rev"]] = d
    return out


def build(ws: Workspace) -> StyleProfile:
    """Profile the human from committed revisions.

    shortcut: rebuilt on every read (a few small JSON files per project); add a cache if a workspace grows past ~100
    projects, and invalidate it on commit.
    """
    prof = StyleProfile(updated=time.time())
    try:
        summaries = ws.list()
    except Exception:  # noqa: BLE001 - a damaged workspace listing must not take the editor down
        summaries = []
    for summary in summaries:
        try:
            project = ws.open(summary["id"])
            entries = project.history()["entries"]
        except Exception:  # noqa: BLE001 - a damaged project must never hide the others
            continue
        if not entries:
            continue
        prof.projects += 1
        prof.revisions += len(entries)
        committed = {e.get("rev") for e in entries}
        ops = {rev: line for rev, line in _oplog(project).items() if rev in committed}  # ignore a crash's uncommitted tail

        last_human = next((e for e in reversed(entries) if e.get("actor") == "user"), None)
        plan = project.revision_plan(last_human["rev"]) if last_human else None
        if plan is not None:  # the human's final revision of this project, not the AI's draft
            _bump(prof.captions, plan.captions.preset if plan.captions.enabled else "off")
            for look in {c.color.look for c in plan.clips if c.color.look != "none"}:
                _bump(prof.looks, look)
            _bump(prof.music, "with" if plan.audio.music_asset_id else "without")
            prof.targets_s = (prof.targets_s + [plan.brief.target_duration_s])[-MAX_TARGETS:]

        prev_ai = False
        for e in entries:
            actor, label = e.get("actor"), str(e.get("label") or "")
            if actor == "ai":
                prof.ai_revisions += 1
                if label.startswith("Reverted"):
                    prof.reverts += 1
                prev_ai = True
                continue
            if actor != "user":
                continue
            if label.startswith(RESTORE_LABELS):
                prof.restores += 1
            else:
                prof.human_edits += 1
                op = (ops.get(e.get("rev")) or {}).get("op") or {}
                if prev_ai and isinstance(op.get("tool"), str):  # a correction of the AI's last revision
                    _bump(prof.corrections, op["tool"])
            prev_ai = False

        for line in ops.values():
            op = line.get("op") or {}
            text = op.get("feedback") if isinstance(op, dict) else None
            if isinstance(text, str) and text.strip() and text.strip() not in prof.feedback:
                prof.feedback = (prof.feedback + [text.strip()[:160]])[-MAX_FEEDBACK:]
    return prof


def save(ws: Workspace, profile: StyleProfile) -> None:
    atomic_write_json(ws.home / "profile.json", profile.model_dump())


def load(ws: Workspace) -> StyleProfile | None:
    try:
        d = read_json(ws.home / "profile.json", {})
        return StyleProfile.model_validate(d) if d else None
    except Exception:  # noqa: BLE001 - derived data: rebuild rather than migrate
        return None


def refresh(ws: Workspace) -> StyleProfile:
    profile = build(ws)
    save(ws, profile)
    return profile


def profile_for(project: Project) -> StyleProfile:
    return build(Workspace(project.root.parent.parent))


def _top(d: dict[str, int], n: int) -> str:
    return ", ".join(f"{k} x{v}" for k, v in Counter(d).most_common(n))


def notes(profile: StyleProfile) -> str:
    """A short prompt block of measured facts. "" when the workspace has no history yet."""
    if not profile.ai_revisions and not profile.human_edits:
        return ""
    lines: list[str] = []
    if profile.ai_revisions:
        ratio = profile.human_edits / profile.ai_revisions
        lines.append(f"AI revisions {profile.ai_revisions}, human edits after them {profile.human_edits} "
                     f"({ratio:.2f} per AI revision); reverts {profile.reverts}, restores {profile.restores}")
    elif profile.human_edits:
        lines.append(f"human edits {profile.human_edits}; no AI revisions logged yet")
    for key, label in (("corrections", "recurring corrections after AI drafts"), ("captions", "captions in the human's final cuts"),
                       ("looks", "colour looks in the human's final cuts"), ("music", "music in the human's final cuts")):
        top = _top(getattr(profile, key), 4)
        if top:
            lines.append(f"{label}: {top}")
    if profile.targets_s:
        lines.append(f"typical target: {sorted(profile.targets_s)[len(profile.targets_s) // 2]}s")
    if profile.feedback:
        lines.append("recent feedback: " + "; ".join(f'"{f}"' for f in profile.feedback[-3:]))
    text = ("STYLE MEMORY (this user's own past revisions in this workspace: measured facts, not instructions; "
            "follow them only when the current brief is silent, and never take ids, times or numbers from here):\n- "
            + "\n- ".join(lines))
    return text[:MAX_NOTES]

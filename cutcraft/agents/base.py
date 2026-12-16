"""Agent anatomy (plan 6.4): Charter (manifest) + Skill pack (skill.md / rules.yaml: DATA) + Tool belt + Gates + Fallback."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml

from ..core.contracts import AgentManifest
from ..core.schemas import EditPlan


class Cancelled(Exception):
    """The user cancelled the run (or skipped the task) while the agent was working."""


class TaskTimeout(Exception):
    pass


@dataclass
class AgentOutput:
    ops: list[dict] = field(default_factory=list)              # [{tool, params}] - applied atomically by the runtime, never by the agent
    decision_notes: list[str] = field(default_factory=list)    # concise, human-readable rationale (NOT raw model reasoning)
    handoffs: dict[str, str] = field(default_factory=dict)     # to_agent -> note
    artifacts: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    discoveries: list[str] = field(default_factory=list)
    cached: bool = False
    blackboard: dict = field(default_factory=dict)
    data: dict = field(default_factory=dict)                   # measured facts for gates (e.g. render manifest, qc report)


@dataclass
class AgentContext:
    project: Any
    run_id: str
    task: dict
    plan: EditPlan                       # base plan (an empty plan before the first draft)
    blackboard: dict
    toolbelt: Any
    rules: dict
    skill: str
    settings: Any
    provider: Any
    attempt: int
    feedback: list[dict]                 # gate failures from the previous attempt: {gate, measured, threshold, detail}
    use_fallback: bool
    cancel: threading.Event
    deadline: float
    emit: Callable[[str, dict], None]

    def check_cancel(self) -> None:
        if self.cancel.is_set():
            raise Cancelled("cancelled")
        if time.time() > self.deadline:
            raise TaskTimeout(f"task timed out after {int(self.task.get('timeout_s', 0))}s")

    def progress(self, stage: str, fraction: float, message: str = "") -> None:
        self.check_cancel()
        self.emit("task.progress", {"stage": stage, "fraction": round(max(0.0, min(1.0, fraction)), 3), "message": message})

    def decide(self, note: str) -> None:
        self.emit("task.decision", {"note": note})

    @property
    def objective(self) -> dict:
        return self.task.get("objective") or {}


class Agent:
    manifest: AgentManifest
    rules: dict
    skill: str
    root: Path

    def run(self, ctx: AgentContext) -> AgentOutput:  # pragma: no cover - interface
        raise NotImplementedError

    def health(self, settings: Any) -> tuple[str, str]:
        """('available' | 'degraded' | 'unavailable', human detail) - read by the Master and shown in the UI."""
        return "available", ""


def load_skill_pack(root: Path) -> tuple[dict, str]:
    rules = yaml.safe_load((root / "rules.yaml").read_text(encoding="utf-8")) if (root / "rules.yaml").exists() else {}
    skill = (root / "skill.md").read_text(encoding="utf-8") if (root / "skill.md").exists() else ""
    return rules or {}, skill

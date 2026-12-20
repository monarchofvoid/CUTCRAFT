"""Orchestration contracts (plan section 12). Strict, integer ms, no free-form fields where a rule can be enforced."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import Field, field_validator, model_validator

from .schemas import ScopeRef, Strict

ResourceClass = Literal["io", "cpu_heavy", "gpu", "llm", "light"]
TaskStatus = Literal["queued", "ready", "running", "gate_check", "retrying", "awaiting_approval", "done", "failed", "skipped", "cancelled"]
RunStatus = Literal["planning", "awaiting_input", "running", "qa", "awaiting_user", "paused", "completed", "failed", "cancelled"]
TERMINAL_TASK = {"done", "failed", "skipped", "cancelled"}
TERMINAL_RUN = {"completed", "failed", "cancelled"}


class Actor(Strict):
    """Who made a change. Recorded in history so the UI can attribute every edit and revert it per task."""

    kind: Literal["user", "agent", "system"] = "user"
    agent_id: Optional[str] = None
    task_id: Optional[str] = None
    run_id: Optional[str] = None

    def meta(self) -> dict:
        return {k: v for k, v in {"agent": self.agent_id, "task_id": self.task_id, "run_id": self.run_id}.items() if v}


class GateSpec(Strict):
    name: str
    severity: Literal["MUST", "SHOULD"] = "MUST"  # SHOULD failures become warnings, MUST failures block (plan 5.6)


class GateResult(Strict):
    gate: str
    status: Literal["passed", "failed", "skipped"]
    severity: Literal["MUST", "SHOULD"] = "MUST"
    measured: Optional[str] = None
    threshold: Optional[str] = None
    detail: str = ""


class Task(Strict):
    task_id: str
    agent: str
    objective: dict = Field(default_factory=dict)          # goal + constraints + playbook slice for the agent
    goal: str = ""                                         # human-readable what this task must achieve
    constraints: list[str] = Field(default_factory=list)   # hard boundaries: what the agent may not do
    playbook_slice: list[str] = Field(default_factory=list)  # relevant playbook rules for this task
    treatment_version: str = ""                            # treatment version this task was derived from
    scope: ScopeRef = Field(default_factory=ScopeRef)
    depends_on: list[str] = Field(default_factory=list)
    resource_class: ResourceClass
    mutates_plan: bool
    gate: list[str] = Field(default_factory=list)
    max_attempts: int = Field(default=2, ge=1, le=5)
    timeout_s: int = Field(default=600, ge=1, le=7200)
    approval: Literal["none", "before", "after"] = "none"
    cache_key: Optional[str] = None
    label: str = ""  # shown in the queue, e.g. "Analysis: transcript"


class RunPlan(Strict):
    run_id: str
    intent_id: str = ""
    mode: Literal["create", "revise", "repair"] = "create"
    template: str = ""
    base_revision: int = 0
    autonomy: Literal["auto", "review_after", "review_before"] = "auto"
    tasks: list[Task]
    milestones: list[dict] = Field(default_factory=list)
    notes_for_ui: str = ""
    treatment_version: str = ""          # treatment version this run was derived from
    playbook_versions: dict[str, str] = Field(default_factory=dict)  # agent -> playbook version used


class AppliedOp(Strict):
    name: str
    message: str
    targets: list[str] = Field(default_factory=list)  # ids of clips / sounds / overlays this op touched
    summary: str = ""                                    # human "before -> after"


class TaskResult(Strict):
    task_id: str
    status: Literal["done", "failed", "skipped", "cancelled"]
    attempts: int = 1
    cached: bool = False
    used_fallback: bool = False
    revision_before: Optional[int] = None
    revision_after: Optional[int] = None
    ops_applied: list[AppliedOp] = Field(default_factory=list)
    gates: list[GateResult] = Field(default_factory=list)
    decision_notes: list[str] = Field(default_factory=list)
    handoffs: dict[str, str] = Field(default_factory=dict)
    artifacts: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    discoveries: list[str] = Field(default_factory=list)
    error: str = ""


class AgentManifest(Strict):
    id: str
    version: str
    role: str
    kind: Literal["deterministic", "reasoning", "hybrid"]
    skill_pack: str = ""
    skill_version: int = 1
    resource_class: ResourceClass
    mutates_plan: bool
    reads: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    ops: list[str] = Field(default_factory=list)
    gates: list[GateSpec] = Field(default_factory=list)
    fallback: Optional[str] = None
    timeouts: dict[str, int] = Field(default_factory=dict)
    max_steps: int = 12
    notes: str = ""

    @field_validator("gates", mode="before")
    @classmethod
    def _gates(cls, v: Any) -> Any:
        return [{"name": g} if isinstance(g, str) else g for g in (v or [])]

    @model_validator(mode="after")
    def _consistent(self) -> "AgentManifest":
        if self.ops and not self.mutates_plan:
            raise ValueError(f"{self.id}: an agent with ops must declare mutates_plan: true")
        if self.mutates_plan and not self.ops:
            raise ValueError(f"{self.id}: mutates_plan agents must list the ops they may use")
        return self


class ToolManifest(Strict):
    name: str
    family: Literal["ops", "analysis", "media", "model"]
    description: str = ""
    input_schema: dict = Field(default_factory=dict)
    cost: dict = Field(default_factory=dict)
    timeout_s: int = 60
    idempotent: bool = True


class Event(Strict):
    seq: int
    ts: float
    run_id: str
    project_id: str
    type: str
    task_id: Optional[str] = None
    agent: Optional[str] = None
    data: dict = Field(default_factory=dict)

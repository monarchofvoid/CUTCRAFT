"""Gate framework (plan 6.4 'Definition of Done'). A gate is a named, MEASURABLE check with a threshold from the agent's rules.yaml.
Agents declare gate names in agent.yaml; the runtime refuses manifests naming a gate that does not exist."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from ..core.contracts import GateResult
from ..core.schemas import EditPlan, EditPlanV3

GATES: dict[str, Callable[["GateContext"], GateResult]] = {}


def gate(name: str):
    def deco(fn):
        if name in GATES:
            raise ValueError(f"duplicate gate {name}")
        GATES[name] = fn
        return fn
    return deco


@dataclass
class GateContext:
    project: Any
    task: dict
    plan_before: EditPlan | EditPlanV3 | None
    plan_after: EditPlan | EditPlanV3 | None          # the plan as it WOULD be after this task's ops (nothing is committed before gates pass)
    output: Any                          # AgentOutput
    rules: dict
    blackboard: dict = field(default_factory=dict)
    assets: dict = field(default_factory=dict)
    transcripts: dict = field(default_factory=dict)


def ok(name: str, measured: Any = None, threshold: Any = None, detail: str = "") -> GateResult:
    return GateResult(gate=name, status="passed", measured=None if measured is None else str(measured), threshold=None if threshold is None else str(threshold), detail=detail)


def bad(name: str, measured: Any = None, threshold: Any = None, detail: str = "") -> GateResult:
    return GateResult(gate=name, status="failed", measured=None if measured is None else str(measured), threshold=None if threshold is None else str(threshold), detail=detail)


def skip(name: str, detail: str = "") -> GateResult:
    return GateResult(gate=name, status="skipped", detail=detail)


@gate("locked_regions_untouched")
def _locked(c: GateContext) -> GateResult:
    from ..core.txn import find_lock_violations, find_lock_violations_v3

    if not c.plan_before or not c.plan_after:
        return skip("locked_regions_untouched", "no plan change")
    if isinstance(c.plan_after, EditPlanV3):
        v = find_lock_violations_v3(c.plan_before, c.plan_after)
    else:
        v = find_lock_violations(c.plan_before, c.plan_after)
    return ok("locked_regions_untouched", "0 violations") if not v else bad("locked_regions_untouched", f"{len(v)} violations", "0", "; ".join(v[:2]))

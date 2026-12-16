"""QA report contracts (plan section 10). The verdict is computed by code from measured results; no model decides pass/fail."""
from __future__ import annotations

import time
from typing import Literal, Optional

from pydantic import Field

from ..core.schemas import Strict
from .perceptual import PerceptualCheck

Verdict = Literal["passed", "passed_with_warnings", "failed", "needs_human"]


class ReqResult(Strict):
    requirement_id: str
    text: str
    severity: Literal["MUST", "SHOULD"] = "MUST"
    status: Literal["passed", "failed", "unverified"]
    method: str = "deterministic"
    measured: str = ""
    expected: str = ""
    detail: str = ""
    owner_agents: list[str] = Field(default_factory=list)
    check: str = ""
    params: dict = Field(default_factory=dict)
    evidence: dict = Field(default_factory=dict)


class RepairAction(Strict):
    requirement_id: str
    check: str
    agent: str                      # who fixes it ("master" = revert to the previous version)
    change_type: str
    params: dict = Field(default_factory=dict)
    reason: str = ""


class RegressionResult(Strict):
    status: Literal["passed", "failed", "skipped"]
    structural: list[str] = Field(default_factory=list)     # violations found in the plan diff
    visual: list[str] = Field(default_factory=list)         # out-of-scope frames that drifted
    checked_frames: int = 0
    detail: str = ""


class QAReport(Strict):
    render_id: str
    plan_revision: int
    verdict: Verdict
    summary: str = ""
    technical: dict = Field(default_factory=dict)            # the objective QCReport
    audio: dict = Field(default_factory=dict)                # measured loudness / true peak
    requirements: list[ReqResult] = Field(default_factory=list)
    perceptual: list[PerceptualCheck] = Field(default_factory=list)  # advisory picture checks (plan 10.2), never a silent pass
    regression: Optional[RegressionResult] = None
    repairs: list[RepairAction] = Field(default_factory=list)
    cycle: int = 0
    generated: float = Field(default_factory=time.time)

    @property
    def failed_must(self) -> list[ReqResult]:
        return [r for r in self.requirements if r.status == "failed" and r.severity == "MUST"]


def compute_verdict(technical_status: str, results: list[ReqResult], regression: RegressionResult | None) -> tuple[Verdict, str]:
    """failed > needs_human > passed_with_warnings > passed. An 'unverified' MUST is never silently a pass."""
    must_fail = [r for r in results if r.status == "failed" and r.severity == "MUST"]
    if technical_status == "failed" or must_fail or (regression and regression.status == "failed"):
        why = [r.text for r in must_fail][:3]
        if technical_status == "failed":
            why.insert(0, "the file itself has a technical fault")
        if regression and regression.status == "failed":
            why.append("something outside the requested change was altered")
        return "failed", "Failed: " + "; ".join(why)
    must_unknown = [r for r in results if r.status == "unverified" and r.severity == "MUST"]
    if must_unknown:
        return "needs_human", f"{len(must_unknown)} requirement(s) could not be verified automatically and need your eyes: " + "; ".join(r.text for r in must_unknown[:3])
    should_fail = [r for r in results if r.status == "failed"]
    unknown = [r for r in results if r.status == "unverified"]
    if should_fail or technical_status == "passed_with_warnings":
        n = len(should_fail)
        return "passed_with_warnings", f"Passed with {n} warning(s)" + (": " + "; ".join(r.text for r in should_fail[:2]) if n else " (technical warnings)") + (f"; {len(unknown)} item(s) for you to judge" if unknown else "")
    if unknown:
        return "passed", f"All checkable requirements passed; {len(unknown)} subjective item(s) are yours to judge"
    return "passed", "All requirements verified"

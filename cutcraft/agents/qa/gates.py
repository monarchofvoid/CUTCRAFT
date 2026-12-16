from __future__ import annotations

from ...intent.ledger import active, load_ledger
from ...qa.report import RegressionResult, ReqResult, compute_verdict
from ..gates import GateContext, bad, gate, ok


@gate("qa_completed")
def qa_completed(c: GateContext):
    qc = c.output.data.get("qc")
    return ok("qa_completed", f"{len(qc['checks'])} checks ran, verdict {c.output.data['qa']['verdict']}") if qc and qc.get("checks") else bad("qa_completed", "no checks ran", ">= 1")


@gate("qa_requirements_evaluated")
def qa_requirements_evaluated(c: GateContext):
    rep = c.output.data.get("qa")
    if not rep:
        return bad("qa_requirements_evaluated", "no report")
    ledger = active(load_ledger(c.project))
    if not ledger:
        return ok("qa_requirements_evaluated", f"{len(rep['requirements'])} evaluated (default ledger)")
    got = {r["requirement_id"] for r in rep["requirements"]}
    missing = [r.id for r in ledger if r.id not in got]
    return ok("qa_requirements_evaluated", f"{len(got)} of {len(ledger)}") if not missing else bad("qa_requirements_evaluated", f"missing {missing[:3]}", "every active requirement")


@gate("qa_verdict_consistent")
def qa_verdict_consistent(c: GateContext):
    """Recompute the verdict from the raw results: the stored verdict must be exactly what the rules give."""
    rep = c.output.data.get("qa")
    if not rep:
        return bad("qa_verdict_consistent", "no report")
    results = [ReqResult.model_validate(r) for r in rep["requirements"]]
    reg = RegressionResult.model_validate(rep["regression"]) if rep.get("regression") else None
    v, _ = compute_verdict(rep["technical"]["status"], results, reg)
    return ok("qa_verdict_consistent", v) if v == rep["verdict"] else bad("qa_verdict_consistent", f"stored {rep['verdict']}, recomputed {v}", "equal")

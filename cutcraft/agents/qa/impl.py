from __future__ import annotations

from ..base import Agent, AgentContext, AgentOutput


class QA(Agent):
    def run(self, ctx: AgentContext) -> AgentOutput:
        r = ctx.blackboard.get("render")
        if not r:
            raise ValueError("no render to inspect: the renderer did not post one")
        o = ctx.objective
        ctx.progress("qa", 0.15, "checking the file and every requirement")
        rep = ctx.toolbelt.call("run_qa_suite", render_id=r["render_id"], baseline_revision=o.get("baseline_revision"), scope_clip_ids=o.get("scope_clip_ids", []),
                                whole=bool(o.get("whole", True)), change_types=o.get("change_types", []), cycle=int(o.get("cycle", 0)))
        out = AgentOutput()
        try:  # the Reviewer scores the same render from the same measured report; it is advisory and must never fail QA
            from ...brain.reviewer import review as score_cut, save_review
            rev = score_cut(ctx.project, ctx.plan, rep)
            save_review(ctx.project, rev)
            out.blackboard["review"] = rev.model_dump()
            weak = sorted(rev.dimensions, key=lambda d: d.score)[:2]
            out.decision_notes.append(f"review: {rev.score:.1f}/5 ({rev.grade}); weakest {weak[0].key} {weak[0].score:.1f}, {weak[1].key} {weak[1].score:.1f}")
            out.artifacts.append(f"reports/review_{rev.render_id}.json")
        except Exception as e:  # noqa: BLE001 - a broken scorecard must not fail the run
            out.warnings.append(f"reviewer could not score this render: {type(e).__name__}: {e}"[:300])
        reqs = rep["requirements"]
        bad = [x for x in reqs if x["status"] == "failed"]
        unk = [x for x in reqs if x["status"] == "unverified"]
        ok = [x for x in reqs if x["status"] == "passed"]
        out.decision_notes.append(f"{rep['verdict'].replace('_', ' ')}: {len(ok)} of {len(reqs)} requirements verified, {len(bad)} failed, {len(unk)} need a human")
        for x in bad[:4]:
            out.decision_notes.append(f"failed ({x['severity']}): {x['text']} - measured {x['measured'] or 'n/a'}, expected {x['expected'] or 'n/a'}")
        reg = rep.get("regression")
        if reg and reg["status"] != "skipped":
            out.decision_notes.append(f"regression guard: {reg['status']} - {reg['detail']}")
        out.warnings += [f"{x['text']} ({x['detail'] or x['measured']})" for x in bad if x["severity"] == "SHOULD"][:6]
        out.blackboard["qa"] = {"verdict": rep["verdict"], "render_id": r["render_id"], "summary": rep["summary"], "cycle": rep["cycle"], "report": f"reports/qa_{r['render_id']}.json",
                                "suggested_repairs": [f"{a['agent']}: {a['reason']}" for a in rep["repairs"]], "repairs": rep["repairs"],
                                "failed": [x["requirement_id"] for x in bad], "unverified": [x["requirement_id"] for x in unk]}
        out.artifacts += [f"reports/qa_{r['render_id']}.json", f"reports/qc_{r['render_id']}.json"]
        out.data = {"qc": rep["technical"], "qa": rep}
        return out


AGENT = QA

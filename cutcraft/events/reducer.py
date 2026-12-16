"""Rebuild the run view from events alone. The browser has the same reducer in js/queue.js, so replaying the log
reproduces the UI exactly (plan section 8.6 / Phase 0 exit criterion). Pure function - no I/O."""
from __future__ import annotations


def empty_view() -> dict:
    return {"status": "planning", "template": "", "autonomy": "auto", "order": [], "tasks": {}, "revision": None, "verdict": None, "notes": "", "last_seq": 0, "error": ""}


def _t(v: dict, tid: str) -> dict:
    return v["tasks"].setdefault(tid, {"task_id": tid, "agent": "", "label": "", "status": "queued", "attempts": 0, "progress": 0, "message": "", "cached": False, "fallback": False, "scope": "whole",
                                         "gates": [], "decisions": [], "ops": [], "handoffs": [], "artifacts": [], "warnings": [], "proposal": None, "reverted": False, "error": "", "mutates": False, "resource": ""})


def apply_event(v: dict, e: dict) -> dict:
    t, d, tid = e["type"], e.get("data") or {}, e.get("task_id")
    v["last_seq"] = e["seq"]
    if t == "run.planned":
        v.update(template=d.get("template", ""), autonomy=d.get("autonomy", "auto"), notes=d.get("notes", ""), status="running" if v["status"] == "planning" else v["status"])
        v["order"] = [x["task_id"] for x in d["tasks"]]
        for x in d["tasks"]:
            tk = _t(v, x["task_id"])
            tk.update(agent=x["agent"], label=x.get("label", ""), scope=x.get("scope", "whole"), mutates=x.get("mutates", False), resource=x.get("resource", ""), depends_on=x.get("depends_on", []))
    elif t == "run.recovered":
        for x in d.get("requeued", []):
            _t(v, x).update(status="queued", message="")
    elif t == "run.status":
        v["status"] = d["status"]
    elif t in ("run.completed", "run.failed", "run.cancelled"):
        v["status"] = t.split(".")[1]
        v["revision"] = d.get("revision", v["revision"])
        v["verdict"] = d.get("verdict", v["verdict"])
        v["error"] = d.get("error", "")
    elif tid:
        k = _t(v, tid)
        if t == "task.ready":
            k["status"] = "ready"
        elif t == "task.started":
            k.update(status="running", attempts=d.get("attempt", k["attempts"] + 1), progress=0, message="", error="")
            k["gates"] = []
        elif t == "task.progress":
            k.update(progress=d.get("fraction", k["progress"]), message=d.get("message", ""))
        elif t == "task.decision":
            k["decisions"].append(d["note"])
        elif t == "gate.result":
            k["gates"] = [g for g in k["gates"] if g["gate"] != d["gate"]] + [{x: d.get(x) for x in ("gate", "status", "severity", "measured", "threshold", "detail")}]
        elif t == "task.retrying":
            k.update(status="retrying", message=d.get("reason", ""), fallback=bool(d.get("strategy") == "fallback") or k["fallback"])
        elif t == "op.applied":
            k["ops"].append({x: d.get(x) for x in ("name", "message", "targets", "summary")})
            v["revision"] = d.get("revision", v["revision"])
        elif t == "op.proposed":
            k["proposal"] = {"diff": d.get("diff", []), "ops": d.get("ops", [])}
        elif t == "awaiting_approval":
            k["status"] = "awaiting_approval"
        elif t == "handoff.posted":
            k["handoffs"].append({"to": d["to"], "note": d["note"]})
        elif t == "artifact.created":
            k["artifacts"].append(d["ref"])
        elif t == "task.reverted":
            k["reverted"] = True
            v["revision"] = d.get("revision", v["revision"])
        elif t in ("task.done", "task.failed", "task.skipped", "task.cancelled"):
            k["status"] = t.split(".")[1]
            k["progress"] = 1.0 if t == "task.done" else k["progress"]
            k.update(cached=bool(d.get("cached", False)), fallback=bool(d.get("fallback", False)) or k["fallback"], warnings=d.get("warnings", []), error=d.get("error", ""))
            k["proposal"] = None
            if d.get("attempts"):
                k["attempts"] = d["attempts"]
    return v


def reduce_events(events: list[dict]) -> dict:
    v = empty_view()
    for e in events:
        apply_event(v, e)
    return v


def view_from_snapshot(snap: dict) -> dict:
    """Project the DB snapshot to the same shape the reducer produces (used by the replay-equals-state test)."""
    out = {"status": snap["run"]["status"], "tasks": {}}
    for t in snap["tasks"]:
        r = t["result"] or {}
        out["tasks"][t["task_id"]] = {"status": t["status"], "attempts": t["attempts"], "cached": bool(t["cached"]), "gates": sorted((g["gate"], g["status"]) for g in r.get("gates", [])),
                                      "ops": [o["name"] for o in r.get("ops_applied", [])], "decisions": r.get("decision_notes", []), "artifacts": r.get("artifacts", [])}
    return out


def view_projection(v: dict) -> dict:
    return {"status": v["status"], "tasks": {tid: {"status": k["status"], "attempts": k["attempts"], "cached": k["cached"], "gates": sorted((g["gate"], g["status"]) for g in k["gates"]),
                                                  "ops": [o["name"] for o in k["ops"]], "decisions": k["decisions"], "artifacts": k["artifacts"]} for tid, k in v["tasks"].items()}}

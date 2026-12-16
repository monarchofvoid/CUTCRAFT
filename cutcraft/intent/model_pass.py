"""The optional model pass shared by create and revise: read a request into directives drawn from a CLOSED set of change types.

The model chooses WHAT (which supported changes, with symbolic values); the agents' own clamping, the ops registry and the
gates decide HOW. Anything else is dropped with a visible note - never run and never silently ignored.
"""
from __future__ import annotations

from ..core.schemas import EditPlan
from ..core.timebase import clip_length_ms, plan_duration_ms
from ..orchestrator.impact import CHANGES
from .models import SUPPORTED_CHANGES, Directive

MODEL_CHANGES = {k: v for k, v in CHANGES.items() if k in SUPPORTED_CHANGES}


def plan_summary(plan: EditPlan | None) -> dict:
    if plan is None:
        return {"clips": [], "note": "there is no edit yet"}
    return {"title": plan.title, "total_seconds": round(plan_duration_ms(plan) / 1000, 1), "target_seconds": plan.brief.target_duration_s,
            "clips": [{"id": c.id, "index": i, "role": c.role, "seconds": round(clip_length_ms(c) / 1000, 1), "speed": c.speed, "locked": c.locked}
                      for i, c in enumerate(plan.clips)],
            "captions": plan.captions.model_dump(), "audio": plan.audio.model_dump(), "overlays": [o.model_dump() for o in plan.overlays]}


def safe_params(p: dict) -> dict:
    """A model may only supply symbolic scalars; anything richer is dropped before an agent can read it."""
    out: dict = {}
    for k, v in (p or {}).items():
        if isinstance(v, (bool, int, float)):
            out[str(k)[:40]] = v
        elif isinstance(v, str):
            out[str(k)[:40]] = v[:200]
        elif isinstance(v, list) and all(isinstance(x, (bool, int, float, str)) for x in v):
            out[str(k)[:40]] = v[:8]
    return out


def model_directives(provider, raw: str, plan: EditPlan | None, have: list[Directive], notes: list[str],
                     allowed: tuple[str, ...] | None = None) -> list[Directive]:
    """Ask the provider for extra directives. Rules win on a conflict; a change type no agent owns is never executed."""
    fn = getattr(provider, "interpret_revision", None) if provider is not None else None
    if not callable(fn):
        return []
    pool = {k: v for k, v in MODEL_CHANGES.items() if allowed is None or k in allowed}
    changes = [{"change_type": k, "agent": v.agent, "what": v.what} for k, v in pool.items()]
    try:
        prop = fn(raw, plan_summary(plan), changes)
    except Exception as e:  # noqa: BLE001 - no model, bad JSON, timeout: the rules already ran
        notes.append(f"(model unavailable: {type(e).__name__}; used the built-in rules)")
        return []
    seen = {d.change_type for d in have}
    out: list[Directive] = []
    for d in getattr(prop, "directives", []) or []:
        ct = getattr(d, "change_type", "")
        if ct not in pool:
            notes.append(f"(model) ignored '{ct}': no agent owns that change here")
            continue
        if ct in seen:
            continue
        seen.add(ct)
        out.append(Directive(change_type=ct, params=safe_params(getattr(d, "params", {})), text=raw))
    if out:
        notes.append("(model) " + (getattr(prop, "note", "") or "added " + ", ".join(d.change_type for d in out)))
    return out


assert all(k in MODEL_CHANGES for k in SUPPORTED_CHANGES)

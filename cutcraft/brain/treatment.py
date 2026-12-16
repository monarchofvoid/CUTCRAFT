"""Edit Treatment (plan 3.1, Plan): the saved plan behind an edit - structure, pacing, coverage, direction and risks.

Everything here is measured or read from the brief; the story model still picks the final moments and order, and only
from candidate ids. A treatment is written for one request, so a later run reuses it only while the request is the same
(candidate ids are re-ranked per analysis, so a stale pool is advisory and never trusted).

shortcut: pacing and direction are style heuristics, not learned; the beat pools are score-ranked, not semantic. Replace
both with the playbooks (plan 3.2) once they exist.
"""
from __future__ import annotations

import re
import time
from collections import Counter

from ..core.schemas import Brief, Candidate, Treatment, TreatmentBeat
from .brief import parse_brief
from .media_brief import build_media_brief

WEAK_HOOK = 0.31  # the story_editor's weak_hook_score (agents/story_editor/rules.yaml)
_ROLE_GOALS = {
    "hook": "earn attention in the first 3 seconds without explaining the video first",
    "setup": "give only the context the hook needs",
    "body": "carry the argument with the clearest supporting point",
    "payoff": "land the result or the reveal the hook promised",
    "close": "end on a line that stands alone, or on the action the brief asked for",
}
_PACE = {
    "punchy": {"hook": "fast", "setup": "fast", "body": "hold", "payoff": "fast", "close": "hold"},
    "balanced": {"hook": "fast", "setup": "hold", "body": "hold", "payoff": "fast", "close": "hold"},
    "calm": {"hook": "hold", "setup": "hold", "body": "hold", "payoff": "hold", "close": "hold"},
}
_GRAPHICS_RX = r"\b(titles?|graphics?|lower[- ]thirds?|logo|text on (?:the )?screen|brand(?:ing|ed)?)\b"
_SOUND_RX = r"\b(sfx|sound effects?|whooshes?|risers?|swishes?|sound design)\b"


def _beats(cands: list[Candidate]) -> list[TreatmentBeat]:
    if not cands:
        return [TreatmentBeat(role=r, goal=g) for r, g in _ROLE_GOALS.items()]

    def top(key: str, n: int = 3) -> list[Candidate]:
        return sorted(cands, key=lambda c: (-c.scores.get(key, 0.0), -c.total))[:n]

    ordered = sorted(cands, key=lambda c: -c.total)
    hook, setup, payoff = top("hook"), top("relevance"), top("standalone")
    rest = [c for c in ordered if c.candidate_id not in {p.candidate_id for p in payoff}] or ordered
    pools = {"hook": hook, "setup": setup, "body": ordered[:3], "payoff": payoff, "close": rest[:3]}
    why = {"hook": f"highest measured hook ({hook[0].scores.get('hook', 0):.2f})",
           "setup": f"strongest brief relevance ({setup[0].scores.get('relevance', 0):.2f})",
           "body": f"strongest overall moments (top score {ordered[0].total:.2f})",
           "payoff": f"most standalone moments ({payoff[0].scores.get('standalone', 0):.2f})",
           "close": f"strongest remaining moments (top score {rest[0].total:.2f})"}
    return [TreatmentBeat(role=r, goal=_ROLE_GOALS[r], candidate_ids=[c.candidate_id for c in pools[r]], why=why[r]) for r in _ROLE_GOALS]


def _coverage(project, media: dict) -> dict[str, str]:
    shots: Counter = Counter()
    energy: list[int] = []
    for s in media.get("sources", []):
        shots.update(s.get("shots") or {})
        energy += list(s.get("energy_db") or [])
    faces = sorted({s.get("faces", "none") for s in media.get("sources", [])})
    groups = len(project.load_multicam())
    return {
        "angles": f"{len(groups)} synced multicam group(s)" if groups else "one camera",
        "shots": ", ".join(f"{k} {v}" for k, v in sorted(shots.items())) or "not measured",
        "faces": ", ".join(faces) or "not measured",
        "loudness": f"{min(energy)} to {max(energy)} dB" if energy else "not measured",
        "outline": f"{len(media.get('outline') or [])} timed segment(s) of what is said",
    }


def _direction(brief: Brief, media: dict, request: str) -> tuple[dict[str, str], list[str]]:
    low = request.lower()
    graphics = bool(re.search(_GRAPHICS_RX, low))
    sound = bool(re.search(_SOUND_RX, low))
    bpm = max((m.get("bpm") or 0 for m in media.get("music", [])), default=0)
    if not brief.music:
        music = "effects on the hard cuts and the payoff" if sound else "no music or effects requested"
    else:
        music = "music bed" + (f" at {bpm:g} BPM" if bpm else "") + ("; synthesized hits on the hard cuts and the payoff" if sound else "")
    direction = {
        "captions": f"on, burn-in at {brief.style} pacing" if brief.captions else "off: the brief asked for none",
        "graphics": "titles and lower thirds from the brand kit" if graphics else "none requested: no overlay unless a beat needs a label",
        "sound": music,
        "colour": {"punchy": "neutral correction, matched shots, a punchy look at limited intensity, skin kept natural",
                   "calm": "soft neutral grade with matched shots, skin kept natural"}.get(brief.style, "neutral correction and matched shots, skin kept natural"),
    }
    agents = (["graphics_designer"] if graphics else []) + (["sound_designer"] if sound else [])
    return direction, agents


def _risks(media: dict, cands: list[Candidate], target_ms: int) -> list[str]:
    out = list(media.get("flags") or [])
    if not cands:
        out.append("no candidate moments: the source may have no speech long enough to cut")
        return out
    best = max(c.scores.get("hook", 0.0) for c in cands)
    if best < WEAK_HOOK:
        out.append(f"no strong opening: the best measured hook scores {best:.2f} (below {WEAK_HOOK})")
    material = sum(c.source_end_ms - c.source_start_ms for c in cands)
    if material < target_ms:
        out.append(f"thin material: the candidate moments add up to {material // 1000} s for a {target_ms // 1000} s target")
    return out


def build_treatment(project, request: str, *, brief: Brief | None = None, media: dict | None = None,
                    candidates: list[Candidate] | None = None) -> Treatment:
    brief = brief or parse_brief(request)
    media = build_media_brief(project) if media is None else media
    cands = project.load_candidates() if candidates is None else candidates
    direction, agents = _direction(brief, media, request)
    return Treatment(project_id=project.id, request=request or "", aspect=brief.aspect, target_s=brief.target_duration_s, style=brief.style,
                     structure=_beats(cands), pacing=dict(_PACE[brief.style]), coverage=_coverage(project, media), direction=direction,
                     agents=agents, risks=_risks(media, cands, brief.target_duration_s * 1000),
                     basis={"candidates": str(len(cands)), "media": f"{len(media.get('sources', []))} source(s), "
                            f"{len(media.get('outline', []))} outline item(s)", "created": time.strftime("%Y-%m-%dT%H:%M:%S")})


def treatment_for(project, request: str, *, brief: Brief | None = None, media: dict | None = None,
                  candidates: list[Candidate] | None = None) -> tuple[Treatment, bool]:
    """The saved treatment when it was written for this same request, else a fresh one. Returns (treatment, reused)."""
    t = project.load_treatment()
    if t is not None and t.request == (request or "") and (brief is None or (t.target_s == brief.target_duration_s and t.aspect == brief.aspect)):
        return t, True
    return build_treatment(project, request, brief=brief, media=media, candidates=candidates), False

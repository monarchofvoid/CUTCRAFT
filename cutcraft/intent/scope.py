"""Scope resolution (plan 4.6): UI tags and phrases like 'the intro' become validated ScopeRefs; clips are found with timebase, never guessed.
Scopes are created by code from tags the user made - a model never invents one."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..core.schemas import EditPlan, ScopeRef
from ..core.timebase import layout, plan_duration_ms, timeline_words


@dataclass
class Resolved:
    scope: ScopeRef
    clip_ids: list[str] = field(default_factory=list)
    label: str = "whole video"
    warnings: list[str] = field(default_factory=list)
    ambiguous: bool = False


def clips_in_scope(plan: EditPlan, scope: ScopeRef, transcripts: dict | None = None) -> list[str]:
    pl = layout(plan)
    k = scope.kind
    if k in ("whole", "track"):
        return [p.clip.id for p in pl]
    if k == "clip":
        have = {p.clip.id for p in pl}
        return [c for c in scope.clip_ids if c in have]
    if k == "time_range":
        return [p.clip.id for p in pl if p.tl_start_ms < (scope.end_ms or 0) and (scope.start_ms or 0) < p.tl_end_ms]
    if k == "frame_point":
        t = scope.t_ms or 0
        hit = [p.clip.id for p in pl if p.tl_start_ms <= t < p.tl_end_ms]
        return hit or ([pl[-1].clip.id] if pl and t >= pl[-1].tl_end_ms else [])
    if k == "asset":
        return [p.clip.id for p in pl if p.clip.asset_id in scope.asset_ids]
    if k == "caption_words" and scope.word_range and transcripts is not None:
        lo, hi = scope.word_range
        tw = timeline_words(plan, transcripts)
        ids = {pl[ci].clip.id for i, (_w, _s, _e, ci) in enumerate(tw) if lo <= i <= hi}
        return [p.clip.id for p in pl if p.clip.id in ids]
    return []


def resolve_tags(plan: EditPlan | None, tags: list[dict] | None, transcripts: dict | None = None) -> Resolved:
    """Validate UI-made tags against the CURRENT plan and merge them into one scope. Bad tags are reported, not trusted."""
    tags = tags or []
    if plan is None or not plan.clips or not tags:
        return Resolved(ScopeRef(kind="whole"))
    warns: list[str] = []
    refs: list[ScopeRef] = []
    for t in tags:
        try:
            refs.append(ScopeRef.model_validate(t))
        except Exception as e:  # noqa: BLE001
            warns.append(f"ignored an invalid tag ({str(e)[:80]})")
    dur = plan_duration_ms(plan)
    clip_ids: list[str] = []
    for r in refs:
        if r.kind == "time_range" and (r.start_ms or 0) >= dur:
            warns.append(f"tag {r.label()} is past the end of the video ({dur / 1000:.1f}s): ignored")
            continue
        got = clips_in_scope(plan, r, transcripts)
        if not got and r.kind not in ("element", "track", "whole"):
            warns.append(f"tag {r.label()} does not touch any clip: ignored")
        clip_ids += got
    clip_ids = list(dict.fromkeys(clip_ids))
    if not clip_ids:
        return Resolved(ScopeRef(kind="whole"), [], "whole video", warns)
    pl = {p.clip.id: p for p in layout(plan)}
    if len(refs) == 1 and refs[0].kind in ("time_range",):
        sc = refs[0]
    else:
        sc = ScopeRef(kind="clip", clip_ids=clip_ids)
    a = min(pl[c].tl_start_ms for c in clip_ids)
    b = max(pl[c].tl_end_ms for c in clip_ids)
    return Resolved(sc, clip_ids, f"{a / 1000:.1f}-{b / 1000:.1f}s ({len(clip_ids)} clip{'s' if len(clip_ids) != 1 else ''})", warns)


_ORD = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4, "1st": 0, "2nd": 1, "3rd": 2, "4th": 3, "5th": 4}
_DEICTIC = re.compile(r"\b(this|that|here|these|those)\s+(part|bit|clip|section|segment|moment|shot|line|word|cut)\b|\b(right )?here\b|\bat this point\b", re.I)


def resolve_text(plan: EditPlan | None, text: str, transcripts: dict | None = None) -> Resolved | None:
    """Phrases that name a place in the video. None = the text names no place; Resolved.ambiguous = it points ('this part') but nothing was tagged."""
    if plan is None or not plan.clips:
        return None
    low = text.lower()
    pl = layout(plan)
    dur = plan_duration_ms(plan)

    def of(clips, why) -> Resolved:
        ids = [p.clip.id for p in clips]
        a, b = min(p.tl_start_ms for p in clips), max(p.tl_end_ms for p in clips)
        return Resolved(ScopeRef(kind="clip", clip_ids=ids), ids, f"{why} ({a / 1000:.1f}-{b / 1000:.1f}s)")

    m = re.search(r"\b(?:from|between)\s+(\d{1,2}):(\d{2})\s+(?:to|and|-)\s+(\d{1,2}):(\d{2})\b", low) or None
    if m:
        a, b = (int(m.group(1)) * 60 + int(m.group(2))) * 1000, (int(m.group(3)) * 60 + int(m.group(4))) * 1000
        if b > a and a < dur:
            sc = ScopeRef(kind="time_range", start_ms=a, end_ms=min(b, dur))
            ids = clips_in_scope(plan, sc)
            return Resolved(sc, ids, sc.label())
    m = re.search(r"\b(?:from|between)\s+(\d{1,3})\s*s?\s+(?:to|and|-)\s+(\d{1,3})\s*(?:s|sec|secs|seconds)\b", low)
    if m:
        a, b = int(m.group(1)) * 1000, int(m.group(2)) * 1000
        if b > a and a < dur:
            sc = ScopeRef(kind="time_range", start_ms=a, end_ms=min(b, dur))
            return Resolved(sc, clips_in_scope(plan, sc), sc.label())
    m = re.search(r"\bfirst\s+(\d{1,2})\s*(?:s|sec|secs|seconds)\b", low)
    if m:
        sc = ScopeRef(kind="time_range", start_ms=0, end_ms=max(1000, min(dur, int(m.group(1)) * 1000)))
        return Resolved(sc, clips_in_scope(plan, sc), sc.label())
    m = re.search(r"\blast\s+(\d{1,2})\s*(?:s|sec|secs|seconds)\b", low)
    if m:
        sc = ScopeRef(kind="time_range", start_ms=max(0, dur - int(m.group(1)) * 1000), end_ms=dur)
        return Resolved(sc, clips_in_scope(plan, sc), sc.label())
    m = re.search(r"\b(first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th)\s+(?:clip|part|section|segment|shot)\b", low)
    if m and _ORD[m.group(1)] < len(pl):
        return of([pl[_ORD[m.group(1)]]], f"{m.group(1)} clip")
    if re.search(r"\b(intro|opening|beginning|opener|the start|the hook)\b", low):
        return of([pl[0]], "the opening")
    if re.search(r"\b(outro|ending|the end|closing|last (?:clip|part|section|bit)|final (?:clip|part|section))\b", low):
        return of([pl[-1]], "the ending")
    m = re.search(r"\b(?:where|when)\s+(?:\w+\s+){0,2}?(?:talk|speak|say|mention|discuss)\w*\s+about\s+(.+?)(?:$|[.,;!?])", low) or \
        re.search(r"\b(?:the\s+)?(?:part|bit|section|moment|clip)\s+(?:about|on)\s+(.+?)(?:$|[.,;!?])", low)
    if m and transcripts and any(not t.is_placeholder for t in transcripts.values()):
        norm = lambda s: re.sub(r"[^\w\u0900-\u097F]+", "", s.lower())  # noqa: E731
        want = [w for w in (norm(t) for t in m.group(1).split()) if w]
        spoken = timeline_words(plan, transcripts)
        texts = [norm(x[0].text) for x in spoken]
        want_at = [i for i in range(len(texts)) if texts[i:i + len(want)] == want] if want else []
        if want_at:
            ids = {pl[spoken[i][3]].clip.id for i in want_at}
            return of([p for p in pl if p.clip.id in ids], f"where you say '{m.group(1).strip()}'")
        return Resolved(ScopeRef(kind="whole"), [], "unspecified", [], ambiguous=True)  # named a topic we cannot find: ask instead of guessing
    if _DEICTIC.search(low):
        return Resolved(ScopeRef(kind="whole"), [], "unspecified", [], ambiguous=True)
    return None

"""Editor Brain. The model makes creative choices; ordinary code does all timing, bounds and arithmetic.

  brief -> constraints -> ranked candidates -> story selection (model) -> clips built from REAL candidate times
        -> validate / repair -> EditPlan.      Revisions go through the same tool registry as manual edits.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from ..analysis.pipeline import refresh_candidates
from ..core import ops
from ..core.ops import OpContext, OpError
from ..core.schemas import Brief, Candidate, Clip, EditPlan, OutputProfile, Transition
from ..core.store import Project, new_id
from ..core.timebase import clip_length_ms, plan_duration_ms, words_for_clip
from .embeddings import cluster_vectors, embed_texts
from ..learning import profile_for, notes as style_notes
from .brief import parse_brief
from .media_brief import build_media_brief
from .playbooks import for_agent
from .providers.base import ModelProvider, StorySelection
from .providers.mock import MockProvider
from .treatment import treatment_for


class PlanError(RuntimeError):
    pass


def make_ctx(project: Project, actor: str = "user") -> OpContext:
    return OpContext(assets={a.asset_id: a for a in project.assets()}, transcripts=project.transcripts(), actor=actor)  # type: ignore[arg-type]


@dataclass
class StoryPlan:
    """Everything the story step decides, before it becomes an EditPlan. Shared by the legacy path and the story_editor agent."""
    brief: Brief
    clips: list
    title: str
    story: list
    provenance: dict
    candidates: list


def plan_story(project: Project, brief_text: str, provider: ModelProvider, *, target_duration_s: int | None = None, aspect: str | None = None,
               progress: Callable[[str, float, str], None] | None = None, treatment=None) -> StoryPlan:
    prog = progress or (lambda *_: None)
    brief = parse_brief(brief_text)
    if target_duration_s:
        brief = brief.model_copy(update={"target_duration_s": max(5, min(180, target_duration_s))})
    if aspect in ("9:16", "1:1", "16:9"):
        brief = brief.model_copy(update={"aspect": aspect})

    prog("candidates", 0.1, "ranking moments against the brief")
    cands = refresh_candidates(project, brief)
    if not cands:
        raise PlanError("no usable moments found. Run analysis first, or the footage has no speech long enough to cut (min ~6 s).")
    by_id = {c.candidate_id: c for c in cands}
    budget = brief.target_duration_s * 1000

    # R3.6: semantic topic segmentation + repeated-take detection drive candidate selection.
    # Embed candidate transcript texts, cluster into topics, and collapse near-duplicates
    # (repeated takes) to the highest-scoring take. This keeps the story topically diverse
    # and avoids picking two versions of the same moment.
    embed = embed_texts(project, [c.transcript_text for c in cands])
    topics: list[list[str]] = []
    near_dups: list[dict] = []
    if embed.get("provider") != "none" and embed.get("vectors"):
        vecs = embed["vectors"]
        keys = embed.get("keys") or [c.candidate_id for c in cands]
        try:
            topics, near_dups = cluster_vectors(keys, vecs,
                                                float(embed.get("topic_similarity", 0.45)),
                                                float(embed.get("near_duplicate_cosine", 0.82)))
        except ValueError:
            topics, near_dups = [], []
    # Collapse near-duplicates: keep the highest-scoring take from each duplicate pair.
    dup_ids = {d["candidate_ids"][1] for d in near_dups if len(d["candidate_ids"]) >= 2}
    dup_map = {d["candidate_ids"][1]: d["candidate_ids"][0] for d in near_dups if len(d["candidate_ids"]) >= 2}
    diversified: list[Candidate] = []
    seen_topics: set[int] = set()
    for c in cands:
        if c.candidate_id in dup_ids:
            continue  # skip repeated takes; the primary take is kept below
        diversified.append(c)
    # Re-add the primary (kept) side of each near-dup pair if it was also dropped.
    primary_ids = {d["candidate_ids"][0] for d in near_dups if len(d["candidate_ids"]) >= 2}
    for c in cands:
        if c.candidate_id in primary_ids and c.candidate_id not in {x.candidate_id for x in diversified}:
            diversified.append(c)
    # Topic diversity: prefer at most one clip per topic cluster.
    topic_map: dict[str, int] = {}
    for ti, topic in enumerate(topics):
        for cid in topic.get("candidate_ids", []):
            topic_map[cid] = ti
    topic_diversified: list[Candidate] = []
    for c in diversified:
        ti = topic_map.get(c.candidate_id)
        if ti is not None and ti in seen_topics:
            continue  # skip: another clip already represents this topic
        if ti is not None:
            seen_topics.add(ti)
        topic_diversified.append(c)
    sel_cands = topic_diversified if topic_diversified else cands
    embed_note = f"semantic: {len(topics)} topic cluster(s), {len(near_dups)} repeated-take pair(s), {len(sel_cands)}/{len(cands)} candidates after topic+dup filtering"

    prog("story", 0.35, f"reading the footage, then choosing the story ({provider.name})")
    media = build_media_brief(project)
    if treatment is not None:
        tr, reused = treatment, True
    else:
        tr, reused = treatment_for(project, brief_text, brief=brief, media=media, candidates=cands)
    project.save_treatment(tr)
    books = for_agent("story_editor")
    memory = style_notes(profile_for(project))
    sel, note = _select(provider, brief, sel_cands, budget, media, tr, books.text, memory)
    note = f"{note}; {embed_note}"
    clips = _build_clips(sel, by_id, brief)
    if not clips:  # model produced nothing usable -> deterministic planner
        sel, note = MockProvider().select_story(brief.model_dump(), [c.model_dump() for c in cands[:25]], budget), "fallback: model output unusable, used rule-based planner"
        clips = _build_clips(sel, by_id, brief)
    if not clips:
        raise PlanError("could not assemble any clip from the candidates")

    prog("assemble", 0.7, "fitting the story to the duration budget")
    transcripts = project.transcripts()
    probe = EditPlan(project_id=project.id, clips=clips)
    clips = _fit_budget(probe, by_id, budget)

    # R3.6: tangent/preamble detection - flag if the hook opens mid-sentence (dropping into
    # the middle of a spoken phrase instead of starting cleanly). Cold-open construction uses
    # reordering/trimming only, never rewording, so a mid-sentence start is a discoverable defect.
    hook_clip = clips[0] if clips else None
    preamble_note = ""
    if hook_clip:
        t = transcripts.get(hook_clip.asset_id)
        if t and not t.is_placeholder and t.words:
            mid_word = [w for w in t.words if w.start_ms < hook_clip.src_in_ms < w.end_ms]
            if mid_word:
                preamble_note = f"hook opens mid-word on '{mid_word[0].text}' ({mid_word[0].start_ms}-{mid_word[0].end_ms}ms): trim to a clean start or reorder to a different hook"
    if preamble_note:
        note = f"{note}; {preamble_note}"
    story = [f"{b.role}: {by_id[b.candidate_id].transcript_text[:90]}" for b in sel.beats if b.candidate_id in by_id]
    prov = {"planner": provider.name, "note": note, "asr": ",".join(sorted({t.model for t in transcripts.values()})), "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "media": f"{len(media['sources'])} source(s), {len(media['outline'])} outline item(s), {len(media['flags'])} flag(s)",
            "treatment": f"{len(tr.structure)} beat(s), {len(tr.risks)} risk(s), {'reused' if reused else 'built'}",
            "playbooks": ", ".join(books.refs) or "none", "style_memory": "empty" if not memory else "used",
            "embeddings": embed_note}
    return StoryPlan(brief=brief, clips=clips, title=sel.title or "Untitled cut", story=story, provenance=prov, candidates=cands)


def generate_plan(project: Project, brief_text: str, provider: ModelProvider, *, target_duration_s: int | None = None, aspect: str | None = None,
                  progress: Callable[[str, float, str], None] | None = None) -> EditPlan:
    """Legacy one-shot path (kept as a thin wrapper; the agent run produces the same plan through the Ops Registry)."""
    prog = progress or (lambda *_: None)
    sp = plan_story(project, brief_text, provider, target_duration_s=target_duration_s, aspect=aspect, progress=progress)
    brief = sp.brief
    assets = {a.asset_id: a for a in project.assets()}
    music = next((a for a in assets.values() if a.role == "music"), None)
    transcripts = project.transcripts()
    placeholder = any(t.is_placeholder for t in transcripts.values())
    plan = EditPlan(project_id=project.id, profile=OutputProfile.for_aspect(brief.aspect), brief=brief, title=sp.title, clips=sp.clips)
    plan.captions = plan.captions.model_copy(update={"enabled": brief.captions and not placeholder})
    if music and brief.music:
        plan.audio = plan.audio.model_copy(update={"music_asset_id": music.asset_id})
    plan.story = sp.story
    plan.provenance = sp.provenance
    ctx = make_ctx(project, "ai")
    plan = _repair(plan, ctx)
    plan.warnings = ops.validate_plan(plan, ctx)
    prog("done", 1.0, "first draft ready")
    return project.commit_plan(plan, "AI first draft", "ai", {"brief": brief_text})


def _select(provider: ModelProvider, brief: Brief, cands: list[Candidate], budget: int, media: dict | None = None, treatment=None,
            playbook: str = "", style_memory: str = "") -> tuple[StorySelection, str]:
    top = [c.model_dump() for c in cands[:25]]
    payload = {**brief.model_dump(), "media": media or {}, "treatment": treatment.model_dump() if treatment is not None else {},
               "playbook": playbook, "style_memory": style_memory}
    try:
        return provider.select_story(payload, top, budget), "ok"
    except Exception as e:  # network, schema, parse - never fatal, the deterministic planner always works
        return MockProvider().select_story(payload, top, budget), f"fallback after {type(e).__name__}: {str(e)[:100]}"


def _build_clips(sel: StorySelection, by_id: dict[str, Candidate], brief: Brief) -> list[Clip]:
    clips: list[Clip] = []
    seen: set[str] = set()
    for b in sel.beats:
        c = by_id.get(b.candidate_id)  # unknown ids from a model are ignored, never trusted
        if not c or c.candidate_id in seen:
            continue
        seen.add(c.candidate_id)
        trans = Transition() if (not clips or brief.style != "calm") else Transition(kind="dissolve", duration_ms=300)
        clips.append(Clip(id=new_id("clip"), asset_id=c.asset_id, src_in_ms=c.source_start_ms, src_out_ms=c.source_end_ms, role=b.role if clips or b.role == "hook" else "hook",
                          candidate_id=c.candidate_id, reason=b.why or ", ".join(c.reason_codes[:3]), transition_in=trans))
    if clips:
        clips[0] = clips[0].model_copy(update={"role": "hook", "transition_in": Transition()})
    return clips


def _fit_budget(plan: EditPlan, by_id: dict[str, Candidate], budget: int) -> list[Clip]:
    clips = list(plan.clips)
    cur = EditPlan(project_id=plan.project_id, clips=clips)
    while plan_duration_ms(cur) > budget * 1.25 and len(clips) > 1:  # drop the weakest non-hook beat
        worst = min(range(1, len(clips)), key=lambda i: by_id[clips[i].candidate_id].total if clips[i].candidate_id in by_id else 0)
        clips.pop(worst)
        cur = cur.model_copy(update={"clips": clips})
    return clips


def _repair(plan: EditPlan, ctx: OpContext) -> EditPlan:
    """Drop clips that fail validation instead of failing the whole plan; record what happened."""
    good, notes = [], []
    for c in plan.clips:
        a = ctx.assets.get(c.asset_id)
        if a is None or c.src_out_ms > a.duration_ms + 50:
            notes.append(f"dropped {c.id}: outside source bounds")
            continue
        good.append(c)
    plan.clips = good
    if notes:
        plan.provenance["repairs"] = "; ".join(notes)
    if not plan.clips:
        raise PlanError("every planned clip failed validation")
    return plan


# ----------------------------------------------------------------------------- revisions
def summarize(project: Project, plan: EditPlan) -> dict:
    cands = {c.candidate_id: c for c in project.load_candidates()}
    ts = project.transcripts()
    rows = []
    for i, c in enumerate(plan.clips):
        words = words_for_clip(c, ts.get(c.asset_id))
        cand = cands.get(c.candidate_id or "")
        rows.append({"id": c.id, "index": i, "role": c.role, "src_in_ms": c.src_in_ms, "src_out_ms": c.src_out_ms, "seconds": round(clip_length_ms(c) / 1000, 1), "speed": c.speed,
                     "zoom": c.crop.zoom, "locked": c.locked, "text": " ".join(w.text for w in words)[:140], "hook": cand.scores.get("hook", 0) if cand else 0, "score": cand.total if cand else 0})
    return {"title": plan.title, "total_seconds": round(plan_duration_ms(plan) / 1000, 1), "target_seconds": plan.brief.target_duration_s, "clips": rows,
            "captions": plan.captions.model_dump(), "audio": plan.audio.model_dump(), "overlays": [o.model_dump() for o in plan.overlays]}


def revise_plan(project: Project, feedback: str, provider: ModelProvider) -> dict:
    plan = project.plan()
    if plan is None:
        raise PlanError("there is no edit yet - generate a first draft first")
    summary = summarize(project, plan)
    catalog = ops.catalog()
    ctx = make_ctx(project, "ai")
    errors: list[str] = []
    applied: list[str] = []
    explanation = ""
    cur = plan
    for attempt in range(2):
        try:
            proposal = provider.propose_ops(summary, feedback, catalog, errors or None)
        except Exception as e:  # noqa: BLE001
            proposal = MockProvider().propose_ops(summary, feedback, catalog)
            proposal.explanation = f"(model unavailable: {type(e).__name__}; used built-in rules) " + proposal.explanation
        explanation = proposal.explanation
        errors, trial, applied = [], plan, []
        for req in proposal.ops:
            try:
                trial, msg, _w = ops.execute(trial, req.tool, req.params, ctx)
                applied.append(msg)
            except OpError as e:
                errors.append(f"{req.tool}: {e}")
        if applied or not errors:
            cur = trial
            break
    if applied:
        cur = project.commit_plan(cur, f"AI: {feedback[:60]}", "ai", {"feedback": feedback, "applied": applied})
    return {"applied": applied, "rejected": errors, "explanation": explanation, "plan": cur.model_dump(), "changed": bool(applied)}

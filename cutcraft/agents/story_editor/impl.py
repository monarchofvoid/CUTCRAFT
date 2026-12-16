from __future__ import annotations

from ...brain.providers.mock import MockProvider
from ..base import Agent, AgentContext, AgentOutput


class StoryEditor(Agent):
    def health(self, settings):
        from ...brain.providers.base import get_provider

        p = get_provider(settings)
        return ("degraded", "no local LLM reachable: using the rule-based story planner") if p.name.startswith("mock") else ("available", p.name)

    def run(self, ctx: AgentContext) -> AgentOutput:
        o = ctx.objective
        if ctx.use_fallback:
            ctx.provider = MockProvider()
        if ctx.plan.clips and o.get("directives"):
            return self._revise(ctx)
        res = ctx.toolbelt.call("plan_story", brief=o.get("brief", ""), target_duration_s=o.get("target_duration_s"), aspect=o.get("aspect"))
        run_note = res["provenance"].get("note", "ok")
        prov = {**res["provenance"], "run": ctx.run_id}
        batch = [{"tool": "init_plan", "params": {"brief": res["brief"], "title": res["title"], "story": res["story"], "provenance": prov}}]
        for c in res["clips"]:
            batch.append({"tool": "add_clip", "params": {"asset_id": c["asset_id"], "src_in_ms": c["src_in_ms"], "src_out_ms": c["src_out_ms"], "role": c["role"], "candidate_id": c["candidate_id"],
                                                         "reason": c["reason"], "transition_kind": c["transition_in"]["kind"], "transition_ms": c["transition_in"]["duration_ms"], "snap_to_words": False}})
        cands = {x["candidate_id"]: x for x in ctx.toolbelt.call("list_candidates")}
        out = AgentOutput(ops=batch)
        hook = cands.get(res["clips"][0]["candidate_id"]) if res["clips"] else None
        if hook:
            why = ", ".join(hook["reason_codes"][:3]) or "top ranked"
            out.decision_notes.append(f"opened on {hook['candidate_id']} as the hook ({why}; hook score {hook['scores'].get('hook', 0):.2f})")
            if hook["scores"].get("hook", 0) < ctx.rules["weak_hook_score"]:
                out.discoveries.append(f"the source has no strong hook: the best opening scored {hook['scores'].get('hook', 0):.2f}")
        out.decision_notes.append(f"{len(res['clips'])} beat(s) selected from {res['candidate_count']} candidate moments" + ("" if run_note == "ok" else f" ({run_note})"))
        if ctx.use_fallback:
            out.decision_notes.append("used the deterministic fallback selection")
        out.handoffs["captioner"] = "Brief keywords: " + (", ".join(res["brief"]["keywords"][:6]) or "none")
        out.handoffs["mixer"] = f"Style: {res['brief']['style']}; music {'wanted' if res['brief']['music'] else 'not wanted'}."
        out.blackboard["story"] = {"title": res["title"], "beats": res["story"]}
        out.data = {"brief": res["brief"], "candidate_ids": [c["candidate_id"] for c in res["clips"]]}
        return out


    # ------------------------------------------------------------------------------------------------ revise mode
    def _revise(self, ctx: AgentContext) -> AgentOutput:
        """Re-plan the story for a revision. Brief flags (captions/music/style/aspect) the user already settled are kept; locked clips stay put."""
        from ...core.txn import _locked_clip_ids
        from ...core.timebase import clip_length_ms, plan_duration_ms
        from ...qa.requirements import content_tokens

        plan, o = ctx.plan, ctx.objective
        dirs = {d["change_type"]: d.get("params", {}) for d in o["directives"]}
        notes: list[str] = []
        text = plan.brief.text
        target = plan.brief.target_duration_s
        if "content.retarget" in dirs:
            p = dirs["content.retarget"]
            target = int(p["target_s"]) if p.get("target_s") else max(5, min(180, round(plan_duration_ms(plan) / 1000 * (1 + p.get("delta_pct", 0) / 100))))
            notes.append(f"new target length {target}s")
        want_phrase = (dirs.get("content.include") or {}).get("phrase") or (dirs.get("content.hook") or {}).get("opens_with")
        if (dirs.get("content.include") or {}).get("phrase"):
            text += " " + dirs["content.include"]["phrase"]
        locked = _locked_clip_ids(plan)
        locked_clips = [c for c in plan.clips if c.id in locked]
        budget_s = max(5, target - round(sum(clip_length_ms(c) for c in locked_clips) / 1000)) if locked_clips else target
        res = ctx.toolbelt.call("plan_story", brief=text, target_duration_s=budget_s, aspect=plan.brief.aspect)
        cands = {x["candidate_id"]: x for x in ctx.toolbelt.call("list_candidates")}
        clips = [dict(c) for c in res["clips"]]
        if locked_clips:  # never re-pick material that overlaps a locked clip
            clips = [c for c in clips if not any(c["asset_id"] == l.asset_id and c["src_in_ms"] < l.src_out_ms and l.src_in_ms < c["src_out_ms"] for l in locked_clips)]
        brief = {**res["brief"], "captions": plan.brief.captions, "music": plan.brief.music, "style": plan.brief.style, "aspect": plan.brief.aspect, "target_duration_s": target,
                 "text": plan.brief.text if "content.include" not in dirs else text, "keywords": list(dict.fromkeys(plan.brief.keywords + res["brief"].get("keywords", [])))[:12]}
        cur_hook = next((c.candidate_id for c in plan.clips if c.role == "hook"), None)

        if "content.rework" in dirs and {c["candidate_id"] for c in clips} == {c.candidate_id for c in plan.clips if c.candidate_id} and len(clips) > 1:
            used = {c["candidate_id"] for c in clips}
            spare = [x for x in sorted(cands.values(), key=lambda x: -x["total"]) if x["candidate_id"] not in used and not any(x["asset_id"] == c["asset_id"] and x["source_start_ms"] < c["src_out_ms"] and c["src_in_ms"] < x["source_end_ms"] for c in clips)]
            if spare:
                weak = min((c for c in clips if c["role"] != "hook"), key=lambda c: cands.get(c["candidate_id"], {}).get("total", 0), default=None)
                if weak is not None:
                    x = spare[0]
                    clips[clips.index(weak)] = {**weak, "candidate_id": x["candidate_id"], "asset_id": x["asset_id"], "src_in_ms": x["source_start_ms"], "src_out_ms": x["source_end_ms"], "reason": "swapped in for a different version"}
                    notes.append("swapped one beat for the next-best moment to make a different version")

        if ("content.hook" in dirs or want_phrase) and clips and not (clips[0].get("candidate_id") in locked):
            pick = None
            toks = content_tokens(want_phrase or "")
            if want_phrase and toks:
                scored = sorted(((sum(t in x["transcript_text"].lower() for t in toks) / len(toks), x["scores"].get("hook", 0), x) for x in cands.values()), key=lambda r: (-r[0], -r[1]))
                if scored and scored[0][0] >= 0.6:
                    pick = scored[0][2]
            if pick is None and "content.hook" in dirs and not want_phrase:
                pool = [c for c in clips if c["candidate_id"] != cur_hook]
                alt = max(pool, key=lambda c: cands.get(c["candidate_id"], {}).get("scores", {}).get("hook", 0), default=None)
                if alt is None:
                    others = [x for x in cands.values() if x["candidate_id"] != cur_hook and x["candidate_id"] not in {c["candidate_id"] for c in clips}]
                    pick = max(others, key=lambda x: x["scores"].get("hook", 0), default=None)
                else:
                    pick = cands.get(alt["candidate_id"])
            if pick is not None:
                existing = next((c for c in clips if c["candidate_id"] == pick["candidate_id"]), None)
                if existing is None:
                    existing = {"asset_id": pick["asset_id"], "src_in_ms": pick["source_start_ms"], "src_out_ms": pick["source_end_ms"], "role": "hook", "candidate_id": pick["candidate_id"],
                                "reason": "chosen to open the video", "transition_in": {"kind": "cut", "duration_ms": 0}}
                    if len(clips) > 1:
                        clips.pop()   # keep the length: the weakest-placed (last) beat makes room
                else:
                    clips.remove(existing)
                clips = [{**existing, "role": "hook"}] + [{**c, "role": "body" if c["role"] == "hook" else c["role"]} for c in clips]
                notes.append(f"new opening: {pick['candidate_id']} (hook score {pick['scores'].get('hook', 0):.2f})" + (f" matching '{want_phrase}'" if want_phrase else ""))
            else:
                out_warn = "no better hook was found in the footage" if "content.hook" in dirs else ""
                if out_warn:
                    notes.append(out_warn)

        out = AgentOutput()
        prov = {**res["provenance"], "run": ctx.run_id}
        if locked_clips:
            batch = [{"tool": "delete_clip", "params": {"clip_id": c.id}} for c in plan.clips if c.id not in locked]
            notes.append(f"kept {len(locked_clips)} locked clip(s) and re-planned the rest")
        else:
            batch = [{"tool": "init_plan", "params": {"brief": brief, "title": res["title"] or plan.title, "story": res["story"], "provenance": prov, "keep_presentation": True}}]
            if plan.overlays or plan.sounds:
                notes.append(f"kept {len(plan.overlays)} title(s) and {len(plan.sounds)} sound(s); check their timing against the new cut")
        for c in clips:
            batch.append({"tool": "add_clip", "params": {"asset_id": c["asset_id"], "src_in_ms": c["src_in_ms"], "src_out_ms": c["src_out_ms"], "role": c["role"], "candidate_id": c.get("candidate_id"),
                                                         "reason": c.get("reason", ""), "transition_kind": c["transition_in"]["kind"], "transition_ms": c["transition_in"]["duration_ms"], "snap_to_words": False}})
        out.ops = batch
        out.decision_notes += notes or ["re-planned the story with the same settings"]
        out.decision_notes.append(f"{len(clips)} beat(s) selected from {res['candidate_count']} candidate moments")
        out.blackboard["story"] = {"title": res["title"], "beats": res["story"]}
        out.data = {"brief": brief, "candidate_ids": [c["candidate_id"] for c in clips], "revise": True}
        out.cached = False
        return out


AGENT = StoryEditor

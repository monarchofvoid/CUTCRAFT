"""Deterministic offline provider: a real (not fake) editor brain built from measured signals + rules.
Same fixture -> same plan, so tests and UI development never need a model. Also the fallback when no LLM is reachable."""
from __future__ import annotations

import re

from .base import Beat, OpList, OpRequest, ProviderUnsupported, RevisionProposal, RunProposal, StorySelection, ToolTurn

_ST = set("the a an and of to in is it that this for on with as are was be you i we they".split())


def _toks(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-zA-Z\u0900-\u097F]{3,}", t.lower()) if w not in _ST}


class MockProvider:
    name = "mock:rules-v1"

    _CAPS = {
        "tier": "basic",
        "capabilities": {
            "json_choices": True,
            "structured_output": False,
            "native_tools": False,
            "vision": False,
            "revision": False,
            "run_plan": False,
        },
    }

    def select_story(self, brief: dict, candidates: list[dict], budget_ms: int) -> StorySelection:
        chosen: list[dict] = []
        used = 0
        for c in sorted(candidates, key=lambda c: c["total"], reverse=True):
            d = c["source_end_ms"] - c["source_start_ms"]
            if used + d > budget_ms * 1.15 and chosen:
                continue
            ct = _toks(c["transcript_text"])
            if any(c["asset_id"] == o["asset_id"] and c["source_start_ms"] < o["source_end_ms"] and o["source_start_ms"] < c["source_end_ms"] for o in chosen):
                continue
            if any(len(ct & _toks(o["transcript_text"])) / max(1, len(ct | _toks(o["transcript_text"]))) > 0.5 for o in chosen):
                continue  # novelty: skip repeats of the same point
            chosen.append(c)
            used += d
            if used >= budget_ms * 0.85 or len(chosen) >= 6:
                break
        if not chosen:
            return StorySelection()
        hook = max(chosen, key=lambda c: (c["scores"].get("hook", 0), c["total"]))
        rest = sorted((c for c in chosen if c is not hook), key=lambda c: (c["asset_id"], c["source_start_ms"]))  # keep source order for coherence
        ordered = [hook] + rest
        beats = []
        for i, c in enumerate(ordered):
            role = "hook" if i == 0 else ("payoff" if i == len(ordered) - 1 and len(ordered) > 2 else "setup" if i == 1 and len(ordered) > 3 else "body")
            beats.append(Beat(candidate_id=c["candidate_id"], role=role, why=", ".join(c["reason_codes"][:4]) or "top ranked"))
        return StorySelection(title=(brief.get("text") or "")[:60] or "Untitled cut", beats=beats)

    def interpret_revision(self, text: str, plan_summary: dict, changes: list[dict]) -> RevisionProposal:
        """Offline there is no model: the regex interpreter in intent.revision is the brain, so it gets no directives here."""
        return RevisionProposal(note="offline: the built-in rules read the request")

    def plan_run(self, text: str, summary: dict, agents: list[dict], canonical: list[str]) -> RunProposal:
        """Offline there is no model: the template / change-type table schedules the agents."""
        return RunProposal(note="offline: the built-in schedule stands")

    def chat_json(self, system: str, user: str) -> dict:
        """No model to ask: agents keep their deterministic behaviour."""
        return {}

    def chat_structured(self, system: str, user: str, schema):
        raise ProviderUnsupported("the offline mock provider has no model for structured output")

    def chat_tools(self, system: str, user: str, tools: list[dict]) -> ToolTurn:
        raise ProviderUnsupported("the offline mock provider has no model for native tool calling")

    def describe_frames(self, images: list, prompt: str) -> str:
        raise ProviderUnsupported("the offline mock provider has no vision model")

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        raise ProviderUnsupported("the offline mock provider has no embedding model")

    def propose_ops(self, s: dict, feedback: str, tools: list[dict], errors: list[str] | None = None) -> OpList:
        f = feedback.lower()
        ops: list[OpRequest] = []
        notes: list[str] = []
        unlocked = [c for c in s["clips"] if not c["locked"]]
        cap = s["captions"]

        def add(tool: str, **params):
            ops.append(OpRequest(tool=tool, params=params))

        if re.search(r"(caption|subtitle)s?.*(bigger|larger|huge|increase)|(bigger|larger).*(caption|subtitle|text)", f):
            add("set_caption_style", size=min(200, cap["size"] + 14))
        if re.search(r"(caption|subtitle)s?.*(smaller|tiny|decrease)|(smaller).*(caption|subtitle|text)", f):
            add("set_caption_style", size=max(24, cap["size"] - 14))
        if re.search(r"(no|remove|hide|turn off|disable) (the )?(captions?|subtitles?)", f):
            add("set_caption_style", enabled=False)
        elif re.search(r"(add|show|turn on|enable) (the )?(captions?|subtitles?)", f):
            add("set_caption_style", enabled=True)
        for preset in ("boxed", "clean", "minimal", "pop"):
            if re.search(rf"\b{preset}\b.*(caption|subtitle|style)|(caption|subtitle).*\b{preset}\b", f):
                add("set_caption_style", preset=preset)
                break
        m = re.search(r"captions?.*\b(top|center|centre|middle|bottom)\b", f)
        if m:
            add("set_caption_style", position="center" if m.group(1) in ("centre", "middle") else m.group(1))
        if re.search(r"(lower|reduce|quieter|turn down|softer).*(music|bed|background)|music.*(too loud|quieter|lower)", f):
            add("set_audio_mix", music_gain_db=max(-48, s["audio"]["music_gain_db"] - 6))
        if re.search(r"(raise|louder|turn up|increase).*(music)", f):
            add("set_audio_mix", music_gain_db=min(0, s["audio"]["music_gain_db"] + 6))
        if re.search(r"(no|remove|without) (the )?(background )?music", f):
            add("set_audio_mix", clear_music=True)
        if re.search(r"(shorten|remove|cut|tighten|trim|delete).*(pause|silence|dead air|gaps)|tighten|jump ?cut", f):
            add("tighten_silences", max_gap_ms=400 if re.search(r"tight|aggressive|jump", f) else 500)
        if re.search(r"(stronger|better|bolder|punchier).*(open|hook|intro|start)|open with|start with (the )?best", f) and len(s["clips"]) > 1:
            best = max((c for c in unlocked), key=lambda c: c.get("hook", 0), default=None)
            if best and best["index"] != 0 and not s["clips"][0]["locked"]:
                add("move_clip", clip_id=best["id"], to_index=0)
            else:
                notes.append("the opening is already the strongest hook available")
        if re.search(r"\b(faster|speed up|quicker|snappier)\b", f):
            for c in unlocked:
                add("set_speed", clip_id=c["id"], speed=min(2.0, round(c["speed"] * 1.1, 2)))
        if re.search(r"\b(slower|slow down)\b", f):
            for c in unlocked:
                add("set_speed", clip_id=c["id"], speed=max(0.5, round(c["speed"] * 0.9, 2)))
        if re.search(r"(add|use|with) (a )?(fade|dissolve|smooth) ?(transitions?)?|transitions?", f) and not re.search(r"no transition|hard cut", f):
            for c in unlocked:
                if c["index"] > 0:
                    add("set_transition", clip_id=c["id"], kind="dissolve" if "dissolve" in f else "fade", duration_ms=350)
        if re.search(r"hard cuts?|no transitions?", f):
            for c in unlocked:
                if c["index"] > 0:
                    add("set_transition", clip_id=c["id"], kind="cut", duration_ms=0)
        if re.search(r"zoom in|punch in|closer", f):
            for c in unlocked:
                add("set_crop", clip_id=c["id"], zoom=min(3.0, round(c["zoom"] + 0.15, 2)))
        if re.search(r"blur(red)? (background|backdrop)|fit (the )?(whole|full) (frame|video)|no crop|don't crop", f):
            for c in unlocked:
                add("set_crop", clip_id=c["id"], mode="blur_fit")
        m = re.search(r"(?:add|put|insert)\s+(?:a\s+)?title[:\s]+[\"“']?(.+?)[\"”']?\s*$", feedback, re.I)
        if m:
            add("add_overlay", text=m.group(1)[:120], kind="title", start_ms=0, duration_ms=2500)
        if re.search(r"\b(shorter|trim it down|too long|cut it down)\b", f) and len(unlocked) > 1:
            worst = min(unlocked, key=lambda c: c.get("score", 0))
            add("delete_clip", clip_id=worst["id"])
        if not ops and s["clips"] and not unlocked:
            return OpList(explanation="Every clip is locked, so I left the timeline alone. Unlock a clip to let the AI change it.")
        if not ops:
            return OpList(explanation="I couldn't map that to an edit with the built-in rules. Try: 'tighten the pauses', 'make captions larger', 'lower the music', 'open with the strongest hook', 'add a title: ...', or connect a local LLM for free-form requests. " + " ".join(notes))
        return OpList(ops=ops, explanation="Applied: " + ", ".join(sorted({o.tool for o in ops})) + ". " + " ".join(notes))

    # ------------------------------------------------------------------ capabilities / tier enforcement
    @property
    def capabilities(self) -> dict:
        return self._CAPS

    def supports(self, feature: str) -> bool:
        return bool(self._CAPS["capabilities"].get(feature))

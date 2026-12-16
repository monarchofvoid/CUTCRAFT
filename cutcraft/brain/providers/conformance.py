"""Provider conformance (Phase 0 deliverable). Run it against YOUR model before trusting the story editor with it:

    cutcraft conformance --url http://127.0.0.1:11434/v1 --model qwen3:8b

It checks the behaviours the platform depends on: strict JSON, choosing only given ids, proposing only real tools with valid
parameters, and latency. A model that fails is not unusable - the planner falls back to the rule-based path - but you should know."""
from __future__ import annotations

import json
import time

from ...core import ops
from .base import StorySelection

CANDS = [{"candidate_id": f"c{i:03d}", "asset_id": "a", "source_start_ms": i * 20000, "source_end_ms": i * 20000 + 9000, "transcript_text": t, "scores": {"hook": h, "energy": 0.5, "relevance": 0.4, "standalone": 1.0},
          "reason_codes": ["complete_thought"], "warnings": [], "total": 0.6 - i * 0.05, "first_word": 0, "last_word": 1}
         for i, (t, h) in enumerate([("Most founders make the same pricing mistake in their first year.", 0.8), ("They charge too little because they are afraid nobody will pay.", 0.2),
                                     ("Here is the truth: low prices attract the worst customers.", 0.7), ("I raised my prices by forty percent and lost almost nobody.", 0.5),
                                     ("Start by talking to five customers about the problem you solve.", 0.2), ("So stop guessing and test a higher price this week.", 0.3)], start=1)]
BRIEF = {"text": "a punchy 30 second short about pricing mistakes", "target_duration_s": 30, "style": "punchy", "keywords": ["pricing", "mistakes"], "captions": True, "aspect": "9:16", "music": True}
SUMMARY = {"title": "t", "total_seconds": 27.0, "target_seconds": 30, "clips": [{"id": "clip_a", "index": 0, "role": "hook", "src_in_ms": 0, "src_out_ms": 9000, "seconds": 9.0, "speed": 1.0, "zoom": 1.0, "locked": False,
                                                                                 "text": "Most founders", "hook": 0.8, "score": 0.6}],
           "captions": {"enabled": True, "preset": "pop", "size": 84, "position": "bottom", "max_words": 4}, "audio": {"music_gain_db": -18, "ducking": True}, "overlays": []}


def run_conformance(provider) -> list[dict]:
    out: list[dict] = []

    def add(name: str, status: str, detail: str = "") -> None:
        out.append({"check": name, "status": status, "detail": detail})

    if hasattr(provider, "reachable"):
        if not provider.reachable():
            add("reachable", "failed", "no answer from the server (is it running? is the URL right?)")
            return out
        add("reachable", "passed", provider.name)
    if hasattr(provider, "_chat"):
        t0 = time.time()
        try:
            d = provider._chat('Reply with exactly this JSON and nothing else: {"ok": true}', retries=0)
            add("strict_json", "passed" if d.get("ok") in (True, "true") else "failed", json.dumps(d)[:100])
        except Exception as e:  # noqa: BLE001
            add("strict_json", "failed", f"{type(e).__name__}: {str(e)[:120]}")
        add("latency_simple", "passed" if time.time() - t0 < 60 else "warning", f"{time.time() - t0:.1f}s for a one-line JSON answer")
    t0 = time.time()
    try:
        sel: StorySelection = provider.select_story(BRIEF, CANDS, 30_000)
        ids = {c["candidate_id"] for c in CANDS}
        used = [b.candidate_id for b in sel.beats]
        add("select_story_schema", "passed" if used else "failed", f"{len(used)} beat(s)")
        add("uses_only_given_ids", "passed" if used and set(used) <= ids else "failed", "invented: " + ", ".join(sorted(set(used) - ids)) if set(used) - ids else "all ids are real")
        add("no_repeats", "passed" if len(set(used)) == len(used) else "failed", "")
        dur = sum(9.0 for u in used if u in ids)
        add("fits_the_budget", "passed" if 14 <= dur <= 48 else "warning", f"{dur:.0f}s chosen for a 30s brief")
    except Exception as e:  # noqa: BLE001
        add("select_story_schema", "failed", f"{type(e).__name__}: {str(e)[:140]}")
    add("latency_story", "passed" if time.time() - t0 < 180 else "warning", f"{time.time() - t0:.1f}s")
    try:
        res = provider.propose_ops(SUMMARY, "make the captions larger", ops.catalog())
        bad = []
        for r in res.ops:
            t = ops.REGISTRY.get(r.tool)
            if t is None:
                bad.append(f"unknown tool '{r.tool}'")
                continue
            try:
                t.params.model_validate(r.params)
            except Exception as e:  # noqa: BLE001
                bad.append(f"{r.tool}: invalid parameters")
        add("proposes_only_real_tools", "failed" if bad else "passed" if res.ops else "warning", "; ".join(bad) or f"{len(res.ops)} op(s) proposed")
    except Exception as e:  # noqa: BLE001
        add("proposes_only_real_tools", "failed", f"{type(e).__name__}: {str(e)[:140]}")
    changes = [{"change_type": "color.look", "agent": "colorist", "what": "apply a look at a limited intensity"},
               {"change_type": "captions.style", "agent": "captioner", "what": "caption look"}]
    try:
        rp = provider.interpret_revision("give the whole thing a warmer, more filmic feel", SUMMARY, changes)
        got = [d.change_type for d in rp.directives]
        add("revision_intent_uses_known_changes", "failed" if set(got) - {c["change_type"] for c in changes} else "passed" if got else "warning",
            ", ".join(got) or "no directives proposed")
    except Exception as e:  # noqa: BLE001
        add("revision_intent_uses_known_changes", "failed", f"{type(e).__name__}: {str(e)[:140]}")
    try:
        rp = provider.plan_run("give it a warmer, more expensive feel", SUMMARY,
                               [{"id": "colorist", "role": "Colorist"}, {"id": "renderer", "role": "Renderer"}], ["colorist", "renderer"])
        got = list(rp.agents)
        add("run_plan_uses_known_agents", "failed" if set(got) - {"colorist", "renderer"} else "passed" if got else "warning",
            ", ".join(got) or "no agents proposed")
    except Exception as e:  # noqa: BLE001
        add("run_plan_uses_known_agents", "failed", f"{type(e).__name__}: {str(e)[:140]}")
    return out

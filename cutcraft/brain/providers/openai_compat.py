"""Any OpenAI-compatible chat endpoint: Ollama (/v1), llama.cpp `llama-server`, vLLM. Runs on the PC or inside a Kaggle notebook.
The backend owns prompts, schema validation and retries (the browser never talks to the model)."""
from __future__ import annotations

import json

import httpx

from ...config import Settings
from .base import OpList, RevisionProposal, RunProposal, StorySelection, extract_json

SYSTEM = ("You are the editorial brain of a video editor. You decide WHAT to cut; deterministic tools decide HOW. "
          "Reply with ONE JSON object only. Never invent ids, timestamps or tool names - use only what you are given.")


class OpenAICompatProvider:
    def __init__(self, s: Settings):
        self.base = s.llm_base_url.rstrip("/")
        self.model = s.llm_model
        self.key = s.llm_api_key
        self.timeout = s.llm_timeout_s
        self.name = f"openai_compat:{self.model}"

    def reachable(self) -> bool:
        try:
            return httpx.get(f"{self.base}/models", timeout=1.5, headers={"Authorization": f"Bearer {self.key}"}).status_code < 500
        except Exception:
            return False

    def _chat(self, user: str, retries: int = 2, system: str = SYSTEM) -> dict:
        last = ""
        for attempt in range(retries + 1):
            msg = user if attempt == 0 else f"{user}\n\nYour previous reply was invalid ({last}). Reply with valid JSON only."
            r = httpx.post(f"{self.base}/chat/completions", timeout=self.timeout, headers={"Authorization": f"Bearer {self.key}"},
                           json={"model": self.model, "temperature": 0.2, "response_format": {"type": "json_object"},
                                 "messages": [{"role": "system", "content": system}, {"role": "user", "content": msg}]})
            r.raise_for_status()
            try:
                return extract_json(r.json()["choices"][0]["message"]["content"])
            except Exception as e:  # noqa: BLE001
                last = str(e)[:120]
        raise ValueError(f"model returned no valid JSON after {retries + 1} attempts: {last}")

    def select_story(self, brief: dict, candidates: list[dict], budget_ms: int) -> StorySelection:
        rows = [{"id": c["candidate_id"], "sec": round((c["source_end_ms"] - c["source_start_ms"]) / 1000, 1), "text": c["transcript_text"][:320],
                 "scores": {k: round(v, 2) for k, v in c["scores"].items() if k in ("hook", "energy", "relevance", "standalone")}, "flags": c["warnings"]} for c in candidates]
        media = brief.get("media") or {}
        treatment = brief.get("treatment") or {}
        playbook = brief.get("playbook") or ""
        style_memory = brief.get("style_memory") or ""
        prompt = (f"CREATIVE BRIEF: {brief.get('text') or '(none - find the most compelling story)'}\nSTYLE: {brief['style']}; TARGET LENGTH: {budget_ms / 1000:.0f}s total.\n\n"
                  + (f"MEDIA BRIEF (measured from the source: an outline of what is said where, speakers, loudness curve and shots - not a summary you may reinterpret):\n"
                     f"{json.dumps(media, ensure_ascii=False)}\n\n" if media else "")
                  + (f"EDIT TREATMENT (the plan you are executing: its structure is the goal, its candidate pools are shortlists, "
                     f"and its risks must be respected):\n{json.dumps(treatment, ensure_ascii=False)}\n\n" if treatment else "")
                  + (f"PLAYBOOK (craft rules for this decision; a rule applies only when its trigger is true of the measured data):\n{playbook}\n\n" if playbook else "")
                 + (f"{style_memory}\n\n" if style_memory else "")
                  + f"CANDIDATE MOMENTS (measured signals, already cut at clean sentence boundaries):\n{json.dumps(rows, ensure_ascii=False)}\n\n"
                  "Pick 2-6 moments and order them as a story: open with the strongest hook, then setup/body, end on a payoff or close. "
                  "No repeated points. Total duration of the picks should be close to the target. "
                  "Use the media brief and the treatment to keep the story coherent and to respect the footage: never plan coverage the shots and the outline do not support. "
                  'Return {"title": str, "beats": [{"candidate_id": str, "role": "hook|setup|body|payoff|close", "why": str}]} in playback order.')
        return StorySelection.model_validate(self._chat(prompt))

    def propose_ops(self, plan_summary: dict, feedback: str, tools: list[dict], errors: list[str] | None = None) -> OpList:
        prompt = (f"CURRENT EDIT:\n{json.dumps(plan_summary, ensure_ascii=False)}\n\nAVAILABLE TOOLS:\n{json.dumps(tools)}\n\nUSER REQUEST: {feedback}\n"
                  + (f"\nThese earlier attempts were rejected, fix them: {errors}\n" if errors else "")
                  + '\nReturn {"ops": [{"tool": str, "params": {...}}], "explanation": str}. Clips marked locked must not be touched. Use the smallest set of ops that satisfies the request.')
        return OpList.model_validate(self._chat(prompt))

    def interpret_revision(self, text: str, plan_summary: dict, changes: list[dict]) -> RevisionProposal:
        """Free-form revision -> directives from a CLOSED change set. Parameters stay symbolic; the intent layer drops unknown
        change types and non-scalar params, and agents clamp everything they use."""
        prompt = (f"CURRENT EDIT:\n{json.dumps(plan_summary, ensure_ascii=False)}\n\n"
                  f"CHANGES YOU MAY REQUEST (change_type: what it does):\n{json.dumps(changes, ensure_ascii=False)}\n\n"
                  f"USER REQUEST: {text[:2000]}\n\n"
                  "Translate the request into the smallest set of change types that satisfies it. Use symbolic parameter values "
                  "(e.g. \"look\": \"warm\", \"action\": \"reduce\"), never clip ids, file paths or timestamps - the agents compute those. "
                  'Return {"directives": [{"change_type": str, "params": {...}, "why": str}], "note": str}. '
                  "If the request is not a change you can make, return an empty list with a short note.")
        return RevisionProposal.model_validate(self._chat(prompt))

    def plan_run(self, text: str, summary: dict, agents: list[dict], canonical: list[str]) -> RunProposal:
        """The brain manages the agents: it may name the specialists a request needs. The Master validates every name,
        restores the canonical order, and unions the proposal over what the directives already require."""
        prompt = (f"REQUEST: {text[:2000]}\nCONTEXT:\n{json.dumps(summary, ensure_ascii=False)}\n\n"
                  f"AGENTS YOU MAY SCHEDULE (id: role):\n{json.dumps(agents, ensure_ascii=False)}\n\n"
                  f"CANONICAL ORDER (keep a subsequence of this): {json.dumps(canonical)}\n\n"
                  "Choose the SPECIFIC specialists this request actually needs, beyond the core pipeline "
                  "(intake, analysis, story, captions, mix, render, QA always run). Name only ids from the list above. "
                  'Return {"agents": [str], "note": str}.')
        return RunProposal.model_validate(self._chat(prompt))

    def chat_json(self, system: str, user: str) -> dict:
        """One reasoning step for an agent: its own system prompt (charter + skill), one JSON answer."""
        return self._chat(user, system=system)

    def interpret_intent(self, text: str, schema: dict) -> dict:
        """Intent refinement: the model may only SUGGEST extra must-haves/must-nots, a tone word and assumptions. It never supplies numbers, ids or tool
        names; the Intent Engine validates and merges additively (see intent.interpreter._llm_refine)."""
        prompt = (f"A user described the video they want:\n\"\"\"{text[:2000]}\"\"\"\n\n"
                  "Extract ONLY what the user actually said or clearly implied. Return JSON with keys: "
                  '"must_haves" (short phrases the video must cover), "must_nots" (short phrases it must avoid), "tone" (one word or empty), '
                  '"category" (one of short_form, talking_head, podcast_clip, product_ad, tutorial, interview), "assumptions" (up to 3 short sentences about what you assumed). '
                  "Do not invent requirements. Do not output numbers about length or format.")
        return self._chat(prompt)

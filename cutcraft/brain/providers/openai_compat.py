"""Any OpenAI-compatible chat endpoint: Ollama (/v1), llama.cpp `llama-server`, vLLM. Runs on the PC or inside a Kaggle notebook.
The backend owns prompts, schema validation and retries (the browser never talks to the model)."""
from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from datetime import date
from pathlib import Path

import httpx

from ...config import Settings
from .base import OpList, RevisionProposal, RunProposal, StorySelection, ToolCall, ToolTurn, extract_json

SYSTEM = ("You are the editorial brain of a video editor. You decide WHAT to cut; deterministic tools decide HOW. "
          "Reply with ONE JSON object only. Never invent ids, timestamps or tool names - use only what you are given.")


def _openai_tools(tools: list[dict]) -> list[dict]:
    """Accept simple {name, description, parameters} descriptors or pass OpenAI function tools through unchanged."""
    out: list[dict] = []
    for t in tools:
        if t.get("type") == "function" and isinstance(t.get("function"), dict):
            out.append(t)
        else:
            out.append({"type": "function", "function": {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": t.get("parameters") or t.get("params") or {"type": "object", "properties": {}},
            }})
    return out


_IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}


def image_url(ref: str | Path) -> str:
    """Remote URLs and data URLs pass through; a local image path is inlined as a base64 data URL."""
    if isinstance(ref, str) and ref.startswith(("http://", "https://", "data:")):
        return ref
    path = Path(ref)
    mime = _IMAGE_MIME.get(path.suffix.lower(), "application/octet-stream")
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


_ledger_lock = threading.Lock()


class OpenAICompatProvider:
    def __init__(self, s: Settings, role: str = "director"):
        self._settings = s
        self.base = (s.embed_base_url if role == "embed" and s.embed_base_url else s.llm_base_url).rstrip("/")
        self.role = role
        self.model = s.model_for(role)
        self.key = s.llm_api_key
        self.timeout = s.embed_timeout_s if role == "embed" else s.llm_timeout_s
        self.price_in = s.llm_cost_in_per_mtok_usd
        self.price_out = s.llm_cost_out_per_mtok_usd
        self.calls: list[dict] = []  # one record per HTTP chat/embed request (usage/cost/latency)
        self.name = f"openai_compat:{self.model}"
        self._caps_cache: dict | None = None  # lazily populated by capabilities()

    def _log_call(self, role: str, t0: float, r=None, *, prompt_chars: int = 0, completion_chars: int = 0) -> None:
        data = None
        if r is not None:
            try:
                data = r.json()
            except Exception:  # noqa: BLE001 - a malformed body is still a failed/estimated call
                data = None
        usage = data.get("usage") if isinstance(data, dict) else None
        measured = isinstance(usage, dict) and (usage.get("prompt_tokens") is not None or usage.get("total_tokens") is not None)
        if measured:
            pt, ct = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
            tt = int(usage.get("total_tokens") or (pt + ct))
        else:  # servers that omit `usage`: record that tokens are a chars/4 estimate
            pt, ct, tt = max(0, prompt_chars // 4), max(0, completion_chars // 4), 0
            tt = pt + ct
        rec = {
            "role": role, "model": self.model, "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "prompt_tokens": pt, "completion_tokens": ct, "total_tokens": tt, "estimated_tokens": not measured,
            "cost_usd": round(pt / 1e6 * self.price_in + ct / 1e6 * self.price_out, 6),
        }
        self.calls.append(rec)
        self._ledger(rec)

    def _ledger(self, rec: dict) -> None:
        """Persist per-day/per-model aggregates (plan P2.4). Best-effort: a ledger
        write must never break the model call it records. Keys/tokens only — never prompts."""
        try:
            path = self._settings.home / "llm_usage.json"
            day = date.today().isoformat()
            with _ledger_lock:
                data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
                bucket = data.setdefault(day, {}).setdefault(rec["model"], {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0})
                bucket["calls"] += 1
                bucket["prompt_tokens"] += rec["prompt_tokens"]
                bucket["completion_tokens"] += rec["completion_tokens"]
                bucket["cost_usd"] = round(bucket["cost_usd"] + rec["cost_usd"], 6)
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(data), encoding="utf-8")
                tmp.replace(path)
        except Exception:  # noqa: BLE001 - ledger is bookkeeping, not correctness
            pass

    # ---------------------------------------------------------- response cache (input-hash)
    def _cache_path(self, key_material: str) -> Path | None:
        if not self._settings.llm_cache:
            return None
        digest = hashlib.sha256(key_material.encode("utf-8")).hexdigest()
        return self._settings.home / "cache" / "llm" / f"{digest}.json"

    def _cache_get(self, key_material: str) -> str | None:
        p = self._cache_path(key_material)
        if p is None or not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8")).get("content")
        except Exception:  # noqa: BLE001 - a corrupt cache entry is a miss, not an error
            return None

    def _cache_delete(self, key_material: str) -> None:
        p = self._cache_path(key_material)
        if p is not None:
            try:
                p.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass

    def _cache_put(self, key_material: str, content: str) -> None:
        p = self._cache_path(key_material)
        if p is None:
            return
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps({"content": content}), encoding="utf-8")
            tmp.replace(p)
        except Exception:  # noqa: BLE001 - cache writes are best-effort
            pass

    def reachable(self) -> bool:
        try:
            return httpx.get(f"{self.base}/models", timeout=1.5, headers={"Authorization": f"Bearer {self.key}"}).status_code < 500
        except Exception:
            return False

    def _chat(self, user: str, retries: int = 2, system: str = SYSTEM) -> dict:
        cache_key = f"{self.model}\n{system}\n{user}"
        cached = self._cache_get(cache_key)
        if cached is not None:
            try:
                parsed = extract_json(cached)
            except Exception:  # a poisoned entry (cached before validation in older builds) is a miss
                self._cache_delete(cache_key)
            else:
                self._log_call("chat", time.perf_counter(), None, prompt_chars=len(system) + len(user), completion_chars=len(cached))
                return parsed
        last = ""
        for attempt in range(retries + 1):
            msg = user if attempt == 0 else f"{user}\n\nYour previous reply was invalid ({last}). Reply with valid JSON only."
            t0 = time.perf_counter()
            r = httpx.post(f"{self.base}/chat/completions", timeout=self.timeout, headers={"Authorization": f"Bearer {self.key}"},
                           json={"model": self.model, "temperature": 0.2, "response_format": {"type": "json_object"},
                                 "messages": [{"role": "system", "content": system}, {"role": "user", "content": msg}]})
            try:
                r.raise_for_status()
                j = r.json()
                content = j["choices"][0]["message"]["content"]
                self._log_call("chat", t0, r, prompt_chars=len(system) + len(msg), completion_chars=len(content or ""))
                parsed = extract_json(content)  # validate first: never cache unvalidated output
                if attempt == 0 and content:
                    self._cache_put(cache_key, content)
                return parsed
            except Exception as e:  # noqa: BLE001
                self._log_call("chat", t0, r if r.status_code < 400 else None, prompt_chars=len(system) + len(msg))
                if r.status_code >= 400:
                    r.raise_for_status()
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

    def chat_structured(self, system: str, user: str, schema):
        """Schema-constrained answer validated into `schema`. Asks for a strict json_schema response first and
        falls back to JSON mode when the server rejects that field."""
        rf: dict = {"type": "json_schema", "json_schema": {"name": getattr(schema, "__name__", "Answer"), "schema": schema.model_json_schema(), "strict": True}}
        cache_key = f"{self.model}\nstructured\n{system}\n{user}\n{getattr(schema, '__name__', 'Answer')}"
        cached = self._cache_get(cache_key)
        if cached is not None:
            try:
                validated = schema.model_validate(extract_json(cached))
            except Exception:  # poisoned entry: miss, don't propagate
                self._cache_delete(cache_key)
            else:
                self._log_call("structured", time.perf_counter(), None, prompt_chars=len(system) + len(user), completion_chars=len(cached))
                return validated
        last = ""
        for attempt in range(3):
            msg = user if attempt == 0 else f"{user}\n\nYour previous reply was invalid ({last}). Reply with valid JSON only."
            body = {"model": self.model, "temperature": 0.2, "response_format": rf,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": msg}]}
            t0, p_chars = time.perf_counter(), len(system) + len(msg)
            r = httpx.post(f"{self.base}/chat/completions", timeout=self.timeout, headers={"Authorization": f"Bearer {self.key}"}, json=body)
            if r.status_code in (400, 422) and rf.get("type") == "json_schema":
                rf = {"type": "json_object"}  # server does not know json_schema; validate client-side instead
                body["response_format"] = rf
                r = httpx.post(f"{self.base}/chat/completions", timeout=self.timeout, headers={"Authorization": f"Bearer {self.key}"}, json=body)
            r.raise_for_status()
            content = r.json()["choices"][0]["message"]["content"]
            self._log_call("structured", t0, r, prompt_chars=p_chars, completion_chars=len(content or ""))
            try:
                validated = schema.model_validate(extract_json(content))
            except Exception as e:  # noqa: BLE001
                last = str(e)[:120]
                continue
            if attempt == 0 and content:
                self._cache_put(cache_key, content)
            return validated
        raise ValueError(f"model returned no valid {getattr(schema, '__name__', 'answer')} after 3 attempts: {last}")

    def chat_tools(self, system: str, user: str, tools: list[dict]) -> ToolTurn:
        """One native tool-calling turn. The returned calls are only requests: the caller validates names and
        parameters against its own registry and tool belt before doing anything."""
        body = {"model": self.model, "temperature": 0.2, "tools": _openai_tools(tools), "tool_choice": "auto",
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        t0 = time.perf_counter()
        r = httpx.post(f"{self.base}/chat/completions", timeout=self.timeout, headers={"Authorization": f"Bearer {self.key}"}, json=body)
        r.raise_for_status()
        msg = r.json()["choices"][0]["message"]
        self._log_call("tools", t0, r, prompt_chars=len(system) + len(user) + len(json.dumps(tools)),
                       completion_chars=len(json.dumps(msg)))
        calls: list[ToolCall] = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            args = fn.get("arguments", "{}")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:  # noqa: BLE001
                    args = {}
            if not isinstance(args, dict):
                args = {}
            if fn.get("name"):
                calls.append(ToolCall(id=str(tc.get("id") or ""), name=str(fn["name"]), arguments=args))
        content = msg.get("content")
        return ToolTurn(content=content if isinstance(content, str) else "", tool_calls=calls)

    def describe_frames(self, images: list[str | Path], prompt: str) -> str:
        """One vision-model answer about one or more frames (paths, URLs or data URLs). The prompt decides what to ask
        for; callers still validate anything they parse out of the text."""
        if not images:
            raise ValueError("describe_frames needs at least one image")
        content: list[dict] = [{"type": "text", "text": prompt}]
        content += [{"type": "image_url", "image_url": {"url": image_url(img)}} for img in images]
        body = {"model": self.model, "temperature": 0.2,
                "messages": [{"role": "user", "content": content}]}
        t0 = time.perf_counter()
        r = httpx.post(f"{self.base}/chat/completions", timeout=self.timeout, headers={"Authorization": f"Bearer {self.key}"}, json=body)
        r.raise_for_status()
        text = r.json()["choices"][0]["message"].get("content")
        self._log_call("vision", t0, r, prompt_chars=len(prompt) + len(content), completion_chars=len(text or ""))
        return text if isinstance(text, str) else ""

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """OpenAI-compatible POST /embeddings. Rows are ordered by `index` when given so they match the input order."""
        if not texts:
            return []
        body = {"model": self.model, "input": texts}
        t0 = time.perf_counter()
        r = httpx.post(f"{self.base}/embeddings", timeout=self.timeout, headers={"Authorization": f"Bearer {self.key}"}, json=body)
        r.raise_for_status()
        self._log_call("embed", t0, r, prompt_chars=sum(len(t) for t in texts))
        rows = r.json().get("data")
        if not isinstance(rows, list) or len(rows) != len(texts):
            count = len(rows) if isinstance(rows, list) else "no"
            raise ValueError(f"embedding response has {count} row(s) for {len(texts)} text(s)")
        if all(isinstance(row, dict) and isinstance(row.get("index"), int) for row in rows):
            rows = sorted(rows, key=lambda row: row["index"])
        out: list[list[float]] = []
        for row in rows:
            emb = row.get("embedding") if isinstance(row, dict) else None
            if not isinstance(emb, list) or not emb:
                raise ValueError("embedding response row has no vector")
            out.append([float(v) for v in emb])
        return out

    def interpret_intent(self, text: str, schema: dict) -> dict:
        """Intent refinement: the model may only SUGGEST extra must-haves/must-nots, a tone word and assumptions. It never supplies numbers, ids or tool
        names; the Intent Engine validates and merges additively (see intent.interpreter._llm_refine)."""
        prompt = (f"A user described the video they want:\n\"\"\"{text[:2000]}\"\"\"\n\n"
                  "Extract ONLY what the user actually said or clearly implied. Return JSON with keys: "
                  '"must_haves" (short phrases the video must cover), "must_nots" (short phrases it must avoid), "tone" (one word or empty), '
                  '"category" (one of short_form, talking_head, podcast_clip, product_ad, tutorial, interview), "assumptions" (up to 3 short sentences about what you assumed). '
                  "Do not invent requirements. Do not output numbers about length or format.")
        return self._chat(prompt)

    # ------------------------------------------------------------------ capabilities / tier enforcement
    @property
    def capabilities(self) -> dict:
        """Conformance results for this provider: {"tier": str, "capabilities": {feature: bool}}.
        Runs the conformance probe once and caches the result."""
        if self._caps_cache is None:
            from .conformance import capabilities, run_conformance
            self._caps_cache = capabilities(run_conformance(self))
        return self._caps_cache

    def supports(self, feature: str) -> bool:
        """True when this provider has been measured to support `feature`
        (one of: json_choices, structured_output, native_tools, vision, revision, run_plan)."""
        return bool(self.capabilities["capabilities"].get(feature))

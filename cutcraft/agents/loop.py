"""Bounded tool-using loop for reasoning agents (v0.5 plan 3.3): charter + skill pack + playbook + rules + its OWN tool
schemas go in; the model may inspect (read tools from its belt) as many times as the budget allows, then answers with one
JSON object. Reads run immediately and their results (truncated) go back to the model; a tool outside the belt is refused
and the error is returned as feedback.

Mutating calls are not offered: the agent still returns ops, and the engine runs them through execute_batch on a copy and
then the gates (plan 3.3 steps 3-4). Doing that again inside the loop would emit every gate twice and let a model commit
around the engine, so the simulate-and-adjust feedback is the engine's, not the loop's. On no provider, a provider error,
a bad reply or a repeated call the caller's deterministic path takes over (the returned {} is that signal). When the
inspection budget runs out the model gets one last call to answer with what it already has - on CPU an 8B model spends its
whole budget inspecting - and only a refusal there falls back.

shortcut: JSON step protocol through chat_json, no native tool calling; switch when a backend/model pair supports it well.
shortcut: read tools only - a mutating call needs a consumer whose deterministic core it can safely replace.
"""
from __future__ import annotations

import json

from ..brain.playbooks import for_agent
from ..learning import notes as style_notes, profile_for
from ..tools.registry import TOOLS
from .base import AgentContext

MAX_STEPS = 8          # plan 3.3: 8-12
MAX_TOOLS_CHARS = 6000
MAX_RESULT_CHARS = 1200
MAX_STATE_CHARS = 12000


def _field_line(name: str, spec: dict, required: bool) -> str:
    bits = [str(spec.get("type", "any"))]
    if "enum" in spec:
        bits.append("one of " + "/".join(map(str, spec["enum"])))
    for k, op in (("minimum", ">="), ("maximum", "<="), ("maxLength", "max chars")):
        if k in spec:
            bits.append(f"{op} {spec[k]}")
    if spec.get("description"):
        bits.append(str(spec["description"])[:80])
    return f"    {name}{'*' if required else ''}: {', '.join(bits)}"


def tool_catalog(ctx: AgentContext) -> str:
    """The agent's OWN tools as compact schemas (* = required). Never the whole registry."""
    lines, used = [], 0
    allowed = set(getattr(getattr(ctx, "toolbelt", None), "allowed", ()) or ())
    for name in sorted(allowed):
        t = TOOLS.get(name)
        if t is None:
            continue
        props = t.manifest.input_schema or {}
        fields = t.model.model_fields
        block = [f"- {name}: {t.manifest.description[:140]}"]
        for fname in fields:
            block.append(_field_line(fname, props.get(fname) or {}, fields[fname].is_required()))
        text = "\n".join(block)
        if used + len(text) > MAX_TOOLS_CHARS:
            lines.append(f"- ({len(allowed)} tools in the belt; the list is capped here)")
            break
        lines.append(text)
        used += len(text)
    return "\n".join(lines) or "- (no tools: decide from what you are given)"


def tool_choice(ctx: AgentContext, state: dict, ask: str, notes: list[str] | None = None, *, max_steps: int = MAX_STEPS) -> dict:
    """Run the loop and return the model's final decision dict ({} means: use the deterministic path).

    `max_steps=0` answers once without tools - right when the state already holds every measurement the decision needs
    (see agents/colorist: inspection there cost 71 s on llama3.1:8b and still produced no decision).
    """
    if ctx.use_fallback or ctx.provider is None:
        return {}
    chat = getattr(ctx.provider, "chat_json", None)
    if not callable(chat):
        return {}
    max_steps = max(0, min(int(max_steps), 12))  # plan 3.3: 8-12; never unbounded
    m = ctx.task.get("agent") or "agent"
    book = for_agent(m)
    if book.refs and notes is not None:  # record the version with the run (plan 3.2)
        notes.append("playbook: " + ", ".join(book.refs))
    memory = ""
    project = getattr(ctx, "project", None)
    if project is not None:  # style memory is derived data: a broken profile must never fail an edit
        try:
            memory = style_notes(profile_for(project))
        except Exception:  # noqa: BLE001
            memory = ""
    how = ("HOW TO ANSWER: to inspect something reply with ONE JSON object {\"tool\": name, \"params\": {...}}. "
           "When you have decided, reply with the answer JSON directly (no \"tool\" key). "
           f"You have at most {max_steps} tool calls.\n") if max_steps else "HOW TO ANSWER: reply with the answer JSON directly.\n"
    system = (f"You are the {m} agent of an AI video editor. You decide WHAT; deterministic code decides HOW and computes every number.\n"
              f"SKILL PACK:\n{(ctx.skill or '')[:6000]}\n"
              + (f"PLAYBOOK (craft rules; a rule applies only when its trigger is true of the state you are given):\n{book.text}\n" if book.text else "")
              + (f"{memory}\n" if memory else "")
              + f"RULES (JSON):\n{json.dumps(ctx.rules or {}, default=str)[:2000]}\n"
              + (f"TOOLS you may call (only these; never invent one):\n{tool_catalog(ctx)}\n\n" if max_steps else "")
              + how
              + "Never invent ids, timestamps, paths or numbers - use only measurements you were given or a tool returned.\n"
              f"{ask}")
    trace: list[dict] = []

    def ask(system_text: str) -> dict:
        try:
            out = chat(system_text, json.dumps({"state": state, "tool_results": trace[-4:]}, default=str)[:MAX_STATE_CHARS])
        except Exception:  # noqa: BLE001 - a model failure must never fail the edit
            return {}
        return out if isinstance(out, dict) else {}

    for step in range(1, max_steps + 1):
        ctx.check_cancel()
        out = ask(system)
        if not out:
            return {}
        name = out.get("tool")
        if not isinstance(name, str):  # a direct answer (also what a single-shot model returns)
            return out
        params = out.get("params") or {}
        if not isinstance(params, dict):
            result = {"error": "params must be a JSON object"}
        else:
            ctx.progress("reasoning", (step - 1) / max_steps, f"inspecting with {name}")
            try:
                result = ctx.toolbelt.call(name, **params)
            except Exception as e:  # noqa: BLE001 - a refused tool is feedback, not a crash
                result = {"error": f"{type(e).__name__}: {e}"[:300]}
        summary = json.dumps(result, default=str)
        key = (name, json.dumps(params, sort_keys=True, default=str))
        if key in {(t["tool"], json.dumps(t["params"], sort_keys=True, default=str)) for t in trace}:
            if notes is not None:
                notes.append(f"stopped: the model repeated the same call to {name}; the deterministic path took over")
            return {}
        trace.append({"step": step, "tool": name, "params": params, "result": summary[:MAX_RESULT_CHARS]})
        if notes is not None:
            notes.append(f"tool {name}({json.dumps(params, default=str)[:70]}): {summary[:90]}")
    # The budget is for inspection; asking for a tool again here is a refusal to decide, so the deterministic path runs.
    ctx.check_cancel()
    tail = f"\nBUDGET EXHAUSTED after {len(trace)} inspection(s): answer now with the measurements you already have." if trace else ""
    out = ask(system + tail)
    if out and not isinstance(out.get("tool"), str):
        return out
    if notes is not None and trace:
        notes.append(f"tool loop stopped after {max_steps} step(s) without a decision; the deterministic path took over")
    return {}

"""Bounded tool-using loop for reasoning agents (v0.5 plan 3.3): charter + skill pack + playbook + rules + its OWN tool
schemas go in; the model may inspect (read tools from its belt) as many times as the budget allows, then answers with one
JSON object. Reads run immediately and their results (truncated) go back to the model; a tool outside the belt is refused
and the error is returned as feedback.

Mutating calls (ops from the ops registry) are offered when the provider supports native tool calling. Each mutating call
is executed through execute_one on a COPY of the plan; the diff plus measured numbers are fed back to the model so it can
adjust before committing. When the model answers directly (no tool call), the accumulated ops are returned and the engine
commits them through execute_batch with gates. Doing mutating calls inside the loop would otherwise emit every gate twice
and let a model commit around the engine, so the loop only SIMULATES mutating calls on a copy; the engine applies them for
real on the current plan. On no provider, a provider error, a bad reply or a repeated call the caller's deterministic path
takes over (the returned {} is that signal). When the inspection budget runs out the model gets one last call to answer
with what it already has - on CPU an 8B model spends its whole budget inspecting - and only a refusal there falls back.

shortcut: JSON step protocol through chat_json, no native tool calling; switch when a backend/model pair supports it well.
shortcut: read tools only - a mutating call needs a consumer whose deterministic core it can safely replace.
"""
from __future__ import annotations

import json
from typing import Any

from ..brain.playbooks import for_agent
from ..core import ops as ops_mod
from ..core import ops_v3
from ..core.ops import OpContext, OpError
from ..core.txn import execute_one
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


def _op_ctx(ctx: AgentContext) -> OpContext:
    """Build an OpContext for mutating ops executed inside the loop."""
    return OpContext(
        assets={a.asset_id: a for a in ctx.project.assets()},
        transcripts=ctx.project.transcripts(),
        actor="ai",
        agent_id=ctx.task.get("agent"),
        task_id=ctx.task.get("task_id"),
        run_id=ctx.run_id,
    )


def tool_choice(ctx: AgentContext, state: dict, ask: str, notes: list[str] | None = None, *, max_steps: int = MAX_STEPS) -> dict:
    """Run the loop and return the model's final decision dict ({} means: use the deterministic path).

    When the provider supports native tools (chat_tools), the model may also request mutating ops
    from the ops registry. Each mutating call is executed through execute_one on a copy of the plan;
    the diff plus warnings are fed back to the model as tool results. The accumulated ops are
    returned in the result dict under "__ops_applied__" and committed by the engine through
    execute_batch with gates.

    `max_steps=0` answers once without tools - right when the state already holds every measurement
    the decision needs (see agents/colorist: inspection there cost 71 s on llama3.1:8b and still
    produced no decision).
    """
    if ctx.use_fallback or ctx.provider is None:
        return {}
    use_native = getattr(ctx.provider, "supports", lambda f: False)("native_tools")
    chat = getattr(ctx.provider, "chat_tools" if use_native else "chat_json", None)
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
    plan_copy = getattr(ctx, "plan", None)
    if plan_copy is not None:
        try:
            plan_copy = plan_copy.model_copy(deep=True)
        except Exception:
            plan_copy = None
    ops_applied: list[dict] = []

    def ask(system_text: str) -> dict:
        try:
            payload = {"state": state, "tool_results": trace[-4:]}
            if use_native:
                turn = chat(system_text, json.dumps(payload, default=str)[:MAX_STATE_CHARS])
                return {
                    "content": turn.content,
                    "tool_calls": [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in turn.tool_calls],
                }
            return chat(system_text, json.dumps(payload, default=str)[:MAX_STATE_CHARS])
        except Exception:  # noqa: BLE001 - a model failure must never fail the edit
            return {}

    for step in range(1, max_steps + 1):
        ctx.check_cancel()
        out = ask(system)
        if not isinstance(out, dict):
            return {}
        tool_calls = out.get("tool_calls") if use_native else ([out] if out.get("tool") else None)
        if tool_calls:
            for tc in tool_calls:
                if isinstance(tc, dict):
                    name = tc.get("name") or tc.get("tool")
                    params = tc.get("arguments") or tc.get("params") or {}
                else:
                    name = tc
                    params = {}
                if not isinstance(params, dict):
                    trace.append({"tool": name, "error": "params must be a JSON object"})
                    continue
                # Stop if the same call is repeated (model is stuck). Check against calls made so far,
                # not including the current one.
                key = (name, json.dumps(params, sort_keys=True, default=str))
                if key in {(t["tool"], json.dumps(t.get("params", {}), sort_keys=True, default=str)) for t in trace}:
                    if notes is not None:
                        notes.append(f"stopped: the model repeated the same call to {name}; the deterministic path took over")
                    return {}
                # Read tool via the belt
                if name in TOOLS:
                    ctx.progress("reasoning", (step - 1) / max_steps, f"inspecting with {name}")
                    try:
                        result = ctx.toolbelt.call(name, **params)
                        summary = json.dumps(result, default=str)
                        trace.append({"step": step, "tool": name, "params": params, "result": summary[:MAX_RESULT_CHARS]})
                        if notes is not None:
                            notes.append(f"tool {name}({json.dumps(params, default=str)[:70]}): {summary[:90]}")
                    except Exception as e:  # noqa: BLE001 - a refused tool is feedback, not a crash
                        trace.append({"tool": name, "error": f"{type(e).__name__}: {e}"[:300]})
                        if notes is not None:
                            notes.append(f"tool {name} refused: {e}")
                # Mutating op via execute_one on a copy of the plan
                elif name in ops_mod.REGISTRY or name in ops_v3.V3_REGISTRY:
                    if plan_copy is None:
                        trace.append({"tool": name, "error": "no plan to mutate"})
                        continue
                    ctx.progress("reasoning", (step - 1) / max_steps, f"simulating {name}")
                    try:
                        nxt, msg, warnings = execute_one(plan_copy, name, params, _op_ctx(ctx))
                        plan_copy = nxt
                        ops_applied.append({"tool": name, "params": params})
                        summary = f"{msg}. " + (f"warnings: {warnings}. " if warnings else "") + "applied to plan copy."
                        trace.append({"step": step, "tool": name, "params": params, "result": summary[:MAX_RESULT_CHARS]})
                        if notes is not None:
                            notes.append(f"simulated {name}({json.dumps(params, default=str)[:70]}): {msg[:90]}")
                    except OpError as e:  # op rejection is feedback, not a crash
                        trace.append({"tool": name, "error": str(e)[:300]})
                        if notes is not None:
                            notes.append(f"op {name} rejected: {e}")
                else:
                    trace.append({"tool": name, "error": f"unknown tool '{name}'"})
                    if notes is not None:
                        notes.append(f"unknown tool '{name}'")
            continue
        # Direct answer (commit)
        out_dict = out if isinstance(out, dict) else {}
        if not isinstance(out_dict, dict):
            return {}
        if ops_applied:
            out_dict["__ops_applied__"] = ops_applied
        return out_dict
    # The budget is for inspection; asking for a tool again here is a refusal to decide, so the deterministic path runs.
    ctx.check_cancel()
    tail = f"\nBUDGET EXHAUSTED after {len(trace)} inspection(s): answer now with the measurements you already have." if trace else ""
    out = ask(system + tail)  # one last call
    out_dict = out if isinstance(out, dict) else {}
    if not isinstance(out_dict, dict):
        return {}
    # If the model asked for yet another tool after the budget is exhausted, fall back deterministically.
    # Otherwise return its direct answer.
    if use_native:
        if out_dict.get("tool_calls"):
            if notes is not None and trace:
                notes.append(f"tool loop stopped after {max_steps} step(s) without a decision; the deterministic path took over")
            return {}
        out_dict = out_dict.get("content", {})
        if not isinstance(out_dict, dict):
            return {}
    else:
        if out_dict.get("tool"):
            if notes is not None and trace:
                notes.append(f"tool loop stopped after {max_steps} step(s) without a decision; the deterministic path took over")
            return {}
    if ops_applied:
        out_dict["__ops_applied__"] = ops_applied
    return out_dict

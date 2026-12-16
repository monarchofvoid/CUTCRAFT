"""Editorial playbooks (v0.5 plan 3.2): versioned craft knowledge as data, selected by agent and capped so a small model is
not drowned. A rule's trigger must name something the tools can measure; anything unmeasured is tagged a heuristic.

shortcut: selection is by agent only - platform, genre and language filters wait until a call site actually knows them.
shortcut: the initial set is three playbooks (hook, structure, colour); the other craft areas are content work.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

DIR = Path(__file__).resolve().parents[1] / "playbooks"
MAX_CHARS = 6000  # about 1.5k tokens: the plan's 1.5-2k budget per call


@dataclass(frozen=True)
class Slice:
    text: str
    refs: list[str]  # ["hook_craft@1", ...] - recorded with the run so a decision is traceable to a version


@lru_cache(maxsize=1)
def _books() -> tuple[dict, ...]:
    """Parsed once per process; filename order is the retrieval order, so a run is reproducible."""
    out = []
    for f in sorted(DIR.glob("*.yaml")):
        b = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        b["version"] = int(b.get("version", 1))
        out.append(b)
    return tuple(out)


def _render(b: dict) -> str:
    lines = [f"PLAYBOOK {b['id']} v{b['version']} ({b.get('evidence', 'heuristic')})"]
    for key, label in (("principles", "PRINCIPLES"), ("rules", "RULES"), ("anti_patterns", "ANTI-PATTERNS"),
                       ("rubric", "RUBRIC"), ("examples", "EXAMPLES")):
        items = b.get(key) or []
        if not items:
            continue
        lines.append(f"{label}:")
        for it in items:
            if key == "rules":
                lines.append(f"- IF {it['trigger']} THEN {it['do']}")
            elif key == "examples":
                lines.append(f"- in: {it['input']}\n  out: {it['decision']}\n  why: {it['why']}")
            else:
                lines.append(f"- {it}")
    return "\n".join(lines)


def for_agent(agent: str, max_chars: int = MAX_CHARS) -> Slice:
    """The playbooks written for this agent, whole and in filename order, capped at max_chars."""
    chosen = [b for b in _books() if b.get("agent") == agent]
    text, refs = "", []
    for b in chosen:
        out = _render(b)
        if text and len(text) + 2 + len(out) > max_chars:
            break
        text = f"{text}\n\n{out}" if text else out
        refs.append(f"{b['id']}@{b['version']}")
    return Slice(text[:max_chars], refs)

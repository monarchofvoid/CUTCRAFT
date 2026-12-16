"""Regenerates docs/AGENTS.md from the manifests, rules and gate registry so the document cannot drift from the code."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cutcraft.agents.registry import get_registry
from cutcraft.tools.registry import TOOLS
from cutcraft.core import ops
from cutcraft.agents.gates import GATES

reg = get_registry()
L = ["# Agents (generated - do not edit; run `python docs/gen_agents_doc.py`)", "",
     f"{len(reg.agents)} agents, {len(TOOLS)} tools, {len(ops.REGISTRY)} edit operations, {len(GATES)} gates.", "",
     "Every agent is a folder: `agent.yaml` (charter + belt + gates), `skill.md` (instructions, data not code), `rules.yaml` (thresholds), `gates.py`, `impl.py`.",
     "Gates marked *advisory* warn but never block. An agent may only call tools and ops listed in its manifest; anything else is refused at run time.", ""]
for a in reg.agents.values():
    m = a.manifest
    L += [f"## {m.role} (`{m.id}` v{m.version}, skill v{m.skill_version})", "",
          f"- **Kind:** {m.kind} | **Resource class:** {m.resource_class} | **Edits the plan:** {'yes' if m.mutates_plan else 'no'}",
          f"- **Tools:** {', '.join(f'`{t}`' for t in m.tools) or 'none'}",
          f"- **Ops it may use:** {', '.join(f'`{o}`' for o in m.ops) or 'none (read-only)'}",
          f"- **Fallback:** {m.fallback or 'none'}", f"- **Timeout:** {m.timeouts.get('task_s', 600)} s", "",
          "| Gate | Severity | Threshold (rules.yaml) |", "|---|---|---|"]
    for g in m.gates:
        L.append(f"| `{g.name}` | {'advisory' if g.severity == 'SHOULD' else 'blocking'} | |")
    L += ["", "Rules: " + (", ".join(f"`{k}: {v}`" for k, v in a.rules.items()) or "none"), ""]
    if m.notes:
        L += [f"> {m.notes}", ""]
L += ["## Tools", "", "| Tool | Family | Cost | Description |", "|---|---|---|---|"]
for t in TOOLS.values():
    L.append(f"| `{t.manifest.name}` | {t.manifest.family} | {', '.join(f'{k}:{v}' for k, v in t.manifest.cost.items())} | {t.manifest.description} |")
open(os.path.join(os.path.dirname(__file__), "AGENTS.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
print("wrote docs/AGENTS.md")

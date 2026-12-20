"""Discovers agents from their folders (agent.yaml + skill.md + rules.yaml + gates.py + impl.py) and validates them against the
tool, op and gate registries - a manifest that names something that does not exist is refused at startup, not at 2 a.m. mid-run."""
from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import yaml

from ..core import ops as ops_mod
from ..core.contracts import AgentManifest
from ..core.ops_v3 import V3_REGISTRY
from .base import Agent, load_skill_pack
from .gates import GATES

AGENTS_DIR = Path(__file__).resolve().parent


class ManifestError(ValueError):
    pass


class AgentRegistry:
    def __init__(self) -> None:
        self.agents: dict[str, Agent] = {}

    def register(self, agent: Agent, *, validate: bool = True) -> None:
        if validate:
            self.validate_manifest(agent.manifest)
        self.agents[agent.manifest.id] = agent

    @staticmethod
    def validate_manifest(m: AgentManifest) -> None:
        from ..tools.registry import TOOLS

        errs = [f"unknown tool '{t}'" for t in m.tools if t not in TOOLS]
        errs += [f"unknown op '{o}'" for o in m.ops if o not in ops_mod.REGISTRY and o not in V3_REGISTRY]
        errs += [f"unknown gate '{g.name}'" for g in m.gates if g.name not in GATES]
        if errs:
            raise ManifestError(f"agent '{m.id}': " + "; ".join(errs))

    def discover(self) -> "AgentRegistry":
        from ..tools import registry as _t  # noqa: F401  (registers tools)

        for d in sorted(AGENTS_DIR.iterdir()):
            if not (d / "agent.yaml").exists():
                continue
            manifest = AgentManifest.model_validate(yaml.safe_load((d / "agent.yaml").read_text(encoding="utf-8")))
            if manifest.id != d.name:
                raise ManifestError(f"{d.name}/agent.yaml declares id '{manifest.id}'")
            importlib.import_module(f"cutcraft.agents.{d.name}.gates")
            mod = importlib.import_module(f"cutcraft.agents.{d.name}.impl")
            agent: Agent = mod.AGENT()
            agent.manifest, agent.root = manifest, d
            agent.rules, agent.skill = load_skill_pack(d)
            self.register(agent)
        return self

    def get(self, agent_id: str) -> Agent:
        if agent_id not in self.agents:
            raise KeyError(f"unknown agent '{agent_id}'")
        return self.agents[agent_id]

    def capability_map(self, settings: Any) -> list[dict]:
        out = []
        for a in self.agents.values():
            m = a.manifest
            try:
                status, detail = a.health(settings)
            except Exception as e:  # a broken health probe must not hide the agent
                status, detail = "unavailable", f"health check failed: {e}"
            out.append({"id": m.id, "role": m.role, "kind": m.kind, "version": m.version, "skill_version": m.skill_version, "resource_class": m.resource_class, "mutates_plan": m.mutates_plan,
                        "status": status, "detail": detail, "tools": m.tools, "ops": m.ops, "gates": [g.name for g in m.gates], "fallback": m.fallback})
        return out


_REG: AgentRegistry | None = None


def get_registry() -> AgentRegistry:
    global _REG
    if _REG is None:
        _REG = AgentRegistry().discover()
    return _REG

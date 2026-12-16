"""Scriptable agents for testing the ENGINE (scheduling, gates, retries, locks, recovery) without any media work."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

from cutcraft.agents.base import Agent, AgentContext, AgentOutput
from cutcraft.agents.gates import GATES, bad, gate, ok
from cutcraft.agents.registry import AgentRegistry
from cutcraft.core.contracts import AgentManifest, RunPlan, Task
from cutcraft.core.schemas import ScopeRef
from cutcraft.core.store import new_id

if "t_pass" not in GATES:
    @gate("t_pass")
    def _p(c):
        return ok("t_pass", "yes")

    @gate("t_data_ok")  # passes only when the agent says its output is ok (agents flip it on retry / fallback)
    def _d(c):
        return ok("t_data_ok", "ok") if c.output.data.get("ok", True) else bad("t_data_ok", "not ok", "ok", c.output.data.get("why", "bad output"))

    @gate("t_should")
    def _s(c):
        return bad("t_should", "meh", "fine")


def make_agent(id: str, *, mutates=False, ops=(), tools=(), gates=("t_data_ok",), rc="light", fallback=None, run: Callable[[AgentContext], AgentOutput] | None = None, timeout=60) -> Agent:
    class A(Agent):
        def run(self, ctx):
            return (run or (lambda c: AgentOutput()))(ctx)

    a = A()
    a.manifest = AgentManifest(id=id, version="t", role=id, kind="deterministic", resource_class=rc, mutates_plan=mutates, ops=list(ops), tools=list(tools),
                               gates=[{"name": g} if isinstance(g, str) else g for g in gates], fallback=fallback, timeouts={"task_s": timeout})
    a.rules, a.skill, a.root = {}, "", Path(".")
    return a


def registry_of(*agents: Agent) -> AgentRegistry:
    r = AgentRegistry()
    for a in agents:
        r.register(a, validate=False)
    return r


def run_plan(registry: AgentRegistry, spec: list[tuple], autonomy="auto", **task_kw) -> RunPlan:
    """spec: [(task_id, agent_id, [deps], {overrides})]"""
    tasks = []
    for tid, aid, deps, *rest in spec:
        m = registry.get(aid).manifest
        kw = {"approval": "none", "max_attempts": 2, "timeout_s": 30, **task_kw, **(rest[0] if rest else {})}
        tasks.append(Task(task_id=tid, agent=aid, label=aid, depends_on=deps, resource_class=m.resource_class, mutates_plan=m.mutates_plan, gate=[g.name for g in m.gates], scope=ScopeRef(), **kw))
    return RunPlan(run_id=new_id("run"), template="test", tasks=tasks, autonomy=autonomy)  # type: ignore[arg-type]

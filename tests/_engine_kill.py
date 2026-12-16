"""Child process for the kill-and-restart test: runs a 3-task workflow whose middle task blocks forever. The parent SIGKILLs us mid-task."""
import os, sys, time
from pathlib import Path
sys.path.insert(0, os.path.dirname(__file__)); sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from cutcraft.config import Settings
from cutcraft.core.store import Workspace
from cutcraft.runs.engine import Engine
from cutcraft.runs.store import RunStore
from cutcraft.agents.base import AgentOutput
from fake_agents import make_agent, registry_of, run_plan

home, count = Path(sys.argv[1]), Path(sys.argv[2])
def mark(name):
    def f(ctx):
        with open(count / f"{name}.log", "a") as fh: fh.write("x\n")
        if name == "slow":
            time.sleep(600)  # killed long before this returns
        return AgentOutput(decision_notes=[name])
    return f
reg = registry_of(*(make_agent(n, run=mark(n)) for n in ("first", "slow", "last")))
ws = Workspace(home); st = RunStore(home / "c.db")
p = ws.create("kill")
eng = Engine(ws, st, reg, Settings(home=home))
rid = eng.start(p.id, run_plan(reg, [("t1", "first", []), ("t2", "slow", ["t1"]), ("t3", "last", ["t2"])]))
(home / "rid.txt").write_text(rid)
time.sleep(600)

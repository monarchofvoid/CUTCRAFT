# Phase 0 - orchestration skeleton (maps to section 18 of CUTCRAFT_MULTI_AGENT_PLATFORM_PLAN.md)

## What was built
| Plan item | Where | Notes |
|---|---|---|
| Run / Task / Attempt / Event tables, append-only log | `runs/store.py` | SQLite WAL, plain SQL (Postgres-portable) |
| Event bus + SSE with resume | `api/app.py` (`/api/runs/{id}/events`), `events/` | Last-Event-ID resume tested: no gaps, no duplicates |
| Scheduler: single-writer, resource classes, serial/parallel switch | `runs/engine.py` | caps io 2 / cpu_heavy 1 / gpu 1 / llm 1 / light 8; `CUTCRAFT_PARALLEL_ANALYSIS=1` enables parallel read-only analysis |
| Agent runtime: attempts, gates, retry with feedback, fallback, timeouts, approval | `runs/engine.py` | nothing is committed until gates pass |
| Agent manifests, skill packs, tool registry, gate framework, per-agent allow-lists | `agents/`, `tools/` | manifest naming an unknown tool/op/gate is refused at startup |
| Ops: provenance, transactions, dry-run proposals, scope-aware locks | `core/txn.py`, `core/ops.py` | locks: clip, time range, track, element, whole project |
| v0.2 stages wrapped as 9 agents | `agents/*` | intake, audio, visual, transcriber, story editor, captioner, mixer, renderer, QA |
| Static `shorts_talking_head` template + Master v0 with validator | `orchestrator/` | hard ordering rules from plan 5.4 |
| Queue & Agents UI + live edit animation | `ui/js/queue.js` | the panel is a pure function of the event log |
| Provider conformance | `brain/providers/conformance.py`, `cutcraft conformance` | tested against a simulated server; NOT yet against a real Ollama |
| Schema migration | `core/migrations.py` | plans at 1.0 migrate to 1.1 with a backup |

## Exit criteria - evidence
1. **v0.2 behaviour reproduced as a visible 9-task run, identical output** - `tests/test_phase0_e2e.py`: same clips/roles/captions/audio/warnings as the legacy planner, and the rendered MP4 is **byte-identical** (SHA-256) across two independent projects. Also holds with no real transcript.
2. **Kill-and-restart resumes** - `tests/test_engine.py::test_kill_and_restart...` SIGKILLs a real process mid-task; the restarted engine finishes the run, does not redo finished tasks, and the log still replays.
3. **Event replay reproduces UI state** - Python reducer == DB state (pytest), and the browser's JS reducer == the server's reducer on the same log (headless Chromium).
4. **Tool-belt and lock violations rejected** - parametrised lock tests (clip, time range, track x5, element, whole), op allow-list, tool allow-list, foreign asset ids, unknown parameters.

## Deliberately NOT in Phase 0
No Intent Engine / free-text instructions / model-written plans (Phase 1). Reject in review mode cancels the run (re-propose with feedback is Phase 1). QA is technical only: no requirement ledger, no repair loop, so the system *reports* problems it cannot yet fix. Task cache keys are the existing per-stage manifests (`cached` badge), not content-addressed hashes. Provenance is per history entry (agent, task, run), not per plan element. `frame_point` / `caption_words` scopes exist in the schema but cannot be locked yet.

# CUTCRAFT — agent notes

Python ≥3.10 + FFmpeg AI video editor (talking-head → editable vertical short). One codebase runs locally and on Kaggle. Read `README.md` for product detail, `docs/STATUS.md` for what is actually verified/unverified — don't trust marketing claims over `docs/STATUS.md`.

## Single canonical copy (nested duplicate tree removed 2026-12-14)

There is exactly one copy of the code: repo-root `cutcraft/<pkg>/…` (e.g. `cutcraft/cli.py`) and root `tests/`. The root `pyproject.toml` (`packages.find include=["cutcraft*"]`, `pythonpath=[".", "tests"]`) defines it.

- A full second checkout previously lived inside the package folder (`cutcraft/cutcraft/…`, `cutcraft/tests/`, `cutcraft/docs/`, `cutcraft/.venv/`, `cutcraft/workspace/`, ~1.16 GB, verified stale/diverged); it was deleted after the user's explicit approval, and the editable install was repointed (`pip install -e .` from the repo root). Do not recreate it. `.graphifyignore` still lists those paths defensively.
- If a change "doesn't run", check `import cutcraft; cutcraft.__file__` first — it must point at `<repo>\cutcraft\__init__.py`. Run from the repo root: the workspace (`$CUTCRAFT_HOME` or `./workspace`) is cwd-relative.

## Run / verify

```bash
pip install -e ".[asr,scenes]"        # faster-whisper + scene detection; core deps are in pyproject.toml
cutcraft doctor                       # or: python -m cutcraft doctor
cutcraft serve                        # http://127.0.0.1:8787
cutcraft demo && cutcraft serve       # synthetic project, no footage needed
```

- Windows: FFmpeg must be on PATH (`winget install Gyan.FFmpeg`); `run_windows.bat` / `run.sh` create `.venv`, install `[asr,scenes]`, then run `doctor` + `serve`.
- `doctor` is the preflight: ffmpeg/ffprobe + filters `ass xfade sidechaincompress loudnorm blackdetect freezedetect silencedetect`, then ASR provider, LLM provider, and agent registry validation. Run it before any render/media work.
- There is **no lint/typecheck/CI config** in this repo (no ruff/mypy/pre-commit/.github). Don't invent a lint ✓ step — verification is `doctor` + pytest.
- Tests (need real `ffmpeg` on PATH; many tests do real renders):
  ```bash
  pip install -e ".[dev]" && pytest -m "not determinism"   # main suite
  pytest -m determinism                                   # separately; occasionally flaky, see docs/STATUS.md
  pytest tests/test_core.py -k <name>                     # single test/file
  ```
- `tests/test_phase1_ui.py` needs a browser: `pip install -e ".[uitest]" && playwright install chromium` — otherwise it skips itself (`importorskip`).
- CLI (`cutcraft/cli.py:main`, also `python -m cutcraft`): `serve|doctor|demo|agents|eval-asr|conformance|kaggle pack|ingest`. `cutcraft agents` lists the roster; `cutcraft conformance --url http://127.0.0.1:11434/v1 --model qwen3:8b` probes a local LLM.

## Architecture (entrypoints)

Flow: ingest → `analysis/pipeline.py` (cached, versioned stages `derive/audio/scenes/asr`) → candidates → `brain/planner.py` → ops → `render/ffmpeg_renderer.py` (+ ASS captions) → `qc/` + `qa/`. The "Direct & QA" path goes through `intent/` → `orchestrator/director.py` (bounded inspect-repair loop) → `qa/` (requirements + regression guard).

| Dir | Role |
|---|---|
| `cutcraft/core` | `schemas.py` (all persisted contracts), `ops.py` (typed op registry), `store.py` (project folder + undo), `timebase.py`, `migrations.py` |
| `cutcraft/media` | `ffmpeg.py` (only subprocess gateway), `ingest.py`, scenes, silence/energy |
| `cutcraft/asr` / `cutcraft/brain` | Provider interfaces: faster-whisper \| mock/placeholder; planner providers mock (deterministic) \| OpenAI-compatible (Ollama/llama.cpp/vLLM). Both degrade gracefully when absent — placeholder transcripts are flagged (`Transcript.is_placeholder`) |
| `cutcraft/agents` + `tools` + `runs` + `events` | Agent platform: 11 agents (folder each: `agent.yaml`+`skill.md`+`rules.yaml`+`gates.py`+`impl.py`), tool registry, run engine/store, event reducer |
| `cutcraft/intent` / `orchestrator` / `qa` / `qc` | Text → IntentSpec + requirements ledger; Master/Director scheduling + repair; QA verdicts; technical QC checks |
| `cutcraft/api` | FastAPI app (`api/app.py:create_app`); `cutcraft/worker` SQLite job queue + runner; `cutcraft/kaggle` pack/run/verify job contract; `cutcraft/eval` ASR harness |
| `cutcraft/ui` | Static studio (`index.html`, `app.js`, `js/`, `style.css`) — **no build step**, served directly with no-cache + content-hash versioning. Edit in place; there is no bundler/transpiler |

## Code graph (graphify) — saved, query before grepping

A graphify map of this repo is saved in `graphify-out/` (`graph.json`, `graph.html`, `GRAPH_REPORT.md`; gitignored). From the repo root, with the venv that has graphify installed (`pip install graphifyy` into `.venv` if missing — it is tooling, not a project dependency):

```bash
.venv\Scripts\graphify.exe query "<question>"     # broad cross-file question (scoped subgraph)
.venv\Scripts\graphify.exe def <symbol>           # where defined (file:line)
.venv\Scripts\graphify.exe callers <symbol>       # who calls it / what breaks if it changes
.venv\Scripts\graphify.exe outline <file>         # a file's symbols instead of reading it whole
```

`.graphifyignore` (repo root) keeps the nested duplicate tree out of the graph — keep it in sync if that tree moves. After structural code changes, refresh with `.venv\Scripts\graphify.exe update .` (code-only, no LLM); a full rebuild including docs needs a fresh `/graphify` run. Treat the graph as a map, not proof: confirm load-bearing facts at the `file:line` it cites.

## Invariants — breaking these is a bug

- **Integer milliseconds everywhere** (`core/schemas.py`): never float seconds. Source time (`Clip.src_in_ms/src_out_ms`) and timeline time (`Overlay.start_ms`, `SoundItem.start_ms`) are separate concepts — check the field comment before mixing them.
- **LLM decides *what*, code decides *how***: the model never supplies timestamps, paths, or shell commands. Story selection picks candidate ids/roles only; all timing comes from ASR/analysis records. Keep it that way in any new brain/intent code.
- **Every edit goes through `core/ops.py` REGISTRY** (typed, `extra="forbid"` pydantic params) and lands via `Project.commit_plan` (snapshot undo). Agents may only call ops/tools listed in their `agent.yaml` manifest — violations raise `ToolBeltViolation`; manifests naming unknown tools/ops/gates fail registry validation at startup. Adding an op/agent means updating the registry, the manifest allow-list, and gates together.
- **FFmpeg only via `media/ffmpeg.py`, argument arrays, never shell strings** (a few fixed-arg probes/`nvidia-smi`/`fc-list` calls exist elsewhere — don't add user/LLM input to those either).
- **Originals are immutable; the project folder is the source of truth** (`workspace/projects/<id>/`: `project.json`, `editplan.json`, `oplog.jsonl`, `assets/originals/…`). Everything else (proxies, analysis, renders) is rebuildable cache keyed by stage versions in `analysis/pipeline.py:STAGES` — bump the stage version when a stage's output format/logic changes, or stale cache will be reused.
- **Strict schemas + migrations**: models forbid extra fields. Adding/renaming a persisted field requires bumping `SCHEMA_VERSION` in `core/schemas.py` and adding a migration in `core/migrations.py`, or old projects break.
- **User locks are hard**: `ScopeRef`/`Lock` ("Lock for AI") scopes must never be mutated by agents (`actor="ai"`); the user always can.
- **API is local-only by design**: binds `127.0.0.1:8787`; non-localhost bind auto-generates a token. Don't weaken the token middleware, cross-origin POST block, `SERVED` path-prefix whitelist, or `Project.resolve` path-escape check in `api/app.py`/`core/store.py`.
- **Config is env-only, singleton**: `cutcraft/config.py` `get_settings()/set_settings()` — no config files. Workspace default is `$CUTCRAFT_HOME` or `./workspace` **relative to cwd** (Kaggle: `/kaggle/working/…`), so cwd matters for where projects land. Tests must `set_settings()` with mock providers (see `tests/conftest.py`); `pyproject.toml` sets `pythonpath=[".", "tests"]`.

## Generated / caution files

- `docs/AGENTS.md` is **generated — do not hand-edit** (and is not this file). Regenerate after changing agents/tools/ops/gates: `python docs/gen_agents_doc.py` → rewrites `docs/AGENTS.md` from the registries.
- `docs/STATUS.md` is the honest verified/unverified ledger (incl. the flaky `determinism` renders). Check it before claiming a feature works; real-LLM, real-ASR-accuracy, GPU, and Windows paths are listed as not-yet-verified there.
- `REUSE_AUDIT.md`: no third-party source is copied into this repo (ideas re-implemented). Don't paste code from the listed reference repos — especially the copyleft ones (AGPL/GPL) — without re-checking licences.
- Kaggle: `notebooks/cutcraft_kaggle.ipynb` + `cutcraft kaggle pack <project>` / `ingest <project> <result.zip>`; prefer the `media/ffmpeg.py` subprocess rules above over the notebook's fixed-string shell calls.

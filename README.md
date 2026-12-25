<p align="center">
  <img src="cutcraft/ui/cutcraft-mark.svg" width="72" alt="CutCraft mark">
</p>

<h1 align="center">CutCraft</h1>

<p align="center"><b>The AI editing studio that thinks in stories, not just cuts.</b></p>

<p align="center">
  Upload a talking-head recording, say what you want in plain words,<br>
  and get an <b>editable</b> vertical short — story-aware cuts, word-accurate captions,<br>
  ducked music, measured framing, and a QC report you can read.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white" alt="Python 3.12+">
  <img src="https://img.shields.io/badge/FFmpeg-required-007808?logo=ffmpeg&logoColor=white" alt="FFmpeg required">
  <img src="https://img.shields.io/badge/UI-Vue%203%20%2B%20TypeScript-42b883?logo=vue.js&logoColor=white" alt="Vue 3 + TypeScript">
  <img src="https://img.shields.io/badge/runs-100%25%20locally%20%2F%20Kaggle-success" alt="Runs 100% locally or on Kaggle">
  <img src="https://img.shields.io/badge/paid%20services-none-brightgreen" alt="No paid services">
</p>

<p align="center">
  <a href="#quickstart">Quickstart</a> ·
  <a href="#what-it-does">What it does</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#honest-status">Honest status</a>
</p>

---

## Why CutCraft

Most AI editors hand you a flattened video. CutCraft hands you a **project**: every cut,
caption, gain change and grade is a typed, undoable operation in an open plan file —
yours to inspect, lock, reorder or throw away. The AI proposes; measurements decide;
your locks are never crossed, and originals are never modified.

- **Zero paid services.** Runs on your PC (CPU) or in a Kaggle notebook (T4 ×2) from the same code.
- **Degrades honestly.** No ASR model? You get a clearly-flagged placeholder transcript, not fake confidence. No LLM? A deterministic rule-based planner takes over.
- **Verified, not vibes.** Every agent run ends in measured gates and a QA verdict against a requirements ledger it wrote down first — length, loudness, captions, scope ("nothing else changed") — with bounded auto-repair and revert-on-collateral.

## What it does

| | |
|---|---|
| 🎬 **Editable timeline** | Multi-track studio (video, dialogue waveform, captions, titles, music bed, SFX) with drag, trim, split, snap, grease-pencil marks, live + rendered preview, volume, fullscreen and safe-area guides |
| 🗣️ **Word-level transcript** | Speaker-labelled, confidence-scored, click-to-seek; cut/restore/move text and the timeline follows |
| 💬 **Direct it in words** | *"Tighten the pauses, captions bigger and yellow, music quieter, keep me in frame"* — scoped to the playhead, a clip, or a hand-drawn mark; clarifying questions when ambiguous |
| 🤖 **17 specialist agents** | Intake, audio/visual/speech analysis, story, fine cut, framing, motion, colour, dialogue cleanup, graphics, captions, sound design, mix, render, QA — visible tasks, measured gates, per-task revert |
| 🎥 **Measured framing** | Face/speaker tracking writes the vertical crop path (smooth, bounded, scene-cut aware); multi-camera takes are audio-aligned and cut on speaker turns |
| 🔊 **Measured audio** | Silence/energy maps, EBU R128 loudness, beat grids; renders master in two loudnorm passes (target ±0.5 LU, true-peak ≤ −1 dBTP), music ducks under speech |
| ✅ **QA with receipts** | Requirements ledger verified against the rendered file; failures get bounded repairs or an honest revert — never a silent pass |
| 📦 **Portable projects** | Everything lives in one folder per project; zip it for backup or move it to Kaggle (`cutcraft kaggle pack` / `ingest`) |

## How it works

```
footage ─▶ analyze ─▶ candidates ─▶ story plan ─▶ agent run ─▶ render ─▶ QC + QA verdict
   ▲            │            │             │             │            │
   └────────────┴── cached stages, resumable after any crash ──────────┘
```

1. **Ingest** probes the file, builds a 720p proxy + thumbnail, extracts audio.
2. **Analysis** (cached, resumable) measures silences, loudness, scenes, faces, shots,
   colour, beats, diarisation — and transcribes with faster-whisper word timings.
3. **Candidates** are scored, explained moments ("hook · reasons: strong opening, contains pricing").
4. **Edit** means typed operations on the plan — drag trims, splits, word cuts — all undoable.
5. **Direct** turns words into a scoped instruction; a run of agents executes it as visible
   tasks, renders a preview, and QA verifies the result against the ledger before it sticks.
6. **Export** renders preview/final/preset MP4s with captions burned in, loudness-mastered,
   cover frame picked, and an EDL/OTIO timeline beside it.

**Principles the code enforces:** the LLM decides *what*, code decides *how* (models never
supply timestamps, paths or shell commands); integer milliseconds everywhere; source time and
timeline time are separate concepts; every edit goes through one typed op registry; locks are hard.

## Quickstart

**Windows** — install [Python 3.12+](https://www.python.org) and FFmpeg
(`winget install Gyan.FFmpeg`), then double-click **`run_windows.bat`**, or:

```powershell
pip install -e ".[asr,scenes]"
cutcraft doctor   # preflight: ffmpeg, filters, ASR/LLM providers, agent registry
cutcraft serve    # http://127.0.0.1:8787
```

**No footage handy?** `cutcraft demo && cutcraft serve` creates a synthetic project to click through.

**Kaggle / Colab (free GPU)** — upload this folder as a Dataset (`cutcraft-src`) on Kaggle or into
`/content` on Colab, then open **`notebooks/cutcraft_gpu.ipynb`** (GPU T4, Internet on): one notebook
auto-detects the platform and GPU count. Mode A runs the full studio (Whisper on GPU 0, Ollama on the
last GPU, or your Gemini/OpenRouter key from the platform's secret store) behind a token-protected
tunnel; Mode B is a batch worker for PC-packed jobs (`cutcraft kaggle pack` / `cutcraft kaggle ingest`).
Notebook sessions are temporary — download exports before the session ends.

**Configuration** is environment-only (see `.env.example`): point `CUTCRAFT_LLM_URL` /
`CUTCRAFT_LLM_MODEL` at any OpenAI-compatible server (Ollama, llama.cpp, vLLM). Check a local
model with `cutcraft conformance --url http://127.0.0.1:11434/v1 --model qwen3:8b`;
`cutcraft agents` lists the roster. Linux/macOS: `./run.sh`.

## Architecture

```
cutcraft/
  core/          schemas (every persisted contract), ops registry, store + undo, migrations
  media/         the only FFmpeg gateway (argument arrays, never shell strings), ingest, scenes
  asr/  brain/   provider interfaces: faster-whisper | mock · mock rules | OpenAI-compatible LLM
  analysis/      versioned, cached stage pipeline (derive → audio → scenes → asr → candidates)
  agents/        17 agents — manifest, skill pack, rules, gates, implementation (folder each)
  tools/ runs/ events/   tool registry · run engine/store · event reducer
  intent/ orchestrator/ qa/ qc/   text → IntentSpec + ledger · Master/Director + bounded repair · verdicts · technical checks
  render/        EditPlan → FFmpeg filtergraph + ASS captions
  worker/ api/ kaggle/ eval/      SQLite job queue · FastAPI (local-only) · Kaggle contract · ASR harness
  ui/            Vue 3 + TypeScript studio (built to ui/dist, served same-origin — no separate dev server needed)
```

The same codebase runs locally and on Kaggle. Read `docs/STATUS.md` for the honest
verified/not-yet-verified ledger, `docs/AGENTS.md` for the generated agent/tool/op roster,
and `docs/QA_PERSONA_TEST.md` for a full end-to-end creator-journey test record.

## Development

```bash
pip install -e ".[dev,asr,scenes]"     # core + test tooling
pytest -m "not determinism"            # 742 backend tests
pytest -m determinism                  # byte-identical render checks (occasionally flaky)
cd cutcraft/ui && npm install && npm run test && npm run build
```

There is no lint/typecheck CI gate beyond pytest + `vue-tsc`; `cutcraft doctor` is the preflight.
Everything else worth knowing is in `AGENTS.md` (repo conventions and invariants) — read it
before changing agents, ops or persisted schemas.

## Honest status

CutCraft is developed in verified slices: every capability above is covered by tests that render
real media with FFmpeg, and `docs/STATUS.md` records exactly what is verified, what is
approximate (live-preview mixing, colour predictions from frame means, stepped speed ramps),
and what is not yet verified (real-LLM accuracy at scale, GPU paths, mouth-motion speaker checks).
Licences and reuse notes: `LICENSE`, `THIRD_PARTY_NOTICES.md`, `REUSE_AUDIT.md`.

<p align="center"><i>Built for creators who'd rather keep the project file than the exported video.</i></p>

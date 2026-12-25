# Stage A analysis — CutCraft vs planv1.0.md (2026-12-25)

Summary: CutCraft already implements most of plan Phases 1–6 (the plan largely
describes the existing system, which predates it). Verified 2026-12-24:
742 backend tests + 2 determinism + 43 Vitest + Playwright smoke, all green.
Real gaps for v1.0: cloud provider presets/ledger/fallback (P2.2/P2.4 partial),
optional pyannote diarisation (P3.4), Remotion captions/titles (P5.5, owner chose
"adopt now"), J/L cuts (P5.3 partial), and a first-class Kaggle+Colab notebook.
Owner decisions: see `decisions.md`.

## A1. Inventory

- **Languages/stack:** Python ≥3.12 backend (FastAPI, SQLite, Pydantic strict
  schemas), FFmpeg/FFprobe only via `media/ffmpeg.py` argument arrays; Vue 3 +
  TypeScript + Pinia frontend (Vite build to `ui/dist`, served same-origin by
  FastAPI); faster-whisper ASR; OpenAI-compatible LLM providers (Ollama/llama.cpp/
  vLLM) + deterministic mock; PySceneDetect optional extra.
- **Entry points:** `cutcraft` CLI (`serve|doctor|demo|agents|conformance|kaggle
  pack|ingest|eval-asr`), `run_windows.bat`/`run.sh`, `notebooks/` (Kaggle GPU
  notebook — to be generalised), VS Code F5 launch config.
- **Entry flow:** ingest → `analysis/pipeline.py` (cached stages) → candidates →
  `brain/planner.py` or agent run (`orchestrator/` + `runs/engine.py`) →
  `render/ffmpeg_renderer.py` (+ASS captions today) → `qc/` + `qa/`.
- **Env config:** settings are env-only (`cutcraft/config.py`, `.env` loaded by
  CLI); workspace defaults to `$CUTCRAFT_HOME` or `./workspace` (Kaggle:
  `/kaggle/working/cutcraft_workspace`).
- **Docs:** `README.md` (landing page, refreshed 2026-12-24), `docs/STATUS.md`
  (verified/unverified ledger), `docs/AGENTS.md` (generated roster), `AGENTS.md`
  (repo conventions/invariants), `docs/QA_PERSONA_TEST.md`, licences/audits.

## A2. Run it (evidence)

- `cutcraft doctor`: green — ffmpeg + all required filters, faster-whisper:small:cpu,
  editor brain openai_compat:llama3.1:8b, 17 agents validated (re-run 2026-12-25).
- Tests (2026-12-24): `pytest -m "not determinism"` **742 passed, 4 xfailed**;
  `-m determinism` 2 passed; Vitest 43/43; Playwright smoke 1 passed.
- Live QA persona run (`docs/QA_PERSONA_TEST.md`): ingest → analyze → draft →
  edits → instruct → runs → exports all exercised in a real browser; the 15
  findings from that session are fixed (foundation pass `ebcf100`).

## A3. Feature trace (summary; full matrix in PROGRESS.md)

WORKING: projects CRUD/import/export, upload (size-limited, probe-validated),
proxies (720p, fps=30 CFR), thumbnails, ASR (placeholder-flagged), scenes,
silences/energy, shots/colour/beats, diarisation (energy-VAD), candidates,
planner + 17-agent runs with gates/retries/revert, timeline editing (all ops),
transcript editing, captions (ASS), titles/graphics, framing (YuNet or motion
fallback), multicam sync, sound design, mixer (loudnorm 2-pass), renderer
(cut/crop/speed/fades/transitions), QC + QA ledger + regression guard + bounded
repair, versions/undo/compare, OTIO/EDL export, cover-frame pick, jobs with
progress/cancel/resume, Kaggle job contract (pack/run/ingest).

PARTIAL: provider presets/ledger/fallback/cache (P2.4); J/L cuts (P5.3);
repeated-take hints are signals not verdicts (P3.8); picture checks are
frame-mean predictions (P6.2); OTIO not yet opened in DaVinci (P8.3); style
memory is derived-only (P12.2).

MISSING (to add this pass): Gemini/OpenRouter presets (P2.2), persisted usage
ledger + fallback chain + response cache (P2.4), optional pyannote (P3.4),
Remotion captions/titles (P5.5), Kaggle+Colab notebook (NB*).

DEFERRED by decision: WhisperX (P3.3), J/L cuts (P5.3), SAM 2 / DeepFilterNet /
generative VFX (P11), genre packs (P10), fine-tuning (P12.4).

MOCKED (labelled in UI/code, by design): mock ASR/LLM providers for offline/dev;
placeholder transcripts flagged `is_placeholder`. No fake controls in the UI.

## A4. Health review

- Secrets: env-only config, `.env` gitignored, keys never logged (provider logs
  carry token counts/cost, not keys); FastAPI local-only bind + token middleware +
  origin/Host checks (`test_r02_hardening`).
- Shell execution: FFmpeg only via argument arrays in `media/ffmpeg.py`; the two
  fixed-string exceptions are the Ollama installer curl and cloudflared download
  in `kaggle/launcher.py` (no user/LLM input) — flagged for notebook hardening:
  pin/checksum where practical, never interpolate user values.
- Paths/uploads: `Project.resolve` escape check, media `SERVED` whitelist,
  safe filenames, 4 GB default upload cap (`CUTCRAFT_MAX_UPLOAD_MB`), probe
  validation rejects non-media (422).
- Dead code: legacy vanilla UI and Phase docs already removed in prior passes;
  `duck_depth_db` vestiges removed in foundation pass.

## A5. Gap matrix

See `docs/PROGRESS.md` (one row per plan task ID + notebook tasks NB1–NB6).

## A6. Benchmarks (local Windows PC, CPU, 2026-12-25)

| Benchmark | Measured |
|---|---|
|60 s transcription, faster-whisper `small` CPU int8|4.3 s (synthetic-tone slice incl. model load; real speech will be slower)|
|Local text call (Ollama llama3.1:8b, CPU)|full instruct intent+run-plan ≈3.5 min in persona QA (2026-12-24); single chat calls seconds–tens of seconds|
|Local vision call|not measured — no VLM configured on this machine (provider `none`, honest fallback)|
|30 s-class preview render|demo plan preview 3.2 s; QA project 72 s preview+QC job ≈40 s wall (render+QC, excl. queue wait)|

## A7. Adjusted plan for this pass

1. **Notebook (owner priority):** one auto-detecting Kaggle+Colab notebook +
   launcher GPU-count awareness, secrets wiring, UI build step; local launch
   unchanged. Acceptance: notebook cells validated locally (JSON schema, cell
   execution of platform-independent parts), `doctor` green, suite green.
2. **Phase 2 completion:** Gemini/OpenRouter presets, persisted usage ledger,
   fallback chain, hash cache. Acceptance: fake-transport tests (quota error,
   bad JSON, fallback, ledger counts, no key in logs).
3. **Phase 3:** optional pyannote behind `CUTCRAFT_HF_TOKEN`. Acceptance: token
   unset ⇒ unchanged behaviour (existing tests); token set path unit-tested with
   import guard.
4. **Phase 5.5:** Remotion caption/title renderer behind `CUTCRAFT_CAPTIONS`,
   ASS fallback. Acceptance: local Remotion render of a 2 s clip if Node/Chromium
   available; ASS path regression tests stay green either way.
5. Phases 1/4/6/8/9: verify-and-mark (evidence exists); Phase 7 blocked (owner
   videos); Phases 10–12 deferred per scope.

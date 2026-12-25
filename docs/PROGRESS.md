# PROGRESS — CutCraft v1.0 (planv1.0.md)

Status values: `todo`, `in progress`, `blocked`, `done`, `deferred`.
Evidence = the test/command that proves it. Stage A docs: `docs/ANALYSIS.md`,
`decisions.md`. Baseline at Stage A: 742 backend tests + 2 determinism + 43
Vitest green (2026-12-24), `doctor` green.

## Phase 1 — media core

| Task | Status | Evidence | Notes |
|---|---|---|---|
| P1.1 Project/asset storage, upload validation | done | `test_projects.py`, `test_render_api.py` upload tests; size cap + probe validation in `api/app.py` | 4 GB default cap, role whitelist, originals immutable |
| P1.2 FFprobe metadata + proxies | done | `test_core.py`, ingest tests | 720p proxy, thumbnail, 16 kHz audio |
| P1.3 VFR→CFR conversion | done | proxy chain `fps=30` (`media/ingest.py`); renderer fps filter per profile | Proxy is the editing reference; final render re-encodes at profile fps |
| P1.4 Timeline schema, validator, versions | done | `test_schema_v3*`, `test_ops_v3`, strict schemas + `validate_plan` | Integer ms; migrations in `core/migrations.py` |
| P1.5 Renderer cut/merge/crop/speed/fades/mix/export | done | `test_r52_motion.py` (incl. constant-speed truncation regression `ebcf100`) | Speed bug found+fixed in foundation pass |
| P1.6 Job queue progress/cancel/resume | done | worker tests; cancel added `ebcf100` | SQLite queue, stage caches resume |

Accept (plan): hand-written timeline renders correctly — covered by render/QC suites.

## Phase 2 — model gateway

| Task | Status | Evidence | Notes |
|---|---|---|---|
| P2.1 Provider interface + mock | done | `brain/providers/base.py`, `mock.py`; conformance tests | |
| P2.2 Gemini/OpenRouter/Ollama adapters | done | `test_gateway.py` preset tests; presets over OpenAI-compat (both vendors expose it) | Key env: `GEMINI_API_KEY`/`OPENROUTER_API_KEY`, never logged (asserted in tests) |
| P2.3 Structured output validation + repair | done | `_chat` retries, `chat_structured` schema validation, intent-layer sanitising | ≤2–3 attempts then visible failure |
| P2.4 Routing, usage ledger, fallback, cache | done | `test_gateway.py`: quota + bad-JSON fallback, persisted ledger (`llm_usage.json`), hash cache (`CUTCRAFT_LLM_FALLBACK`/`CUTCRAFT_LLM_CACHE`) | Role routing existed (`model_for`); ledger/cache/fallback added |

## Phase 3 — footage understanding

| Task | Status | Evidence | Notes |
|---|---|---|---|
| P3.1 Scene detection (PySceneDetect) | done | `test_phase2_visual.py` | Optional extra `[scenes]` |
| P3.2 Transcription (faster-whisper) | done | `test_asr.py`, persona QA (478 real words) | Placeholder flagged when absent |
| P3.3 WhisperX word timing | deferred | — | faster-whisper word timestamps + energy-VAD alignment instead (see decisions.md) |
| P3.4 pyannote diarisation (optional) | done | `test_pyannote_diarisation.py` (fake pipeline: turns mapped S1/S2, unavailable→None); behind `CUTCRAFT_HF_TOKEN` + `diarise` extra | Fallback: MFCC agglomerative diarisation; licence in THIRD_PARTY_NOTICES.md |
| P3.5 Frame sampling + scene descriptions | done | shots + optional VLM captions/OCR | Honest `none` offline |
| P3.6 Beat detection | done | `test_phase2_beats.py` | |
| P3.7 Multicam/external-audio sync | done | `test_phase2_multicam.py` (audio cross-correlation, av_offset) | |
| P3.8 Repeated-take comparison | done (partial) | candidates + embedding hints (`test_text_embeddings.py`) | Signals recorded, not auto-verdicts |
| P3.9 Searchable cached index | done | analysis artifacts per project, stage-versioned cache | |

## Phase 4 — agents and live queue

| Task | Status | Evidence | Notes |
|---|---|---|---|
| P4.1 Intake + creative brief | done | intent interpreter + clarifying questions (persona QA) | |
| P4.2 Master agent + task queue | done | `orchestrator/master.py`, `test_brain_schedule.py` | |
| P4.3 Sub-agents, allowlists, schemas | done | `docs/AGENTS.md` roster; registry validation at startup | 17 agents, 98 gates |
| P4.4 Skill files | done | `agents/*/skill.md` | |
| P4.5 Live events UI, cancel/retry/resume | done | QueueView/Relay; cancel `ebcf100`; engine recover on restart | |

## Phase 5 — talking-head complete

| Task | Status | Evidence | Notes |
|---|---|---|---|
| P5.1 Selects + hook finding | done | candidates with reasons/scores | |
| P5.2 Rough cut (mistakes/repeats/silences) | done | fine_cutter + `test_fine_cutter_*` | Word-edge safe |
| P5.3 Fine cut pacing/punch-ins/J-L cuts | deferred (J/L) | punch-ins done (`test_fine_cutter_jumpcuts`); J/L audio-lead cuts not implemented | See decisions.md |
| P5.4 Audio cleanup/levels/ducking/loudness | done | dialogue chain, mixer, 2-pass loudnorm (`test_mix_mastering`) | Mixer crashes fixed `ebcf100` |
| P5.5 Remotion captions + titles in safe areas | done | `tests/test_remotion_captions.py` (props, gating, end-to-end render when deps present); alpha verified via libvpx decoder | Gated by `CUTCRAFT_CAPTIONS=remotion\|auto`; ASS automatic fallback; notebook NB5 opts in |
| P5.6 Face-aware reframing + manual override | done | framer + inspector crop controls | YuNet or motion fallback |
| P5.7 Basic colour correction + presets | done | colorist + looks (`test_phase3_colour`) | Frame-mean predictions, labelled |

## Phase 6 — QA and tagged re-editing

| Task | Status | Evidence | Notes |
|---|---|---|---|
| P6.1 Code checks | done | `qc/` + `qa/requirements.py` (`test_phase1_qa`) | Incl. per-stream av_sync (foundation pass) |
| P6.2 Vision checks | done (partial) | picture check in QA suite; optional VLM | Covered-face/unreadable-text are prediction-grade |
| P6.3 Brief compliance | done | requirements ledger checks | |
| P6.4 ≤2 automatic fix rounds | done | Director repair loop (`test_phase1_e2e`) | Then honest failure/revert |
| P6.5 Tagged re-edit, locks respected | done | ScopeRef + locks (`test_r12_ops_locks`, tagged-removal e2e) | Scope leaks fixed `ebcf100` |
| P6.6 Preview/compare/undo/approve/export | done | versions UI + export presets | |

## Phase 7 — measure quality

| Task | Status | Evidence | Notes |
|---|---|---|---|
| P7.1 Collect 20–30 raw videos | blocked | — | Owner task (needs owner's footage + human edits) |
| P7.2 Score drafts (Appendix B) | blocked | scoring sheet in plan | Depends on P7.1 |
| P7.3 Log manual fixes/time | blocked | — | Depends on P7.1 |
| P7.4 Failures → tests/skills | todo | ongoing practice (foundation pass came from this loop) | |
| P7.5 Unseen holdout videos | blocked | — | Depends on P7.1 |

## Phase 8 — professional controls

| Task | Status | Evidence | Notes |
|---|---|---|---|
| P8.1 Frame-accurate trim/split/move/snap | done | timeline (ms-exact + frame steppers), snap | |
| P8.2 Manual audio levels + caption editing | done | inspectors, transcript word edit | |
| P8.3 OTIO export + DaVinci/Premiere test | done (partial) | `export_timeline` (CMX3600/FCPXML/OTIO) | Opening in DaVinci Resolve = owner manual check |
| P8.4 Document non-transferables | done | export report lists omissions | Remotion note added with P5.5 |

## Phase 9 — hardening

| Task | Status | Evidence | Notes |
|---|---|---|---|
| P9.1 Error recovery, cleanup, logging | done | stage caches, interrupted-job recovery, `test_r02_hardening` | |
| P9.2 Setup script + README | done | `run_windows.bat`, `run.sh`, landing README (2026-12-24) | Notebook NB* below extends this |
| P9.3 Security review + licence report | done (partial) | `test_r02_hardening.py`, `THIRD_PARTY_NOTICES.md`, `REUSE_AUDIT.md` | Owner licence confirmation still open per STATUS.md |

## Phase 10 — more genres

| Task | Status | Evidence | Notes |
|---|---|---|---|
| P10 travel/cinematic, gaming, events, sport, documentary, advertising | deferred | — | Post-v1.0, one genre at a time per plan |

## Phase 11 — advanced tools

| Task | Status | Evidence | Notes |
|---|---|---|---|
| P11.1 SAM 2 masking | deferred | — | Licence review first (plan §8) |
| P11.2 DeepFilterNet | deferred | dialogue chain covers denoise partially | |
| P11.3 Shot colour matching | done (partial) | colourist match gates (frame-mean predictions) | |
| P11.4 Compositing/effects library | done (partial) | graphics + sound design presets | |
| P11.5 Optional rented-GPU worker | deferred | Kaggle/Colab notebook is the v1.0 GPU path (NB*) | Cost-cap design post-v1.0 |
| P11.6 Generative VFX | deferred | — | Explicitly last per plan |

## Phase 12 — learning from corrections

| Task | Status | Evidence | Notes |
|---|---|---|---|
| P12.1 Save draft/approved/diff (consented) | done (partial) | `learning.py` derives profile from committed revisions | Consent/opt-out surface is minimal |
| P12.2 Preferences view/edit/delete | done (partial) | derived profile in prompts; no dedicated UI editor | |
| P12.3 Retrieve examples into prompts | done | style_memory injected in planner prompts | |
| P12.4 Fine-tuning | deferred | — | Only with data + measured gain (plan's own bar) |

## Notebook (owner priority, this pass)

| Task | Status | Evidence | Notes |
|---|---|---|---|
| NB1 One notebook for Kaggle + Colab, platform auto-detect | done | `notebooks/cutcraft_gpu.ipynb` (12 cells, all parse-checked); old kaggle-only notebook removed | Local execution of GPU cells impossible here — validated by AST + launcher unit checks |
| NB2 GPU auto-assignment (Whisper/Ollama on 1×T4 and 2×T4) | done | `assign_gpus(1)=(0,0)`, `(2)=(0,1)`; kaggle tests green | Serialised job runner makes single-GPU sharing safe |
| NB3 UI build inside notebook (dist) with loud failure if Node missing | done | notebook cell 4 (npm ci/build guarded, apt fallback, explicit warning) | Verified locally that `npm run build` produces `dist/index.html` |
| NB4 Secrets wiring (Gemini/OpenRouter/HF token from platform secret stores) | done | notebook cell 5 (Kaggle Secrets / Colab userdata, values never printed) | Cloud preset + fallback env set only when keys present |
| NB5 Optional Remotion deps cell (skipped when captions=ass) | done | notebook cell 5b (npm ci guarded, sets env only on success) | First render downloads headless Chromium (~200 MB) |
| NB6 Local-PC launch unchanged (doctor + suite + smoke) | done | doctor green; full suite 757 passed + 2 determinism (2026-12-25); Vitest 43/43; Playwright smoke green | One real bug caught by the control: cache poisoning in the new LLM cache (fixed + regression test) and a Windows false-Colab detection (fixed) |

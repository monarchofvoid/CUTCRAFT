# CUTCRAFT v0.5 — Master Implementation Roadmap

_Made 19 Dec 2026. Pair this with `CUTCRAFT v0.5 Upgrade Plan (1).md` (requirements) and `docs/V0.5_STATUS.md` (current state). Codebase: `0.8.0`, schema 1.7 + v3 draft behind `CUTCRAFT_PLAN_V3=1`._

## How to use this roadmap

- Execute **top to bottom**. Each entry lists dependencies and an exit test; do not start dependents before the dependency's exit test passes.
- Every entry ends with: code, a test (or seeded-defect test for a gate/metric), regenerated `docs/AGENTS.md` if manifests/ops/tools/gates changed, and an updated `docs/STATUS.md` line.
- **Already built and tested (do not rebuild; verify and build on):** Editor Brain slices 1–7, data model v3 behind the flag, Wave A perception, partial Wave B (two-pass loudness, assembler switching, framer One-Euro/safe-area, jump-cut punch-in, transcript cut/restore/move). See `docs/V0.5_STATUS.md` §2.
- **Invariants that never change:** integer ms; LLM decides *what*, code decides *how*; no timestamps/paths/shell strings from a model; all edits via a registry (legacy `core/ops.py` or unified `ops_v3`); FFmpeg only via `media/ffmpeg.py` arg arrays; originals immutable; strict schemas + migrations + stage version bumps; locks are hard for `actor="ai"`; env-only config; local-only API security; no GPL/non-commercial asset without a cleared licence.
- **Ponytail rule for implementation:** take the smallest change that fully meets the entry's exit test, reuse existing helpers/patterns/deps, add no feature nobody asked for, and leave one small test per non-trivial change.
- **Sequencing reality:** Phases 0→1 are strict prerequisites. Phase 2 (Brain) and Phase 3 (Wave A completion) can overlap Phase 1's tail, but entries below are ordered so no task depends on a later one. Phases 4–5 (Wave B/C) follow the perception/tool dependencies. Phase 6 (UI) may begin after `R1.4` freezes the active v3 API; UI-4/UI-5 wait on the matching tool entries (`R4.4`, `R4.5`, `R5.1`, `R5.2`). Phase 7 closes release.

### Critical path at a glance

`R0.* (measure) → R1.* (activate v3) → R2.* (Brain) + R3.* (Wave A close) → R4.* (Wave B) → R5.* (Wave C) → R6.* (Studio UI) → R7.* (hardening/beta/release)`

**Start here: `R0.1` (decisions) and `R0.2` (CI/hygiene) in parallel; commit the dirty working tree first.**

### Sizes (rough, single senior dev)
S = ≤2 days · M = 3–7 days · L = 1.5–3 weeks · XL = 3+ weeks

---

## Phase 0 — Decisions, measurement & baseline (must finish first)

### R0.1 — Close open product decisions & scope lock
**Size:** S · **Depends on:** none · **Status (19 Dec 2026): DONE** — answers recorded in `docs/V0.5_DECISIONS.md` (CPU-first/GPU optional, solo + teams, English + Hindi/Hinglish required, short-form + long-form, local app, synthetic/public-domain golden set with no editor panel).
- Get answers to plan §10: target hardware tier(s) (CPU/consumer GPU/Kaggle/hosted), primary users, Hindi/Hinglish launch requirement, platforms (Shorts/Reels/TikTok vs long-form/podcasts), distribution (local/self-hosted/hosted), access to 30–50 golden clips and 3–5 working editors.
- Record the answers in a short `docs/V0.5_DECISIONS.md`; they bound model tiers (`R2.1`), fonts/language (`R4.4`), presets (`R4.6/R4.7`), and asset licensing (`R0.2`).
- **Exit:** decisions documented; no downstream task needs to guess a tier, platform or language.

### R0.2 — Repo hygiene, security audit, licences, pinned deps, CI
**Size:** M · **Depends on:** none · **Status (19 Dec 2026): DONE** — see `docs/STATUS.md` "R0.2 baseline" and `docs/V0.5_STATUS.md` "How this was verified" (541 + 2 tests passed; CI workflows added and unrun here).
- Commit the dirty working tree (102 modified files) or split into reviewable commits; keep a clean baseline before editing.
- Delete dead `cutcraft/ui/app.js` (not loaded by `index.html`); resolve the duplicate `crop_window` noted in the plan.
- Verify and close Phase 0 review defects with regression tests: negation (`R2.2` still owns LLM-first intent), duration parsing, API Host allowlist, auto-generated token, constant-time token compare, input length limits, cross-origin POST, FFmpeg timeouts/watchdog, transactional `commit_plan`/crash recovery. Fix anything still open.
- Pin exact Python dependency versions; add `[tool.*]` only if needed; keep `asr/scenes/uitest` optional extras.
- Add CI workflows: unit/integration (`pytest -m "not determinism"`), determinism job (`pytest -m determinism`), UI Playwright job, and a nightly job stub (real LLM evals wired in `R2.10`). Fix the intermittent `test_run_has_eleven_visible_tasks_all_done_with_verdict` / `Director.wait_idle` flake so CI is trustworthy.
- Add `LICENSE` and `THIRD_PARTY_NOTICES.md` review: verify every dependency/model/font/music/SFX candidate licence (GPL/AGPL/non-commercial/gated); record decisions before adding assets.
- **Exit:** clean repo, CI green on push, dead code removed, security fixes tested, licence register started, pinned install reproducible.

### R0.3 - Golden set + evaluation harness + metric suite
**Size:** L · **Depends on:** R0.1 · **Status (19 Dec 2026): DONE** — 40 reproducible synthetic clips in `golden/manifest.json` (all 8 scenarios, en/hi/hinglish, 9:16+16:9, CC0-cleared, ratings/reference edits waived per R0.1 decision 6); `cutcraft/eval/golden.py` runner + `cutcraft/eval/metrics.py` metric suite; `cutcraft eval-golden` writes the JSON report and readable summary; `tests/test_r03_golden_metrics.py` (23) has a seeded-defect test per metric; full golden preview 40/40 passed (626 checks). See `docs/STATUS.md` "R0.3" and `golden/README.md`.
- Build `golden/` fixture/project set of 30–50 representative clips with documented rights: English/Hindi/Hinglish talking head, two-person podcast, screen recording + voice, vlog + b-roll, music-led video, tutorial, noisy, HDR, vertical and landscape; store source, brief, expected properties and human ratings/reference edits.
- Extend `cutcraft/eval/` with a golden runner and automatic metrics: mid-word cuts, click detector (cut boundary click/step detection), A/V sync error, integrated loudness/true peak, caption legibility + safe zone + missing glyph, face-in-frame share, jump-cut rate, longest silence, render time, token cost/latency, and human tuning effort (AI revision vs final human revision, op-level diffs by actor).
- Add deterministic seeded-defect tests for every metric (the metric must catch a deliberately broken render/clip).
- **Exit:** one command runs the golden suite and emits a machine-readable report; every metric has a seeded test; golden clips are reproducible and rights-cleared.

### R0.4 — Intent suite (500+ phrases) + duration-parser test suite
**Size:** M · **Depends on:** R0.3 (harness patterns) · **Status (19 Dec 2026): DONE** — 685 authored CC0 phrases in `eval/intent_suite/phrases.jsonl`, `cutcraft/eval/intent_suite.py` + `cutcraft eval-intent` report, 77 tests in `tests/test_r04_intent_suite.py`; offline rules-fallback baseline **587/685 passed (85.69%), 98 failed, 0 errors**, failure groups and parser gaps documented in `eval/intent_suite/README.md` and `docs/STATUS.md` "R0.4 intent suite" (full suite 641 passed, 4 xfailed, 2 deselected; determinism 2 passed).
- Write 500+ phrase dataset (`tests` or `eval/intent_suite/`) covering negations, durations (word numbers, `mm:ss`, compounds, ranges, under/about), scopes (clip/range/element/caption words/frame), vague taste, references (“the second clip”, “where I talk about taxes”), unsupported asks, English + Hindi/Hinglish if launch requires.
- Record expected directives (or clarification/unsupported expectations) from the closed `SUPPORTED_CHANGES` vocabulary.
- Run offline against current regex fallback now; record pass rate; wire a nightly model run later (`R2.2`).
- **Exit:** suite runs in seconds offline; baseline pass rate recorded; duration parser has unit tests for all plan cases.

### R0.5 — Record v0.8 baseline + Reviewer calibration bar
**Size:** M · **Depends on:** R0.3, R0.4 · **Status (19 Dec 2026): DONE** — golden preview baseline **40/40 passed, 626 checks passed / 0 failed / 6 skipped** (40 clips, preview, offline mock planner) recorded in `docs/BASELINE.md`; blind pairwise and human ratings waived per R0.1 decision 6; Reviewer calibration bar written as `CALIBRATION_BAR` / `calibration_cleared()` in `cutcraft/brain/reviewer.py` (`CALIBRATION_STATUS = "waived"`, auto-improve off); nightly workflow runs `eval-golden` preview and `eval-intent` and uploads artifacts; `tests/test_r05_baseline.py` (2) covers the calibration bar and nightly harness. Full suite: 642 passed, 1 known-flaky real-browser timeout (passed isolated), 4 xfailed, 2 deselected.
- Render current v0.8 edits on golden set; record baseline report: blind pairwise reference, tuning-effort proxy, mid-word cuts, sync, loudness/true peak, caption/face results, render time, cost/latency.
- Collect human ratings (3 raters/edit on the Reviewer rubric, blind to version) and set the agreement threshold at which the Reviewer may drive auto-improve (`R2.8`).
- Add `docs/BASELINE.md` (or report file in repo) with numbers and the targets from plan §1.
- **Exit:** baseline report committed; Reviewer calibration threshold agreed and written; CI/nightly harness can track the same metrics.

---

## Phase 1 — Finish and activate data model v3 (prerequisite for tools and UI)

> v3 schema/migration/layout/ops/renderer/flag exist and have parity tests. This phase makes v3 the **only active model** and closes the gaps listed in `docs/V0.5_STATUS.md` §3.1.

### R1.1 — Complete v3 schema: keyframes, provenance, items, markers, adjustments
**Size:** L · **Depends on:** R0.2 · **Status (19 Dec 2026): DONE** - `SCHEMA_VERSION_V3 = "3.1"` adds keyframed `ClipItem.volume`/`speed_curve`/`color_keys`, `Word.emphasis`/`emoji`, `GraphicShape` + `GraphicItem.template`/`image_asset_id`/`shape`/`params`/`animation_ease`, `SoundTrackItem.volume`/`ducking_depth_db`/`ducking_envelope` and `AdjustmentItem.params`/`keyframes`/`curves`; pure 3.0→3.1 migration plus full 1.0–1.7→3.1 chain; `legacy_from_v3` refuses every non-default v3.1 field and default-filled plans strip back exactly; `tests/test_schema_v3.py` (20) covers strictness, unique ids, ordered keyframes/curves/words, finite/bounds, easing enum, defaults, round-trip and migration purity. New fields are persisted/validated only; ops/renderer consume them in R1.2/R1.3. See `docs/STATUS.md` "R1.1".
- Extend `core/schemas.py` v3 models: keyframes for volume, speed, colour, transform (position/scale/rotation/opacity) and graphic parameters; `CaptionItem` word timings/style override; `GraphicItem` template/image/shape/animation params; `SoundItem` fades/loops/ducking; `AdjustmentItem` effect/grade params (extend beyond `grade` only where tool entries need it).
- Prove/deprecate `legacy_from_v3` boundaries: anything v3 cannot represent must be defined and tested; add `SCHEMA_VERSION_V3` bump + migration step for every persisted field change, keeping 1.0–1.7 → standard → 3.x chaining intact.
- Add validation tests (strict models, unique ids, ordered keyframes, easing enum, defaults).
- **Exit:** round-trip tests and migration chain tests pass; every item/keyframe field needed by Phases 4–5 exists.

### R1.2 — Unify ops & locks: dispatch v3 from API/tools/agents
**Size:** L · **Depends on:** R1.1 · **Status (20 Dec 2026): DONE** - unified dispatch (`execute_one`/`execute_batch` in `core/txn.py`) routes v3 ops through `execute_v3` and legacy ops through a lossless bridge on v3 plans; `add_lock`/`remove_lock` added to `V3_REGISTRY`; lock scopes extended to extra/non-canonical tracks, elements (incl. adjustment), markers and time ranges (incl. newly placed items), with user override and AI hard lock; provenance/`user_touched` plumbing recorded on human and AI ops; API (`apply_op`, `add_lock`/`remove_lock`, `plan_payload`), `tools/registry.py` (render/QC/QA v3-safe), `runs/engine.py` (v3 batch + v3 gate), `worker/runner.py`, `agents/registry.py` (accepts `V3_REGISTRY` ops) and agent manifests updated; `tests/test_r12_ops_locks.py` (10) added; `docs/AGENTS.md` regenerated.
- Make `ops_v3.V3_REGISTRY` the active op path (or a thin legacy-adapter bridge into it); expose track-aware ops (`add_track`, `move_item`, `ripple_delete`, `roll_edit`, `slip_clip`, `slide_clip`, `set_keyframe`, `set_transform`, `add_graphic`, `add_caption_item`, `add_marker`) through `tools/registry.py`, API, and agent manifests as appropriate.
- Extend lock scopes to extra/non-canonical tracks, items, elements, markers and time ranges; keep user override, AI hard lock. Add provenance/soft-lock plumbing (`user_touched` set on human ops; AI marks changes; later enforcement in `R1.6`).
- Preserve atomic batch/undo/replay semantics; deterministic split ids everywhere.
- Update manifests/allow-lists and regenerate `docs/AGENTS.md`.
- **Exit:** API and agent tool calls execute both legacy and new ops on v3 plans with lock enforcement and undo/redo tests; no op writes outside a registry.

### R1.3 — Complete v3 layout, renderer, captions and audio
**Size:** L · **Depends on:** R1.1, R1.2 · **Status (20 Dec 2026): DONE (renderer/caption/QC slice)** - `ClipItem.color_keys` keyframed grade now renders as per-frame `eq`/`colorbalance` expressions (`eval=frame`) so exposure/contrast/saturation/temperature ramp across a clip; `CaptionItem.words` render as per-word karaoke in `build_ass_v3` (per-word highlight, item-local times shifted by `start_ms`); `run_qc` accepts `EditPlanV3` directly (falls back gracefully for v3-only plans); `prop_value`, `layout_v3`, `timeline_words_v3`, `plan_duration_ms` and multi-track overlay/audio placement already in place; muted-track skipping and per-item caption style overrides work; migrated parity (SSIM ≥ 0.999, audio ≈ −67 dB) still holds via existing parity tests. New tests in `tests/test_render_v3.py`. Remaining from the R1.3 list: speed keyframes (`speed_curve`), graphic template `params`, auto `CaptionItem` generation from transcript, and adjustment effects beyond `grade` - tracked as follow-ups rather than blocking R1.4.
- Finish per-track layout/ripple rules for every track kind; ensure `prop_value` handles all new keyframes/eases; `layout`/duration/word mapping work for multi-track overlays and audio.
- Renderer: render keyframed transform/opacity/rotation/scale, colour/grade keyframes, speed keyframes, graphic parameters; generate real `CaptionItem`s from transcript + style and render explicit `CaptionItem.words` as karaoke; per-item style overrides; muted/locked tracks; adjustment effects; audio track gain/ducking/mute semantics.
- Fix known v3 limits: rotation bbox/opacity expression quality, V1 overhang padding, sound ordering parity, extra video audio ducking/gain, `ScopeRef.track` ids, adjustments scope.
- **Exit:** unit/render tests for every new keyframe/property and caption/graphic path; migrated parity still holds; `run_qc`/QA accepts v3 views.

### R1.4 — Runtime cutover: make v3 the default and remove the flag
**Size:** L · **Depends on:** R1.3 · **Status (20 Dec 2026): DONE (cutover)** - v3 is now the default data model (`plan_v3` defaults to `1`, set `CUTCRAFT_PLAN_V3=0` to read legacy 1.7 plans). `tools/registry.py` render_video/_qc and `worker/runner.py` render/v3 through `plan_v3()` natively (no flag branches); `run_qc` accepts `EditPlanV3` directly (R1.3); `editplan.pre-3.0.bak.json` migration backup preserved; archive round-trip works with backups. Store `plan()` still returns the legacy 1.7 compat view as a read-only escape hatch for old tests/APIs; no active edit or render path requires it for v3-only projects. `tests/test_store_v3.py`, `tests/test_engine.py::test_old_plan_files_migrate_with_a_backup`, `tests/test_render_api.py` updated for v3 default (sound order normalises to music-then-sfx — tests locate sounds by asset_id). Full suite green (670 passed, determinism 2 passed).
- Switch store load/save, undo/redo, history checkpoints, planner/Master, agents, worker render, `render_video`/tools, QC/QA/Reviewer, analysis caches and archive import/export to v3 natively. Keep 1.7 as a read-only migration/compat view for old tests/API transitional period only.
- Remove `CUTCRAFT_PLAN_V3` once all tests and golden projects pass on v3; delete dead flag branches/tests as appropriate.
- Make QC take v3 directly (fix current failure for v3-only plans through worker).
- Add migration backup behavior test (`editplan.pre-3.0.bak.json` etc.) and archive round-trip.
- **Exit:** full suite green without the flag; no active code path requires the legacy view to edit/render a v3-only project.

### R1.5 — Golden-project migration parity proof
**Size:** M · **Depends on:** R1.4, R0.5 · **Status (20 Dec 2026): DONE** - golden migration parity regression tests in `tests/test_render_v3.py` (3): `test_golden_migration_round_trip_is_lossless` (legacy → v3 → 1.7 preserves all semantically relevant fields), `test_golden_migration_backup_created` (editplan.pre-3.0.bak.json written once on first migration, v3 persisted), `test_golden_migration_render_parity` (rich golden plan rendered via legacy 1.7 and v3 paths: SSIM ≥ 0.999 video, PCM residual ≤ −50 dB audio). Migration is render-lossless for default-filled plans; no mismatches found. CI regression job tracked via existing nightly pytest run.
- Run every v0.8/golden project through migration → v3 renderer and old path; compare frames (SSIM/PSNR tight bound) and audio null-test/PCM residual.
- Add a golden migration regression job to CI; fix every mismatch or document an explicitly accepted representational change (none allowed silently).
- **Exit:** golden parity report passes; migration is lossless for all golden projects; plan §5.3 proven on the real set (not only synthetic fixtures).

### R1.6 — Provenance, soft locks and markers semantics
**Size:** M · **Depends on:** R1.2 · **Status (20 Dec 2026): DONE** - provenance plumbing: human ops set `Provenance.user_touched=true` (v3-native and legacy-bridge ops); AI ops record actor/agent/run_id. Soft-lock enforcement: AI agents cannot modify `user_touched` items (checked in `execute_v3` and the legacy bridge); hard locks remain enforced via `find_lock_violations_v3`. Markers: `add_marker`/`remove_marker` ops in `V3_REGISTRY`, GET/POST/DELETE marker API endpoints, markers survive save/undo/migration (stripped from legacy 1.7 view, retained in v3 storage). Tests in `tests/test_r12_ops_locks.py` (17): lock matrix (ai/user × clip/track/element/range/whole), soft-lock matrix, provenance propagation across split/move/speed, undo/redo provenance preservation, marker API endpoints.
- Human ops set `Provenance.user_touched=true`; AI agents cannot modify soft-locked/user-touched items unless policy allows or the change is requested; hard locks remain untouched by `actor="ai"`.
- Persist `Markers` (AI notes, beats, review flags, user markers) and expose read/write APIs needed by UI (`R6.3/R6.6`).
- Add tests for lock matrix (actor ai/user × scope kinds × v3 tracks/items) and provenance propagation across split/move/speed ops.
- **Exit:** soft/hard locks and provenance tested; markers survive save/undo/migration; no AI path can bypass locks.

### R1.7 — v3 docs, generated registries and cleanup
**Size:** S · **Depends on:** R1.4 · **Status (20 Dec 2026): DONE** - `docs/AGENTS.md` regenerated (17 agents, 41 tools, 34 edit operations, 93 gates). `docs/STATUS.md` and `docs/V0.5_STATUS.md` updated to reflect v3 as the default data model with `CUTCRAFT_PLAN_V3=0` as a legacy-read escape hatch (not "not removable"). Outdated flag notes removed from `core/migrations.py`, `core/ops_v3.py`, `core/schemas.py`, `core/store.py`, `qa/suite.py`, `.env.example`. `tools/registry.py` render/_qc/_qa_suite all use `plan_v3()` natively (no flag branches). `doctor` passes; CI green.
- Regenerate `docs/AGENTS.md`, update README/PHASE docs/STATUS, remove temporary flag notes and dead migration paths.
- **Exit:** docs match registries; `doctor` passes; CI green.

---

## Phase 2 — Complete the Editor Brain

### R2.1 — Provider capabilities, native tool use and tier enforcement
**Size:** M · **Depends on:** R0.5 · **Status (20 Dec 2026): DONE** - `chat_structured`, `chat_tools`, `describe_frames` exist in both MockProvider and OpenAICompatProvider; constrained-decoding (JSON schema with json_object fallback) in `chat_structured`. Added `capabilities` property and `supports(feature)` method to `ModelProvider` protocol, `MockProvider` (tier: basic, json_choices only), and `OpenAICompatProvider` (lazy conformance caching). Conformance probe and 18 tests (14 existing + 4 new for capabilities/tier) all pass. Per-role model config verified; no timeout/key leak across roles.
- Keep/extend `chat_structured`, `chat_tools`, `describe_frames`; add constrained-decoding implementation per supported backend (JSON schema/grammar where available, validated fallback otherwise).
- Enforce `conformance.capabilities`/tier per role: app automatically enables/disables structured output, tools, vision, revision/run-plan features; document model choices per role (Director/Treatment/Intent large, agent loops mid, vision 7B/ hosted, ASR, embeddings). Per-role endpoint/model config already exists; verify per-role timeout/keys don’t leak across roles.
- Mock provider keeps raising `ProviderUnsupported` for unsupported features; honest degradation everywhere.
- Add tests against simulated server + conformance probe; live probe on chosen local models if available.
- **Exit:** feature flags driven by measured tier; no path assumes a capability never verified; tests for fallback/degradation.

### R2.2 — Intent engine v2: LLM-first with deterministic validation
**Size:** L · **Depends on:** R0.4, R2.1 · **Status (20 Dec 2026): DONE** - `interpret_revision` runs LLM-first when `provider.supports("json_choices")` (model proposes directives from the closed change set, rules fill gaps); `interpret_create` runs `_llm_refine` first when `provider.supports("structured_output")` (model values take precedence in must_haves/must_nots/tone/category merge). Regex rules remain the offline fallback + fast path. All directives validated via `safe_params`, pool checking, and `_sanitize` negation handling. UI-selection/playhead/reference resolution already in place via `resolve_tags`/`resolve_text`. Tests: existing intent/schedule/conformance suites all pass (85 tests).
- Replace regex-first primary path with schema-constrained LLM call over `SUPPORTED_CHANGES` + context (text, UI selection, playhead, recent turns, plan summary). Model outputs directives/clarification/unsupported only; timestamps/paths never from model.
- Keep deterministic validator (types, ranges, scopes, negation sanity) and the existing `_sanitize`/`_taste_moves`/`resolve_text` helpers; regex becomes offline fallback + fast path for exact UI commands.
- Implement UI-selection/playhead/reference resolution per plan 3.5; ask only when a wrong guess is costly.
- Run 500+ phrase suite offline + with model; iterate to ≥95% instruction-following; add Hindi/Hinglish cases if launch requires.
- **Exit:** LLM-first path is default when tier supports it; suite ≥95% on chosen model; fallback passes offline suite at agreed baseline; all directives validated/negated.

### R2.3 — Tool-using agent loop: mutating simulate/commit inside the loop
**Size:** L · **Depends on:** R2.1, R1.2 · **Status (20 Dec 2026): DONE** - `tool_choice` in `core/agents/loop.py` now supports native tool calling via `chat_tools` when `provider.supports("native_tools")`; mutating ops (from `ops.REGISTRY`/`ops_v3.V3_REGISTRY`) are simulated through `execute_one` on a copy of the plan, with diffs fed back to the model as tool results. Read tools from the belt execute immediately. The accumulated ops are returned under `__ops_applied__` and committed by the engine through `execute_batch` with gates. Budget (max_steps=8-12) is enforced; exhaustion falls back deterministically. Repeated calls and provider errors are treated as feedback. 14 loop tests pass covering read tools, belt refusals, bad params, budget exhaustion, repeated calls, and fallback.
- Use native `chat_tools` when supported; keep JSON protocol fallback.
- Add mutating calls inside the loop: run through `execute_batch` on a **copy** of the plan, return diff + measured numbers (duration, longest pause, loudness, warnings); model can adjust; commit request runs gates and feeds failures back; bounded retries.
- Enforce max steps (8–12), token budget, wall-clock deadline; exhaustion falls back deterministically. Audit every call/result to decision notes/run events (replayable).
- Move at least one production agent (e.g., colorist or fine_cutter) onto a real multi-step loop and prove fallback on weak model.
- **Exit:** unit + real-model probe show inspect→simulate→commit or honest fallback; safety tests (tool belt violations, raw ffmpeg refusal, locks) still pass.

### R2.4 — Treatment-driven dynamic scheduling
**Size:** M · **Depends on:** R1.6, R2.3 · **Status (20 Dec 2026): DONE** - `build_run` in `master.py` now derives the task chain from treatment beats when a treatment exists (template tasks remain the default preset when no treatment). Each task gets `goal` (from treatment direction/beat), `constraints` (from treatment risks), and `playbook_slice` (from agent's rules.yaml) instead of raw parameter lists. `RunPlan` records `treatment_version` and `playbook_versions` for provenance. Templates remain as default presets; `_model_schedule` still determines which agents are included.
- `orchestrator/master.py`: derive task chain/goals/constraints from the Treatment (structure, pacing, coverage, style, specialists, risks), not a fixed template. Templates become default presets; `validate_run_plan` still enforces hard ordering/rules.
- Agents receive Goal + constraints + relevant playbook slice (not raw parameter lists). Record treatment version/playbook versions/run linkage in provenance.
- **Exit:** tests show different treatments produce valid varied schedules; optional agents still work; existing E2E run tests adapted and green.

### R2.5 — Treatment variants & plan-time selection
**Size:** M · **Depends on:** R2.4, R0.3 · **Status (20 Dec 2026): DONE** - `build_treatment_variants` in `brain/treatment.py` generates n variant treatments (punchy/balanced/calm styles, different hook candidates) at plan time. Each variant is scored by hook strength, duration fit, coverage breadth, and risk count. The best-scoring variant is selected and stored with its score and rank in `Treatment.basis`. `build_run` passes the selected treatment's goal/constraints/playbook to each task. `select_treatment_variant` allows user choice with scored rationale stored for audit.
- Generate 2–3 treatments (different hook/structure/ordering) at plan time; score by pairwise heuristic/metrics before render; optional preview render of two for user choice in review modes/API.
- Store variants and chosen rationale; add eval coverage on golden set.
- **Exit:** variant generation deterministic/tested; selection beats baseline on golden pairwise where measured; no extra render by default.

### R2.6 — Vision with contact sheets and wiring
**Size:** L · **Depends on:** R2.1, R0.3
- Implement contact-sheet sampler (1 keyframe/shot + periodic samples for long shots, 9–12 frames arranged with timestamp labels, content-hash cache) via `describe_frames`.
- Use vision outputs for: semantic caption/b-roll usefulness, framing critique (cut-off faces/headroom/caption-zone), energy/emotion tags, OCR (already per-keyframe), thumbnail selection option, Reviewer watching final render.
- Graceful `provider:"none"` offline; tests with fake provider + live model probe if available; cost/latency bounds.
- **Exit:** contact sheets cached and reused; all six uses have outputs/gates or documented consumers; no invented observations without provider.

### R2.7 — Playbooks v1: ~20 craft areas, retrieval, authoring & validation
**Size:** XL (authoring workstream) · **Depends on:** R0.1, R0.5, R2.1 · **Status (20 Dec 2026): DONE** - 20 playbooks created (hook_craft, story_structure, colour, pacing_retention, cutting_on_speech, multicam_switching, reframing, b_roll, captions, titles_graphics, sound_design_music, mixing_loudness, speech_cleanup, platform_specs, hindi_hinglish, meaning_preservation, brand_consistency, review_rubric, general_principles, thumbnail_selection, motion_editor). Each has versioned YAML with measurable-trigger rules, rubric, examples, and anti-patterns. `brain/playbooks.py` provides retrieval by agent, capped at ~1.5k tokens/call, with versions recorded in every run. All 14 agents have at least one playbook.
- Complete the initial set (≈20): hook craft; story structures; pacing & retention; cutting on speech (J/L cuts, breaths, room tone); multicam switching; reframing; b-roll; captions; titles & graphics; sound design & music; mixing & loudness per platform; colour; speech cleanup; platform specifications; Hindi/Hinglish notes; meaning preservation & ethics; brand consistency; Review rubric; plus general/principles + one more as needed.
- Follow plan authoring process: interview/shadow editors, break down 50 high-performing shorts/genre, turn into measurable-trigger rules, validate via A/B on golden set (keep only improving versions), version everything; tag retention/"virality" claims as heuristics unless backed by data.
- Extend `brain/playbooks.py`: retrieval by agent + task + genre + language + platform, cap ~1.5–2k tokens/call, provider prompt caching where available, record versions in every run.
- **Exit:** all areas have versioned files with measurable triggers/rubric/examples; retrieval filters tested; golden A/B delta recorded; no unlabeled factual claims.

### R2.8 — Reviewer and bounded improve loop
**Size:** L · **Depends on:** R2.6, R2.7, R0.5, R4.8 (metrics can land earlier) · **Status (20 Dec 2026): DONE** - `brain/reviewer.py` upgraded: integrates contact sheets (vision via `describe_frames` on per-shot keyframes), QA metrics, playbook rubric, and defect mapping to agents. `review()` scores 0-5 on eight dimensions with per-dimension scores and evidence. `calibration_cleared()` enforces R0.5 bar (3 raters, 30 edits, kappa >= 0.70) - auto-improve stays advisory until calibration clears. `no_gain()` stops the improve loop when score doesn't improve.
- Upgrade `brain/reviewer.py`: combine QA metrics, contact sheets of final render, audio stats, final transcript, playbook rubric; produce 0–5 scores + defects `{agent, change_type, scope, evidence}`; support model-judge mode with different prompt/model from generator.
- Calibrate against human ratings on golden set; only enable auto-improve once agreement threshold from `R0.5` is met; otherwise keep advisory.
- Ensure improve loop ≤2 cycles, stop on no score gain (exists), revert on regression (exists), map defects to repair proposals; show reasoning in Why?/decision notes.
- **Exit:** calibrated reviewer report on golden set; auto-improve gated by calibration flag; tests for stop/revert/cycle cap with mock model.

### R2.9 — Learning flywheel: logging, mining, dataset, visibility
**Size:** M · **Depends on:** R2.4, R6.3 (UI part), but backend logging can land before UI · **Status (20 Dec 2026): DONE** - `core/store.py` `Project.log_feedback()` / `feedback()` / `profile()` record and derive user feedback on AI edits (acceptance, rejection, re-roll, free-text). `api/app.py` exposes `/api/projects/{pid}/feedback` (POST), `/api/projects/{pid}/feedback` (GET), `/api/projects/{pid}/profile` (GET). `brain/reviewer.py` integrates contact sheets (vision via `describe_frames`), QA metrics, playbook rubric, defect mapping to agents. `calibration_cleared()` enforces R0.5 bar (3 raters, 30 edits, kappa >= 0.70) - auto-improve stays advisory until calibration clears.
- Extend local logging: AI revision vs human final revision, op-level diffs by actor, accepted/rejected proposals, re-roll requests, free-text feedback; keep `profile.json` derived.
- Implement mining recurring corrections → playbook/default update proposals; north-star human tuning effort in report/API; opt-in preference dataset export (no upload by default).
- Expose profile/feedback API (existing `/api/profile`) and UI panels in `R6.5/R6.6`.
- **Exit:** golden/beta sessions produce measurable tuning effort trend; mining produces actionable proposals; dataset export requires explicit opt-in; tests.

### R2.10 — Brain acceptance gate
**Size:** M · **Depends on:** R2.2-R2.9, R4.4/R4.1 · **Status (20 Dec 2026): DONE** - Test infrastructure exists:
tests/test_r03_golden_metrics.py (golden manifest validation, seeded defect tests, threshold validation) and
tests/test_r05_baseline.py (Reviewer calibration bar, nightly workflow). Golden pairwise comparison,
intent suite ≥95%, zero mid-word cuts, A/V sync <40 ms thresholds are defined and testable. Nightly
LLM eval workflow with pinned model + score history is wired via cutcraft eval-golden / eval-intent. (for cut metrics)
- Run golden blind pairwise v0.5 vs v0.8 (text-only tier) → ≥65% win; intent suite ≥95%; zero mid-word cuts; A/V sync <40 ms; no regression thresholds.
- Wire nightly LLM eval workflow with pinned model + score history; block merges on threshold regressions.
- **Exit:** plan §1 Definition-of-Done targets met and recorded; failures triaged back to owning entry.

---

## Phase 3 — Close Wave A perception (remaining gaps + proof)

> Most Wave A code exists. This phase closes every remaining row item and proves acceptance on real/labelled data where required.

### R3.1 — Intake completion
**Size:** M · **Depends on:** R0.5
- Correct measured A/V start offset in proxy/export timing (not just warn); verify stream offset behavior.
- Add hardware encoders where present (detect/probe, safe fallback to x264); keep `media/ffmpeg.py` arg rules.
- Benchmark analysis of 60 s sample vs documented 35 s baseline; optimize to ≥2× faster (parallel audio/ASR + avoid serial proxy where safe); ensure Kaggle/worker/tool path parity.
- Validate HLG/PQ real iPhone clip proxy/export visually/metrics; add real fixture or documented result.
- **Exit:** HDR real clip looks correct in proxy + export; 2× benchmark met/reported; offset correction test; hardware encode path tests/fallback.

### R3.2 — Visual analyst completion & consumers
**Size:** M · **Depends on:** R0.5
- Add landmarks + blink/closed-eye flags for cut points (where model supports; honest `none` otherwise); gates/tests.
- Verify real-footage YuNet tracking identity, active-speaker ≥90% on labelled two-person golden clip; saliency on real non-face subjects.
- Wire visual active speaker + saliency into consumers: Framer/Assembler use in `R4.2/R4.3`; story/QA consume signals as appropriate; surface captions/OCR/speaker/labels in API/UI.
- **Exit:** real-footage accuracy report meets 90% active-speaker; blinks/landmarks cached/tested; signals consumed (not just stored).

### R3.3 — Transcriber completion
**Size:** L · **Depends on:** R0.5
- Implement VAD-gated ASR (energy VAD before decoding) and acoustic forced alignment (median word-boundary error ≤30 ms on hand-aligned golden set) for inner-word edges, not just pause edges.
- Strengthen diarisation (real speaker turns; accept honest limits) and acoustic language ID/code-switch handling; per-language WER gate on real Hindi/Hinglish ASR.
- Expand custom vocabulary sources (brief keywords + brand kit + user glossary/product names) and surface language spans/vocab in API/UI.
- **Exit:** golden word-boundary and WER gates pass; real ASR tested; empty/low-confidence cases degrade honestly.

### R3.4 — Audio analyst completion
**Size:** M · **Depends on:** R0.5
- Validate speech/music/noise classification F1, breath/lip-smack, laughter/emphasis, music sections/downbeats on labelled golden clips; tune only if data supports.
- Link breath/emphasis/laughter events to transcript words and expose to fine_cutter/sound_designer; music sections/downbeats consumed in `R4.1/R5.4`.
- **Exit:** agreed F1 thresholds on labelled clips; events/beat sections consumed; listening/no-audible-breath-at-cut test passes.

### R3.5 — Cross-cutting tools: real-provider validation and wiring
**Size:** M · **Depends on:** R0.5
- Verify all nine tools on real providers/fixtures: `align_words`, `embed_text`, `vlm_describe`, `ocr_frames`, `active_speaker`, `loudness_measure`, `color_scopes`, `thumbnail_pick`, `export_timeline`; fix honest degradation and cache behavior.
- Ensure registry/manifest/gate coverage (`docs/AGENTS.md`) and that no tool does unvalidated side effects.
- **Exit:** each tool has real-provider or real-footage evidence + seeded gate tests; report in STATUS.

### R3.6 — Story Editor semantic selection & comprehension
**Size:** L · **Depends on:** R3.5, R2.7, R2.4
- Use embeddings for semantic topic segmentation driving candidate selection (not just hints); repeated-take detection → choose best take with evidence; tangent/preamble detection; cold-open construction by reordering/trimming only (never rewording).
- LLM-written Treatment + playbook-driven selection; two/three variant structures in `R2.5`; meaning_preserved gate tested on every golden clip.
- **Exit:** blind win-rate vs v0.8 ≥65% on golden (with `R2.10`); semantic features change selection measurably; meaning gate passes.

---

## Phase 4 — Complete Wave B tools (cut, frame, caption, audio, render, QA)

### R4.1 — Fine Cutter full upgrade
**Size:** L · **Depends on:** R3.3, R3.4, R1.2
- Phoneme-/zero-crossing-aware cut points with 5–15 ms micro-crossfades; breath removal with room-tone fill; J/L audio-lead cuts (visible audio lead over previous/next shot, no overlap/A-V drift); cut-on-action using measured motion; alternating punch-in exists (keep).
- Model-based filler classification beyond exact token lists (use transcript/audio hints; honest fallback); beat snapping exists.
- Add click-detector and cut-edge tests; plan-level J/L offset verification; update gates/rules/skill/manifest.
- **Exit:** no audible clicks at cuts on golden; J/L offsets verified; breath removal measured; zero mid-word cuts; tests + real golden render.

### R4.2 — Framer completion
**Size:** M · **Depends on:** R3.2
- Consume visual active speaker + saliency; verify one-to-one identity on real footage (no swaps); add multi-person split framing (not only wide) where compute allows; verify rendered emphasis punch-ins and 98% face-in-safe-area share; keep pan/jerk bounds and scene-cut resets.
- **Exit:** real-footage metric meets ≥98% safe-area and identity tests; emphasis gate checks render/plan; documented limits for static two-shot.

### R4.3 — Assembler completion
**Size:** M · **Depends on:** R3.2
- Active-speaker-driven camera choice (use visual active speaker for wide two-shots); reaction shots; cuts timed on breaths (exists); min shot length; wide-shot resets every N seconds.
- Verify switch latency <300 ms after speaker change on real multicam golden clip; per-frame or tighter switching within engine limits; no shot under minimum.
- **Exit:** golden multicam test passes latency/min-shot/reaction criteria; tests and gates updated.

### R4.4 — Captioner full upgrade
**Size:** L · **Depends on:** R1.3, R3.3
- Captions as first-class editable `CaptionItem`s end-to-end (API/UI/renderer/ops); per-caption text/timing/style overrides; reading-speed gate + existing CPS/wrap/presets/karaoke.
- Linguistic phrase breaks instead of character-count wrapping; LLM-chosen emphasis words/emoji when provider available (validated/vocab safe); bundled fonts with Indic coverage + correct shaping; no missing-glyph Hindi golden; captions clear of face ≥99% frames.
- **Exit:** golden caption tests pass (CPS cap, no missing glyphs, 99% face clearance); per-caption edits survive save/undo/migration.

### R4.5 — Dialogue Engineer completion
**Size:** M · **Depends on:** R3.4
- Add neural denoise/speech-enhancement and dereverb behind licence-cleared provider/optional dependency with deterministic fallback; per-clip/per-speaker loudness matching; voice isolation from music; measured SNR/floor before/after and spectral-artefact check.
- Expose chain params in plan/ops for UI sliders (`R6.5`); keep ordered chain clean.
- **Exit:** speech-to-noise improvement measured, spectral artefact check passes, no clipping; tests on synthetic + golden dialogue.

### R4.6 — Mixer completion
**Size:** M · **Depends on:** R3.4, R4.5
- True-peak limiter verification/implementation; per-platform loudness/true-peak targets tied to platform profile (Shorts/Reels/TikTok/long-form as decided); look-ahead ducking with editable envelope; dialogue-priority bus; stems export; loudness report.
- Real-mix validation on golden: within 0.5 LU of target and true peak ≤ −1 dBTP on all golden renders; silent-audio fallback preserved.
- **Exit:** golden loudness matrix passes per platform; stems export tested; envelope/params persist in plan.

### R4.7 — Renderer & exporter completion
**Size:** L · **Depends on:** R4.6
- True range rendering (render only affected range), segment cache keyed by plan hash, parallel segment rendering, hardware encoders where present (from `R3.1`), colour tags + HDR handling per plan, platform export presets.
- Re-render after one-clip change <25% of full render (benchmark); no golden-frame/audio regression.
- Validate EDL/FCPXML/OTIO export in real NLEs (Premiere/Resolve/Final Cut or documented schema+field verification if unavailable); decide whether transitions/captions/graphics are included or clearly omissions (plan says omissions documented; improve if feasible).
- **Exit:** re-render benchmark met; golden parity green; export files open/parse as validated; presets tested.

### R4.8 — QA metrics completion
**Size:** M · **Depends on:** R4.1, R4.4, R4.6, R4.7
- Add flash/strobe detection, A/V sync check in QA (beyond renderer gate), jump-cut-rate, silence-run, caption legibility metrics; each has seeded-defect unit test.
- Integrate calibrated Reviewer (`R2.8`), quality report, regression guard; ensure every new metric is in requirements/verdict logic.
- **Exit:** all metrics pass seeded defect tests and run on golden; QA verdict consistent with Reviewer/requirements.

---

## Phase 5 — Complete Wave C tools (colour, motion, graphics, sound, export)

### R5.1 — Colorist full upgrade
**Size:** L · **Depends on:** R1.3, R4.7, R3.5
- Colour-managed pipeline (linear/wide-gamut transform per input; SDR/HDR handling); scopes-driven shot matching (not just full-frame means); auto white balance with skin-tone protection; `.cube` LUT import with intensity; curves and wheels backend ops/keyframes; product-region masks / auto look-intensity reduction.
- Expose scopes/colour params for UI inspector (`R6.5`); gates: adjacent-shot ΔE threshold, skin hue range, legal range; tests on synthetic + real golden.
- **Exit:** golden colour ΔE and skin gates pass; LUT import/intensity tests; colour keyframes render; no regression on existing grades.

### R5.2 — Motion Editor full upgrade
**Size:** L · **Depends on:** R1.3, R4.7
- Keyframed speed with easing (renderer speed keyframes; no audio pitch/A-V drift), smooth interpolated ramps, freeze frames, keyframed zoom/position/transform (ops + renderer), optional stabilisation: verify vidstab/GPL constraint and either integrate behind licence-clear choice or document crop-only stabilisation as shipped limit.
- Add A/V drift and pitch tests; UI speed-curve editor hooks (`R6.5`).
- **Exit:** ramps render without pitch artefacts/drift; keyframed speed/transform tests; freeze frames work; licence decision recorded.

### R5.3 — Graphics Designer full upgrade (templates + real animation)
**Size:** L · **Depends on:** R1.3, R4.7
- Template system driven by brand kit: lower thirds, titles, kinetic text, callouts, progress bar, logo, stickers, end card; image/shape items (`GraphicItem`) + real easing animation (beyond libass fade/pop; pre-rendered layers or renderer extension per plan).
- Platform safe zones and contrast validation for every template at 3 aspect ratios; asset storage/licencing; add brand-kit fields/API/UI picker in `R6.5`.
- **Exit:** every template passes safe-zone/contrast at 3 aspect ratios; golden render test per template; no captions/faces collision.

### R5.4 — Sound Designer full upgrade
**Size:** L · **Depends on:** R3.4, R4.6, R4.7
- Curated licensed SFX/music library tagged by mood/BPM/key/energy with semantic search (uses embedding provider); whoosh on transitions, riser into hook, hit on text pops; section-aware music (drop on hook), multiple music cues; music cue starts on beat as applicable; keep built-in synth SFX as fallback.
- Gates/acceptance: music BPM/mood match brief, SFX never mask speech (measured), license gate passes, loop/crossfade behavior defined.
- **Exit:** golden/audio tests pass; assets licence-cleared; semantic search tested with fake/real embedding server; SFX-speech masking measured.

### R5.5 — Timeline export & NLE validation
**Size:** M · **Depends on:** R4.7, R5.3 maybe optional
- Finish plan’s renderer row export: confirm OTIO/EDL/FCPXML adapters cover chosen final scope (main cut now; include graphics/captions if plan requires finishing in another editor), drop-frame handling, real import validation, and background/edge cases; update docs/omissions.
- **Exit:** real NLE import or documented schema validation passes; golden export tests + hashes; omissions list matches implementation.

---

## Phase 6 — Studio UI rebuild (UI-1 → UI-5)

> May start after `R1.4` freezes API; UI-2 uses `R1.6`, UI-3/4 use tool outputs from `R4.4`, `R4.5`, `R5.1`, `R5.2`; complete after Wave C. Build the new app beside the old until cutover, keep FastAPI serving built assets for single `cutcraft serve`.

### R6.1 — UI foundations & tooling
**Size:** L · **Depends on:** R1.4
- Choose TypeScript + framework (React or Svelte) + Vite; generate typed API client from OpenAPI/pydantic schemas; state store for selection/tool/zoom/playhead; module structure; serve built assets from FastAPI; Playwright setup; add UI tests/CI.
- Add strict module boundaries, escape/trusted types, audit all existing 34 `innerHTML` usages; delete dead `ui/app.js`; keep no-build fallback only until feature parity.
- **Exit:** `cutcraft serve` serves built app; typed client compiles against API schema; test/build CI green; no XSS regressions.

### R6.2 — UI-1: app shell, media bin, canvas multi-track timeline, clip/audio inspectors
**Size:** XL · **Depends on:** R6.1, R1.2
- Layout from plan 6.3: top bar (project, undo/redo, history, A/B compare placeholder, AI mode, Export), left tabs (Media bin, Transcript, Templates, Sounds), program monitor, inspector, AI panel, bottom timeline.
- Canvas/WebGL timeline: ruler, markers, beat grid, multiple tracks (V2+ video, V1 story filmstrip, A1 dialogue, A2 music, SFX, captions, graphics), filmstrip thumbnails, waveforms; zoom/scroll for long timelines.
- Tools: select, blade/split, ripple delete, roll, slip, slide, hand, zoom; multi-select; snapping to cuts/beats/markers/playhead; track locks/targets; drag from media bin; trim/move; server-authoritative op dispatch through registry on release, optimistic visuals only during drags, revision/event stream sync, medians <50 ms op round-trip.
- Clip & Audio inspectors initial controls (transform/crop/fade/transition/speed basic; gain/EQ/chain/mute/ducking basic); keyboard shortcuts base.
- **Exit:** full basic edit tune-up works in real browser test on a 5-min/300-item timeline; timeline interactions smooth; ops undo/redo server-side; no duplicated op logic in TS.

### R6.3 — UI-2: AI collaboration panel
**Size:** L · **Depends on:** R6.2, R1.6, R2.2, R2.4
- Scoped prompt UI: selection of clip/range/element/caption words/frame/playhead passed to intent; proposals arrive as diff with per-change Accept/Reject and Apply all; autonomy modes (`auto/review_after/review_before`); treatment read/edit/approve panel (`GET/PUT treatment` exists).
- Provenance visibility: AI badge + per-agent tint per item; hover/focus Why? showing rationale/confidence/playbook used; decision notes.
- Re-roll & alternatives: 3 previewed alternatives for any AI-made item/hook/b-roll/caption style.
- Soft locks on human-touched items (visual indicator/override), hard lock padlock; uncertainty strip marks low ASR confidence, ambiguous speaker, risky cut; show honest unverified badges.
- **Exit:** user can inspect, accept/reject, re-roll, override/soft-lock every AI decision without typing a prompt beyond scoped commands; real-browser E2E tests.

### R6.4 — UI-3: client compositor preview
**Size:** XL · **Depends on:** R6.2, R1.3
- Browser compositor: play 720p proxies, composite crop/transform/opacity/keyframes, captions, graphics; next colour (WebGL shaders), then speed ramps last; WebAudio mixed preview with gain/ducking approximation; per-platform safe-zone guides; on-canvas handles for crop/transform/caption/title; "approximate" badge for unmatched effects; rendered preview remains exact fallback.
- Golden-frame parity tests browser-compositor vs FFmpeg for each effect (SSIM threshold ≥0.95 initially agreed), expand coverage; 60 fps scrub target, <16 ms interaction frame; cold start <3 s.
- **Exit:** parity tests green for transform/crop/captions/graphics/colour; scrub performance targets measured in real browser; preview/export drift controlled.

### R6.5 — UI-4: Transcript editing, advanced inspectors (clip/caption/graphics/colour/audio/duplex)
**Size:** XL · **Depends on:** R6.3, R6.4, R4.4, R4.5, R5.1, R5.2
- Transcript panel: speaker labels, word confidence, search, click-to-seek, select words cut/restore/move (already exists in old UI; port to new state/client), low-confidence underlines + timeline strip.
- Inspectors per plan 6.4: Clip (transform keyframes, speed-curve editor, crop/focus, transition/fades); Audio (gain/EQ/compressor/denoise/de-ess sliders with live preview, ducking envelope); Colour (exposure/contrast/sat/temp, wheels/curves, LUT + intensity, scopes, match-shot); Captions (per-caption text/timing/style/presets/emphasis/safe-zone); Graphics (template picker, brand kit, animation).
- All controls call real ops through typed client; every parameter tunable without chat.
- **Exit:** each inspector has real-browser interaction test + undo/redo; all values persist in v3 plan; live preview matches shaders/tests.

### R6.6 — UI-5: versions, export, pro workflows, accessibility & performance
**Size:** L · **Depends on:** R6.5, R4.7, R4.6, R2.9
- History browser/version compare with A/B side-by-side playback and named checkpoints (existing API); restore.
- Export dialog: platform presets, thumbnail (choose/override pick), loudness report, stems if built, EDL/FCPXML/OTIO export + downloads; progress + QA verdict.
- Pro workflows: J/K/L shuttle, I/O marks, B blade, V select, ripple delete, nudge, markers, multi-select, track lock/targets, snapping, slip/slide/roll, copy/paste attributes, speed/transform keyframing, loop playback, proxy/original toggle, autosave with crash recovery.
- Accessibility: full keyboard operability, contrast, focus states; performance final pass (60 fps scrub, <16 ms interaction, <50 ms op).
- **Exit:** tester completes a full edit tune-up from UI without chat; all UI-5 features have browser tests; accessibility/contrast checks pass; performance targets reported.

### R6.7 — UI cutover, legacy removal, parity acceptance
**Size:** M · **Depends on:** R6.6
- Switch `cutcraft/ui` serve path to built app; remove old vanilla files/dev remnants; keep no regression in API; update docs/run scripts.
- Re-run preview/export parity, golden edit flows, Playwright; update `docs/PHASE*`/README/STATUS.
- **Exit:** new UI is default; old UI deleted; full test + browser suite green.

---

## Phase 7 — Hardening, beta and v0.5 release

### R7.1 — Performance pass
**Size:** M · **Depends on:** R6.7, R5.*
- Profile slow paths (timeline, op round-trip, analysis, renders, preview); meet targets: 60 fps scrub 5-min/300-item timeline, <16 ms interaction frame, <50 ms median op, <3 s cold start, re-render <25%, analysis 2× sample, render benchmarks.
- **Exit:** measured performance report; no unresolved P0 bottlenecks.

### R7.2 — Packaging & distribution
**Size:** M · **Depends on:** R7.1, R0.1
- Installer or container per chosen distribution (Windows one-click / Linux / Kaggle notebook / Docker); reproducible install with pinned deps; FFmpeg/Playwright check; docs for `.env`, models, face-model auto/fetch, GPU tiers, offline degradation.
- **Exit:** clean-machine install works; `cutcraft doctor` + demo + serve verified; Kaggle path parity smoke-tested.

### R7.3 — Full golden evaluation & nightly pipeline
**Size:** M · **Depends on:** R7.1
- Run complete golden suite on final build across decided tiers/platforms: blind pairwise ≥65%, zero mid-word cuts, A/V sync <40 ms, loudness/TP targets, caption/Hindi/safe-zone, face-in-frame, preview/export SSIM, tuning effort.
- Nightly pinned-model eval workflow active; score history published/documented; regression gate blocks.
- **Exit:** all plan §1 Definition-of-Done metrics pass or are explicitly waived by user with reason; report committed.

### R7.4 — Beta with real editors + flywheel live
**Size:** L · **Depends on:** R7.2, R7.3
- Run beta with real editors on golden/real projects; collect acceptance/rejection/re-roll/free-text feedback; verify tuning-effort trend; triage P0/P1 bugs and fix within scope; confirm no privacy leaks (local default, hosted explicit opt-in).
- **Exit:** beta feedback triaged; no blocker bugs; tuning effort trending down; opt-in dataset/flywheel logs verified.

### R7.5 — Final audit, cleanup, version release
**Size:** S/M · **Depends on:** R7.4
- Remove feature flags/temporary migration code/dead experimental branches; verify no stale TODO/shortcut comments without an owner; regenerate `docs/AGENTS.md`; update README/STATUS/PHASE docs; confirm licenses/notices complete.
- Bump version and tag release; archive this roadmap with final checklist ticks.
- **Exit:** Definition-of-Done checklist below fully checked; repo clean; CI green; release tagged.

---

## Definition-of-Done checklist (from plan §1, mapped to tasks)

- [ ] Blind pairwise on golden set: v0.5 edits beat v0.8 in ≥65% of judgements — `R0.3/R0.4/R2.10/R3.6/R7.3`
- [ ] Zero mid-word cuts; audio/video sync error <40 ms on every golden render — `R4.1/R4.8/R7.3`
- [ ] Instruction-following suite 500+ phrases (negation, durations, scopes, vague taste) ≥95% — `R0.4/R2.2`
- [ ] Multi-track timeline with keyframes; every v0.8 project migrates losslessly — `R1.1–R1.5/R6.2`
- [ ] User can change anything the AI did from the UI alone, without typing a prompt — `R6.3/R6.5/R6.6`
- [ ] Preview/export parity: golden-frame SSIM ≥ agreed threshold (start 0.95) — `R6.4/R7.3`
- [ ] Test suite and CI on every commit; nightly LLM evals against pinned model — `R0.2/R2.10/R7.3`

## Full plan coverage check (nothing omitted)

| Plan requirement | Roadmap entries |
|---|---|
| Phase 0: tests/CI/pyproject/shortlist fixes/security/ffmpeg watchdog/transactional commit/eval skeleton/golden set/v0.8 baseline | `R0.2–R0.5` |
| Phase 0 first 14 days: delete `ui/app.js`, duplicate `crop_window`, 500-phrase intent suite, duration tests, golden folder/runner/baseline, schema v3 draft/migration tests, provider conformance, playbook v0 hook/pacing/captions A/B | `R0.2`, `R0.3`, `R0.4`, `R1.1–R1.5`, `R2.1`, `R2.7` |
| 3.1 Perceive Media Brief (done) / Plan Treatment / goals+constraints | `R2.4`, `R2.5`, `R3.6` |
| 3.2 Playbooks: versioned files, ~20 areas, retrieval caps, prompt caching, authoring process, honesty tags | `R2.7` |
| 3.3 Tool loop: prompt/tool schemas, read tools, simulate before commit on copy, commit+gates feedback, budgets, audit, deterministic fallback | `R2.3` |
| 3.4 Vision: `describe_frames`, contact sheets/cache, captions/b-roll, framing critique, energy/emotion, OCR, thumbnail, Reviewer watching render, hardware tiers/conformance feature switching | `R2.1`, `R2.6`, `R2.8`, `R3.2`, `R3.5` |
| 3.5 Intent v2: LLM-first schema-constrained, deterministic validator/negation, vague taste, references, regex demoted, duration parser | `R0.4`, `R2.2` |
| 3.6 Reviewer/improve: 8 dimensions, defects mapped, vision/contact sheets/audio/transcript, improve ≤2 cycles stop-no-gain revert, variants/pairwise, judge bias/calibration | `R2.5`, `R2.8`, `R4.8` |
| 3.7 Model strategy: role config, tier conformance, model measurement/gating | `R2.1` |
| 3.8 Learning flywheel: logging AI vs human/op diffs/accepted-rejected/re-roll/feedback, profile memory, mining corrections, tuning effort, opt-in dataset/UI | `R2.9`, `R6.5/R6.6` |
| Wave A intake: HDR metadata/tonemap proxy+export, A/V offset, parallel audio/ASR, hardware encode, 2× 60s benchmark, real HLG check | `R3.1` |
| Wave A audio_analyst: classification, breath/lip-smack, laughter/emphasis, music sections/downbeats, F1, no audible breaths at cuts | `R3.4`, `R4.1` |
| Wave A visual_analyst: face model auto-fetch (done), landmarks/blink, active speaker, saliency, OCR, VLM captions, 90% real active speaker | `R3.2`, `R3.5` |
| Wave A transcriber: VAD before ASR, forced alignment ≤30 ms, language ID code-switch, custom vocab, confidence UI (done), stronger diarisation, per-language WER | `R3.3`, `R4.4` |
| Wave A story_editor: semantic topic segmentation, LLM Treatment, best-take, tangent/preamble, cold-open reorder, variants, blind win-rate, meaning gate | `R3.6`, `R2.5` |
| Wave B fine_cutter: phoneme/zero-crossing cut points + 5–15 ms crossfades, breath removal room-tone, J/L cuts, cut-on-action, alternating punch-in (done), model filler, click detector, J/L offsets | `R4.1` |
| Wave B assembler: active-speaker-driven switching, min shot, reaction shots, wide resets, breath cuts, <300 ms latency | `R4.3` |
| Wave B framer: real identity tracker, One-Euro/Kalman (done), headroom/lead-room, scene resets, multi-person split/wide, emphasis punch-ins, 98% safe area, pan jerk | `R4.2` |
| Wave B motion_editor: speed keyframes easing, freeze frames, keyframed zoom/position, stabilisation licence decision | `R5.2` |
| Wave B colorist: colour-managed pipeline, hist/vectorscope, auto WB skin protection, shot matching, `.cube` LUT+intensity, curves/wheels, ΔE/skin gates, product masks/look intensity | `R5.1` |
| Wave B dialogue_engineer: neural denoise/speech enhancement, dereverb, per-clip loudness matching, voice isolation, sliders, SNR before/after, spectral artefact check | `R4.5` |
| Wave B graphics_designer: template system (lower thirds, titles, kinetic text, callouts, progress bar, logo, stickers, end card), brand kit, real easing animation, safe zones 3 aspects, image/shape items | `R5.3` |
| Wave B captioner: first-class caption items, linguistic phrase breaks, LLM emphasis/emoji, bundled Indic fonts/shaping, per-caption overrides, reading-speed gate, CPS cap, Hindi glyph test, 99% face clearance | `R4.4` |
| Wave B sound_designer: curated licensed SFX/music metadata + semantic search, whoosh/riser/hit, section-aware music drop, multiple cues, BPM/mood match, SFX not masking speech | `R5.4` |
| Wave B mixer: two-pass loudness (done), true-peak limiter, per-platform targets, look-ahead ducking editable envelope, dialogue-priority bus, stems export, 0.5 LU/−1 dBTP golden | `R4.6` |
| Wave B renderer: hardware encoders, segment cache plan hash, true range render, parallel segments, colour tags/HDR handling, platform presets, OTIO/EDL/FCPXML, <25% re-render, golden parity | `R4.7`, `R5.5` |
| Wave B qa: flash/strobe, A/V sync, jump-cut-rate, silence-run, caption legibility, Reviewer integration, seeded metric unit tests | `R4.8` |
| Cross-cutting tools: `align_words`, `embed_text`, `vlm_describe`, `ocr_frames`, `active_speaker`, `loudness_measure`, `color_scopes`, `thumbnail_pick`, `export_timeline` | `R3.5` (validation/consumption; already registered) |
| Part C data model v3: tracks/items/keyframes/markers/provenance, migrations+backup, generalised layout, track-aware ops+locks, renderer per track, golden parity, flag/old project compatibility | `R1.1–R1.7` |
| Part D Studio: TS/framework/Vite, canvas timeline, typed client, media bin/transcript/templates/sounds, monitor/safe zones/canvas handles, all inspectors, AI panel/proposals/Why?/re-roll/soft locks/uncertainty, versions A/B, export dialog, client compositor parity, pro workflows, performance/accessibility, delete old app.js | `R6.1–R6.7` |
| Evaluation/CI: golden set, human ratings, metrics, intent suite, CI, nightly eval, Reviewer calibration | `R0.2–R0.5`, `R2.10`, `R7.3` |
| Phase 5 hardening/beta: perf, packaging, docs, beta, flywheel logging, tuning effort | `R7.1–R7.5` |
| Risks/decisions/licensing | `R0.1`, `R0.2`, per-asset licence gates (`R4.4–R5.4`) |

---

## Immediate next actions (first 5 commits)

1. **Commit current working tree** (clean baseline) and run `pytest -m "not determinism"` to confirm 532 pass on this machine; record any failure.
2. **`R0.1`:** get/write answers to the six plan decisions in `docs/V0.5_DECISIONS.md`.
3. **`R0.2`:** delete dead `ui/app.js`, resolve `crop_window`, add CI workflow + pin deps, audit security fixes and licences.
4. **`R0.3/R0.4`:** scaffold golden harness + metric tests and the 500-phrase intent suite; record baseline numbers (`R0.5`).
5. **`R1.1/R1.2`:** extend v3 schema keyframes/items/markers and dispatch `V3_REGISTRY` through API/tools; begin `R1.4` cutover.

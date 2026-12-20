# Status (v0.5 milestone on code 0.8.0 - Editor Brain, slices 1-7: Intent v2, Media Brief, Edit Treatment, Playbooks, Reviewer, Tool loop, Style memory; Phase 1 data model v3: schema/migration, placement, ops, renderer, runtime flag; Phase 3 Wave A: intake HDR tone-map + A/V offset, parallel audio/ASR with proxy, transcriber energy-VAD word-edge alignment, custom vocabulary, code-switch language ID + per-language WER and transcript confidence UI + timeline confidence strip, transcript text-based cut/restore/move + real-browser transcript UI test, audio_analyst speech/music/noise classification, breath/lip-smack and laughter/emphasis candidates, music meter/downbeats and level sections, cross-cutting EBU R128 loudness measurement, cross-cutting colour scopes (luma histogram + vectorscope), cross-cutting text embeddings for story hints, cross-cutting cover-frame selection (`thumbnail_pick`), cross-cutting timeline interchange export (`export_timeline`), visual_analyst YuNet face-model auto-fetch with pinned checksum, Wave B mixer/renderer two-pass loudness mastering + true-peak limiter, Wave B assembler intra-clip switching on speaker turns with min-shot, wide-shot resets and breath-snapped cuts, Wave B fine_cutter alternating punch-in to hide jump cuts, visual_analyst per-shot vision-model keyframe captions, on-screen text OCR, spectral-residual saliency for non-face subjects and visual active-speaker detection, Wave B framer One-Euro headroom/lead-room safe-area path with scene-cut resets, multi-person wide framing and emphasis punch-ins on a motion-predicted one-to-one face tracker)

**R0.1 decisions (19 Dec 2026):** recorded in `docs/V0.5_DECISIONS.md` — CPU-first with optional GPU/hosted opt-in,
solo + teams, English + Hindi/Hinglish required, short-form + long-form, local app, golden set built from
synthetic/public-domain clips (no editor panel available).

**R0.2 baseline (repo hygiene, security hardening, licences, pinned deps, CI):**
- **Pinned install:** `pyproject.toml` pins every runtime/dev dependency exactly and raises the floor to Python
  `>=3.12` (`setuptools==82.0.0` build backend); optional extras `asr`, `scenes`, `uitest` stay optional. `LICENSE`
  (MIT) and the reviewed register `THIRD_PARTY_NOTICES.md` cover dependencies, models, fonts and synthesised assets;
  the local FFmpeg 9.1 Gyan build is `--enable-gpl --enable-version3` (flagged there, not bundled).
- **Hygiene / dead code:** removed unloaded `cutcraft/ui/app.js` and the shadowing duplicate `crop_window`
  (`core.timebase.crop_window` is the single implementation).
- **Security / robustness:** API middleware enforces a Host allowlist (localhost, 127.0.0.1, ::1, configured hosts,
  bind host, IP literals; rejects `evil.example`, `localhost.evil.example`, `evil@localhost`), a same-origin check on
  mutating methods, a JSON body limit (`CUTCRAFT_MAX_JSON_MB`, default 16 MB, `413`) and Pydantic max-length limits;
  non-local CLI binds still auto-generate a token. `media/ffmpeg.py` applies `CUTCRAFT_FFMPEG_TIMEOUT` (default 7200 s)
  to every subprocess, kills the process on timeout/cancel, and the progress reader has a watchdog. `core/store.py`
  writes JSON atomically (mkstemp + fsync + replace), repairs torn JSONL tails, rebuilds a stale `editplan.json` from
  the history snapshot and orders `commit_plan` snapshot -> oplog -> `index.json` (commit point) -> `editplan.json`;
  `learning.build` ignores oplog revisions not in committed history. `runs/engine.py` + `orchestrator/director.py`
  run finish listeners synchronously inside the engine's finish-pending window and `wait_idle` waits for both repair
  threads and finish listeners, closing the known `Director.wait_idle` flake.
- **CI:** `.github/workflows/ci.yml` defines unit/integration (`pytest -m "not determinism"`), determinism
  (`pytest -m determinism`) and UI Playwright (`test_phase1_ui.py`, `test_transcript_ui.py`) jobs on Python 3.12;
  `nightly.yml` runs a real-LLM eval stub until `R2.10` wires real evals.
Tests: new `tests/test_r02_hardening.py` (8) covers the Host allowlist, same-origin check, body/field limits, CLI
auto-token, FFmpeg timeout/cancel, commit crash before the index (orphan oplog hidden from learning) and after the
index (editplan healed), torn oplog repair, and `wait_idle` waiting for finish listeners. `TestClient` calls now use
`base_url="http://127.0.0.1"`.
**Verified (R0.2):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not determinism"` =
**541 passed, 2 deselected** (no skips; both real-browser tests ran); `pytest -m determinism` = **2 passed, 541
deselected**; targeted rerun of every touched suite = 121 + 44 passed.
**Not verified / limits (R0.2):** the CI workflows have not run on GitHub from this machine; the licence register was
checked against installed package metadata and upstream model pages, not a full legal review or SBOM (the MIT project
licence still needs owner confirmation); the Python 3.12 CI floor is inferred from metadata (only 3.14 was tested
locally); the Host allowlist accepts IP literals by design (non-local binds remain token-protected).

**R0.3 golden set + evaluation harness + metrics:**
- **Golden fixture (`golden/manifest.json`, `golden/README.md`):** 40 reproducible synthetic clips across 8 scenarios
  (talking_head 10, podcast_two_person 5, screen_voice 4, vlog_broll 5, music_led 4, tutorial 5, noisy 4, hdr 3),
  English/Hindi/Hinglish, 9:16 + 16:9, short/long durations. Each clip stores a deterministic source generator spec,
  authored transcript lines + speakers, brief, expected properties, `rights: cc0-synthetic-v1` (cleared, no
  third-party media) and honest `ratings.status=waived` / `reference_edits.status=none` with reasons per R0.1
  decision 6. No binary assets are committed; `materialize_clip` generates clips on demand from FFmpeg lavfi.
- **Runner (`cutcraft/eval/golden.py`):** strict manifest validation, deterministic FFmpeg lavfi generation
  (testsrc2/testsrc/smptehdbars/rgbtestsrc, tone bursts aligned to word spans, noise/music beds, 10-bit HLG/BT.2020
  HDR variant), authored transcript -> proportional word timings, synthetic face sidecars, project ingest/plan/render
  through the normal planner, `evaluate_clip`, `run_golden`, `format_summary`. `cutcraft eval-golden`
  (`--manifest/--out/--ids/--limit/--kind preview|final/--home/--llm`) runs the suite, writes a machine-readable
  report (default `<home>/golden_report.json`, schema `golden-report-v1`), prints a readable summary and exits 1 on
  any failed/error clip.
- **Metrics (`cutcraft/eval/metrics.py`):** mid-word cuts; click detector at cut boundaries; A/V start-sync error;
  integrated loudness/true peak (reuses `media/loudness.measure`); caption metrics parsing the real ASS output
  (safe-zone margins, font px normalized to 1080 short edge, primary/outline contrast, reading speed, missing glyphs
  across fontTools cmaps + system fallback fonts, PUA/control fallback); face-in-frame share (reuses
  `qa/perceptual._out_xy`); undisguised jump-cut rate; longest silence (timeline words); render time/RTF; LLM token
  cost/latency; human tuning effort (AI vs user revisions, restores/reverts, op-level diffs by actor).
- **Provider accounting:** `Settings` env-only price fields `CUTCRAFT_LLM_COST_IN_PER_MTOK_USD` /
  `CUTCRAFT_LLM_COST_OUT_PER_MTOK_USD` (default 0); `OpenAICompatProvider.calls` records per HTTP chat/structured/
  tools/vision/embed request role, model, latency, prompt/completion/total tokens and cost from response `usage` or
  a chars/4 estimate flagged `estimated_tokens` when servers omit usage.
- **Tests:** new `tests/test_r03_golden_metrics.py` (23) covers manifest completeness/validation and seeded defects
  for every metric, provider usage/cost estimation, tuning effort accounting, and the CLI JSON/readable report.
**Verified (R0.3):** Windows 11, Python 3.14, FFmpeg 9.1, CPU only; full golden preview (fresh workspace) =
**40/40 passed, 0 failed, 0 errors; 626 checks passed / 0 failed / 6 skipped** (4 face checks on screen_voice clips
with no face expected, 2 caption checks on clips authored with captions off); new tests 23 passed; full suite
`pytest -m "not determinism"` = **564 passed, 2 deselected** (10 warnings, 542 s); `pytest -m determinism` =
**2 passed, 564 deselected** (59 s).
**R0.5 v0.8 baseline + Reviewer calibration bar:**
- **Baseline (`docs/BASELINE.md`):** rendered the 40-clip synthetic golden set with the current offline planner
  (`mock:rules-v1`, `kind=preview`): **40/40 passed, 626 checks passed / 0 failed / 6 skipped**. Metrics: mid-word
  cuts 0, cut clicks 0, A/V sync error 0 ms, loudness −14.1..−13.9 LUFS, true peak max −8.7 dBTP, caption min font
  84 px / max CPS 19.3 / contrast 21.0:1 / 0 safe-zone violations / 0 missing glyphs (38 caption-on clips), face-in-
  frame share 1.0 on 36 clips (4 skipped no face), 0 undisguised jump cuts, longest silence max 350 ms, preview
  render RTF 0.051–0.198 (28.5 s for 40 clips), LLM cost/latency 0 for the mock planner, human tuning effort proxy 0
  (fresh projects). Blind pairwise (≥65% target) and human ratings/reference edits are honestly waived per R0.1
  decision 6; real-LLM cost/latency awaits `R2.10`.
- **Reviewer calibration bar (`cutcraft/brain/reviewer.py`):** `CALIBRATION_BAR = {min_kappa: 0.70, min_raters: 3,
  min_edits: 30}`, `CALIBRATION_STATUS = "waived"` (auto-improve off per R0.1 decision 6), and
  `calibration_cleared(agreement, raters=, edits=)` which only clears the bar at quadratic weighted kappa ≥ 0.70
  with ≥3 blind raters over ≥30 edits. `R2.8` consumes it; while uncalibrated the Reviewer stays advisory.
- **Nightly harness (`.github/workflows/nightly.yml`):** runs `cutcraft eval-golden --kind preview` and `cutcraft
  eval-intent` offline and uploads both JSON reports as artifacts (real-LLM evals remain the `R2.10` stub).
- **Tests:** new `tests/test_r05_baseline.py` (2): calibration bar boundaries (None, 0.69, low raters/edits reject;
  0.70 and 0.95 with 3 raters/30 edits pass; status waived) and nightly workflow contains both suite commands and
  artifact upload.
**Verified (R0.5):** Windows 11, Python 3.14.2, FFmpeg 9.1, CPU only; `cutcraft eval-golden --kind preview` =
40/40 passed (626/0/6 checks, deterministic report); targeted `tests/test_r05_baseline.py` = 2 passed,
`tests/test_reviewer.py` = 5 passed; full suite `pytest -m "not determinism"` = **642 passed, 1 failed, 4 xfailed,
2 deselected** (502.62 s) — the one failure was the known intermittent 15 s `.dnote` timeout in the existing
real-browser `test_direct_tab_instruct_qa_and_versions_in_a_real_browser`, which passed on isolated rerun (30.83 s);
`pytest -m determinism` = 2 passed (unchanged).
**Not verified / limits (R0.5):** golden clips are synthetic `lavfi` patterns/tones with authored transcripts and
synthetic face tracks, not real footage or real speech; preview renders are half-size 540p; offline mock planner
has zero LLM calls so real-model cost/latency is unmeasured; blind pairwise, human reference edits and human
ratings are waived (no editor panel), so the ≥65% pairwise target and automatic-improve calibration are not met;
the nightly workflow has not run on GitHub from this machine.

**R1.1 complete v3 schema (3.1):**
- **Schema (`core/schemas.py`):** `SCHEMA_VERSION_V3 = "3.1"`; keyframed `ClipItem.volume` / `speed_curve` / `color_keys`
  (volume >= 0, speed 0..4, colour limited to `ColorSpec` numeric fields), `Word.emphasis` / `emoji` (defaults keep
  transcript words unchanged), `CaptionItem.words` timing/order validation beside `style`, `GraphicShape` (hex colours,
  kind/stroke/radius bounds) + `GraphicItem.template` / `image_asset_id` / `shape` / `params` (keyframed) /
  `animation_ease`, `SoundTrackItem.volume` / `ducking_depth_db` (-48..0) / `ducking_envelope` (ordered, -48..0), and
  `AdjustmentItem.params` (float/int/str/bool, finite) / `keyframes` / `curves` (`CurvePoint` 0..1, ordered, non-empty).
  `Keyframe.value` and scalar `Prop` must be finite; `Prop` keyframes are non-empty, strictly ordered, and ease is the
  closed enum `linear/ease_in/ease_out/ease_in_out/hold`.
- **Migrations (`core/migrations.py`):** `migrate_plan_v3()` deep-copies its input (no caller mutation) and now chains
  every 1.0-1.7 plan through 1.7→3.0 and the new 3.0→3.1 default step (clip/word/graphic/sound/adjustment defaults);
  current 3.1 plans return unchanged. `legacy_from_v3()` refuses every v3.1 field with a non-default value (volume/
  speed/colour keyframes, graphic template/image/shape/params/easing, sound volume/ducking depth/envelope) alongside
  its previous refusals; default-filled migrated plans strip back to the exact 1.7 dump.
- **Runtime:** `core/store.py` treats any `3.x` schema as v3 (migrates 3.0 files to 3.1 on read, keeps 3.1 on
  undo/redo/snapshots) instead of checking only `3.0`.
- **Tests:** `tests/test_schema_v3.py` now 20 tests: strict models/extra-field rejection, unique track/item/marker ids
  and track-kind fit, ordered/finite keyframes, easing enum, bounds, defaults, rich v3.1 round-trip, pure 3.0→3.1
  migration, all 1.0-1.7→3.1 chain, and `legacy_from_v3` refusal for each new field. Targeted v3 suites
  (`test_schema_v3`, `test_schema_v3_layout`, `test_ops_v3`, `test_store_v3`, `test_render_v3`, `test_intake_hdr`,
  `test_asr`, `test_core`) = 59 passed; `cutcraft doctor` = 17 agents, 0 degraded. The new fields are schema-only:
  ops/renderer still consume only transform keyframes and `grade` adjustments until R1.2/R1.3.
**Verified (R1.1):** Windows 11, Python 3.14.2, FFmpeg 9.1, CPU only; `pytest -m "not determinism"` = **657 passed,
4 xfailed, 2 deselected** (517.71 s; the real-browser tests passed this run); `pytest -m determinism` = **2 passed,
661 deselected** (59.48 s); `cutcraft doctor` = 17 agents, 0 degraded; `tests/test_schema_v3.py` = 20 passed.

**R0.4 intent suite (500+ phrases) + duration-parser test suite:**
- **Dataset (`eval/intent_suite/phrases.jsonl`, `eval/intent_suite/README.md`):** 685 unique authored CC0-1.0 phrases
  (176 `create`, 509 `revise`; 612 `en`, 38 `hi`, 35 `hinglish`) across 12 categories covering negations, vague taste,
  word-number / `mm:ss` / compound / range / under / about durations, clip/range/element/caption-word/frame scopes,
  ordinal/intro-outro/spoken-topic references, unsupported asks and clarification. Every expected revise directive
  comes from the closed `SUPPORTED_CHANGES` vocabulary (all 25 types expected at least once; all 5
  `UNSUPPORTED_KINDS` expected), every row validates with `ScopeRef`-checked scopes and an optional deterministic
  `standard4` fixture (4×6 s clips `c0..c3`, transcript topic words pricing/taxes).
- **Runner (`cutcraft/eval/intent_suite.py`):** strict dataset validator (500-row floor, unique ids, closed
  categories/langs/tags/change_type/unsupported/question vocabularies, create/revise schema, coverage of all 12
  categories, 3 languages and 20 required tags, every change type and unsupported kind exercised); `standard4`
  fixture + deterministic transcript; runs create via `interpret_create(..., rules_only=True)` and revise via
  `interpret_revision(..., provider=None)` offline; set-compares directives with params and resolved scope, exact
  create fields, list-equal questions and substring assumptions; deterministic JSON report
  (`intent-suite-report-v1`, no timestamps) with per-phrase mismatches and pass rates by category/language, no
  dependency on model/network. `cutcraft eval-intent` (`--dataset/--out/--category/--ids/--limit/--min-pass-rate`)
  defaults to `<home>/intent_suite_report.json`, prints a Unicode-safe summary and exits 1 on errors or below
  threshold.
- **Duration parser tests:** parametrized `parse_duration` coverage of plain digits/units, 3 s floor, all 16 cap
  phrasings (under/below/less than/no more than/at most/within/up to/shorter than/max/maximum/limited to/not longer
  than/two contractions), word numbers, compounds, `mm:ss`/`h:mm:ss` + timeline cues (`from/at 1:15` non-duration),
  ranges (hyphen/en-dash/to/between/until), about/around/decimals/half forms and non-durations, plus 4 xfailed
  known gaps (`a minute and a half`, `a 30-second short` hyphen compound, `between 20s and 30s`, `20 minutes-30
  minutes`).
- **Tests:** new `tests/test_r04_intent_suite.py` (77 passed incl. 4 xfailed known parser gaps): committed dataset
  coverage contract and 18 malformed-row rejections; full-mode size/coverage/change-type/unsupported checks; runner
  report pass/fail/scope-tag handling (malformed/out-of-range tags ignored with warning, global-only changes override
  tags and note it, element tags resolve whole), deterministic JSON and readable summary, filters/limit/ids/default
  path and threshold; CLI subprocess report/threshold exit/validation error; CLI survives a non-UTF-8 console on
  Hindi rows with `PYTHONIOENCODING=ascii`.
- **Baseline (19 Dec 2026, current regex fallback, offline):** **587/685 passed (85.69%), 98 failed, 0 errors** in
  ~0.6 s. `en 560/612`, `hinglish 25/35`, `hi 2/38`. Categories: `create_content 37/39`, `create_duration 67/70`,
  `create_format 47/49`, `hindi_hinglish 27/73`, `revise_audio 64/78`, `revise_captions 61/67`,
  `revise_references 30/41`, `revise_scopes 33/33`, `revise_timing 68/72`, `revise_visual 78/80`, `taste_negation
  30/38`, `unsupported_clarify 45/45`. Failures are genuine recorded fallback gaps (not waived): Hindi/Hinglish rules
  absent (46), audio/music/SFX triggers + cleanup cross-talk (14), reference phrase over-triggering + topic regex
  requiring "about" and stopping at sentence end (11), negation/clarification (8 + 6 captions, e.g. `don't highlight`,
  `never use captions`, `bigger but not yellow`), timing/visual (`slow it down`, `ramp it down`, `loosen the pacing`,
  `improve the opening`, `too warm`, `add more contrast`; 6), create gaps (`a minute and a half`→60,
  `9:16` parsed as duration 556 s, `with music and captions`/`must have captions`, cap phrases leaking into
  `must_nots`, `cover pricing and taxes` dropping `taxes`; 7). Dataset expectation bugs found while measuring were
  corrected (element tags resolve whole, place-named phrases scope to that clip/range, contradictory `create_format_0119`
  text).
**Verified (R0.4):** Windows 11, Python 3.14.2, CPU only; `python -X utf8 -m cutcraft eval-intent` = 587/685 passed
(85.69%) in <1 s with deterministic report; targeted `tests/test_r04_intent_suite.py` = **77 passed, 4 xfailed**;
full suite `pytest -m "not determinism"` = **641 passed, 4 xfailed, 2 deselected** (10 warnings, 497.66 s);
`pytest -m determinism` = **2 passed, 645 deselected** (58.94 s); `pytest -m "not determinism" --collect-only` =
645 selected / 647 collected.
**Not verified / limits (R0.4):** suite measures the deterministic rules fallback only — no LLM-first path (`R2.2`);
Hindi/Hinglish grammar is authored but the fallback has no Hindi rules, so 73 Hindi/Hinglish phrases record gaps
rather than proving multilingual behavior; expectations encode current scope contract (element tags resolve to whole
video because clip-based scope resolution has no element mapping; place/topic words resolve to clip/range), so
resolving elements differently later is a documented expectation update; the 4 known duration-parser quirks are
xfailed, not fixed; reports are English-semantics fixtures, not real transcripts or a model benchmark.

**Not verified / limits (R0.3):** golden clips are synthetic test patterns/tones, not real footage or real speech -
they prove the pipeline/metrics are wired, not real-world ASR or perceptual quality; human ratings and reference
edits are waived (no editor panel) so R0.5 Reviewer calibration is adapted/waived; `--llm` was not run against a real
provider here (offline mock default); missing-glyph coverage relies on optional `fontTools` + system fallback fonts
(PUA/control detection still works without it); A/V sync uses container stream start times, not lip-sync; the click
detector checks only declared cut times; tuning effort counts revisions/restores/oplog entries, not wall-clock time.

Wave B framer upgrade (v0.5 plan section 4 framer) adds:
- **`agents/framer/impl.py`:** the crop path is now smoothed with a **One-Euro filter** (`_one_euro`, speed-adaptive
  cutoff; `stable_min_cutoff` while stabilising shaky footage, `motion_min_cutoff` for the motion fallback) instead of a
  moving average. `_focus_point` adds `headroom` above the face and `lead_room` ahead of horizontal motion (scaled by
  `lead_room_vmax`) and clamps every key so the face box stays inside the `safe_margin` 4% safe area and the crop stays
  inside the source. The path filter, velocity and keys **reset at every measured scene cut** (`_scene_cuts` reads
  `project.load_scenes()`). Two or more visible faces whose combined box fits a 1.0x crop inside the safe area
  (`multi_boxes` + `multi_fits`, `multi_sync_ms` tolerance) become a **multi-person wide shot** (zoom reset to 1.0,
  track id `multi`). Locked and blur-fit clips are still skipped; "zoom in/out" still multiplies zoom by `zoom_step`.
  On a Brain `framing.focus` action `punch_in` (or `emphasis`), `_punch_clip` reads measured `audio_events` emphasis
  spans, snaps their bounds to word edges (start to word start, end to word end), splits the clip with `split_clip`
  around each span and punches only the middle piece in with `set_crop` by `emphasis_zoom` (capped at `max_zoom`, at
  most `max_emphasis_punch_ins`, untouched pieces >= `min_punch_piece_ms`, spans >= `emphasis_min_ms`, non-overlapping);
  the deterministic split ids replay the batch identically. Punches return claims in `out.data["punch_ins"]`;
  `out.data` also reports `multi_person`.
- **`agents/framer/gates.py`:** `subject_in_frame` and `active_speaker_framed` now measure the whole face box inside
  the 4% safe area (not just the centre inside the crop) and use the same subject choice as the Framer (active speaker,
  else multi-person wide box, else dominant). A subject box larger than the safe span must stay centred in it, and the
  motion-centroid fallback has no face geometry so only its centroid is measured. `framing_smooth` skips key pairs that
  cross a measured scene cut (the path intentionally resets there). New `emphasis_punch_ins` gate re-measures every
  claimed punch-in against the final plan: clip present, zoom > 1.0 matching the claim, exact source range, and
  >= `emphasis_min_overlap` (50%) of a measured `emphasis` event.
- **`media/faces.py`:** `_match` was replaced by `_assign_frame`, a batch one-to-one assignment per frame: detections
  are matched greedily by distance to each track's velocity-predicted position (recent velocity extrapolated up to one
  step, `TRACK_GATE` 0.18 frame widths), each track and each detection used at most once; unmatched detections start
  new tracks (no identity merge/swap from a greedy nearest-neighbour claim). Detection logic changed so
  `analysis/pipeline.py` `STAGES["faces"]` is bumped **"2" -> "3"** (old face caches rebuild).
- **`intent/revision.py`:** "punch in" / "punch in on the emphasis" now maps to `framing.focus` action `punch_in`
  instead of `in`, so the Framer can tell a whole-clip zoom from an emphasis punch-in; "zoom in/out", "closer",
  "close-up" stay `in`/`out`.
- **`agents/framer` v0.4.0 / skill v4; `rules.yaml`:** old moving-average keys (`smooth_window`, `motion_smooth_window`,
  `stable_smooth_window`) removed; new rules `safe_margin: 0.04`, `headroom: 0.18`, `lead_room: 0.12`,
  `lead_room_vmax: 0.15`, `one_euro_min_cutoff: 1.2`, `one_euro_beta: 0.02`, `one_euro_d_cutoff: 1.0`,
  `motion_min_cutoff: 0.8`, `stable_min_cutoff: 0.08`, `multi_sync_ms: 600`, `emphasis_zoom: 1.25`,
  `emphasis_min_ms: 300`, `min_punch_piece_ms: 400`, `max_emphasis_punch_ins: 3`, `emphasis_min_overlap: 0.5`;
  manifest adds `split_clip` and `emphasis_punch_ins`, reads `scenes`; `docs/AGENTS.md` regenerated (17 agents, 41
  tools, 34 ops, 93 gates).
Tests: new `tests/test_framer_upgrade.py` (11): one-to-one tracker assignment does not swallow a new face and velocity
prediction keeps two moving people's identities; One-Euro damps +-0.015 jitter below half its range while following a
0.2 -> 0.8 step at once; headroom/lead-room offsets stay inside the frame; `subject_in_frame` fails a face whose centre
is in the crop but whose box crosses the safe area, keeps an unfittable oversized box centred, and checks only the
centroid for the motion-centroid fallback; the path resets at a scene cut (fresh filter, 0.3 -> 0.8 jump),
`framing_smooth` ignores that cut jump while failing a real 1.0/s pan; two faces in a landscape plan become a 1.0x
multi-person wide crop passing `subject_in_frame`; "punch in on emphasis" parses to `punch_in` while "zoom in" stays
`in`; an emphasis event inside two words splits into three pieces on word edges (3000 / 4100 ms), zooms only the
middle piece to 1.25x, replays through `execute_batch` with identical ids, passes `emphasis_punch_ins`, fails a false
zoom claim and needs the directive to act; locked clips are never punched. Existing tests updated to the new rules
(shaky footage now damped by One-Euro to a < 0.03 drift with a still final key; `STAGES["faces"] == "3"`).
**Verified (framer):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not determinism"` =
**532 passed, 2 deselected** (no skips; both real-browser tests ran); `pytest -m determinism` = **2 passed, 532
deselected**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed (`graphify update .`): **3983 nodes,
13755 edges, 174 communities**.
**Not verified / limits (framer):** synthetic fixtures over the demo sample only, no real face footage was run, so
YuNet crossing-face identity and the One-Euro/headroom/lead-room/4% margin values are unverified on real footage;
scene-cut resets rely on the cached scene index (a missed cut resets nothing, a false cut resets early); multi-person
framing is wide-only (separate crops per person are not built); a static two-shot whose faces do not fit one wide crop
still falls back to the dominant subject and reports the mapping as ambiguous (visual speaker detection is not consumed
by the Framer); emphasis punch-ins rely on measured `audio_events` emphasis spans and word-edge snapping and are verified
in the plan only (no rendered review); `emphasis_punch_ins` checks the plan/claims, not actual rendered zoom; the
motion-centroid fallback is geometry-free so only its centroid is gated; the gate exception for an oversized face box
means a very close face bigger than the vertical safe width is checked centred, not fully contained.

Wave B assembler intra-clip angle switching (v0.5 plan section 4 assembler) adds:
- **`agents/assembler/impl.py`:** for each unlocked clip in a multicam group, plans shots over the measured speaker
  turns in the reference clock (`_segments` keeps or switches to the camera pointed at the active speaker), enforces
  `min_shot_ms` by absorbing short turns into a neighbour (`_enforce_min`), snaps each angle change onto a nearby
  measured breath edge (`_snap_to_breaths`, from `audio_events_<ref>.json`, only when both shots stay >= min), and
  inserts a `wide_shot_ms` wide-shot reset every `wide_shot_every_ms` on a camera with two or more face tracks
  (`_insert_wide`, skipped when any resulting shot would be shorter than min). The clip is split at each planned
  master-time boundary with `split_clip` and each piece repointed with `set_clip_source` in its camera's clock; invalid
  target ranges (missing asset, out of range, < 200 ms) are skipped and locked clips are untouched. Deterministic
  `_piece_id` split ids make the emitted op batch replay to the same plan.
- **`agents/assembler/gates.py`:** `angle_switches_on_turns` now uses the tighter `switch_tolerance_ms` (300 ms, the
  plan's switch-latency acceptance) and excludes deliberate switches into/out of a wide reset camera; new
  `min_shot_length` gate re-measures every changed multicam shot against `min_shot_ms` (1200 ms).
- **`agents/assembler` v0.2.0 / skill v2; `rules.yaml`:** new rules `min_shot_ms: 1200`, `wide_shot_every_ms: 15000`,
  `wide_shot_ms: 1200`, `breath_snap_ms: 150`, `switch_tolerance_ms: 300`; manifest adds `split_clip`,
  `min_shot_length` and reads `audio_events`; skill describes intra-clip splits, wide resets and breath snapping.
  `docs/AGENTS.md` regenerated (17 agents, 41 tools, 34 ops, 92 gates).
Tests: `tests/test_phase2_multicam.py` (4 new, 10 total): a long clip splits inside on turn boundaries and passes both
`angle_switches_on_turns` and `min_shot_length`; a short turn is absorbed (no switch) and a seeded 800 ms shot fails
`min_shot_length`; an angle change snaps onto a measured breath edge 80 ms away and passes the 300 ms gate; a wide reset
uses a two-face camera at the configured interval and passes both gates. Existing tests updated to the 300 ms tolerance
and new rules.
**Verified (assembler):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not determinism"` =
**521 passed, 2 deselected** (no skips; both real-browser tests ran); `pytest -m determinism` = **2 passed, 521
deselected**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed (`graphify update .`): **3928 nodes,
13592 edges, 176 communities**.
**Not verified / limits (assembler):** synthetic plan/audio-diarisation fixtures over the demo sample only, no real
multi-camera footage or rendered review; reaction shots are not built yet (`reaction_shots` stays 0); switching is per
speaker turn, not per frame; wide resets need a camera with two YuNet-style face tracks; breath snapping reads only the
reference camera's cached audio events; geometric speaker-to-camera assignment still fails for a wide two-shot showing
both faces (held and reported) and does not consume the visual active-speaker detector; a clip whose split or target
range fails is left untouched; one shot cadence only and wide reset switches are excluded from the turn-timing gate.

Wave B fine_cutter alternating punch-in (v0.5 plan section 4 fine_cutter) adds:
- **`agents/fine_cutter/impl.py`:** after the directive pass, `_punch_in()` scans adjacent layout pairs that are a jump
  cut created or touched by this task (same take, removed source gap > `jump_cut_min_gap_ms`, hard cut, default fill
  framing with no crop path, unlocked) and thickens the later piece to `punch_in_zoom` (1.08x) through `set_crop`, so
  adjacent pieces alternate zoom. Custom zoom/paths and locked clips are left alone; the claim is recorded in
  `out.data["punch_ins"]` (`clip_id`, `after_clip_id`, `zoom`) and noted in `decision_notes`.
- **`agents/fine_cutter/gates.py`:** new `jump_cuts_disguised` gate re-measures the plan: every changed unlocked
  same-take jump cut must alternate zoom (or not default 1.0x on the later piece), and every claimed punch-in must name
  a real changed pair with the exact zoom in the plan.
- **`core/ops.py`:** `_piece_id()` gives split pieces deterministic IDs (used by `split_clip`, `set_speed_ramp`,
  `edit_transcript_range`, `move_transcript_range`, `tighten_silences`), so an agent op batch that targets a newly
  split piece (punch-in's `set_crop`) replays to the same clip IDs in the engine instead of a random uuid mismatch.
- **`agents/fine_cutter` v0.3.0 / skill v3:** manifest adds `set_crop` and the `jump_cuts_disguised` gate; skill
  describes alternating punch-in; `docs/AGENTS.md` regenerated.
Tests: `tests/test_fine_cutter_jumpcuts.py` (3): filler removal splits a clip and replays through `execute_batch`
with the right piece punched to 1.08x, matching claim and a passing `jump_cuts_disguised` gate; custom 1.25x framing
is preserved with no punch-in op and the gate still passes; a seeded undisguised jump cut and a false punch-in claim
both fail the gate. `tests/test_phase2_beats.py` updated for the extra note when beat sync creates a jump cut.
**Verified (jump-cut punch-in):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not determinism"` =
**517 passed, 2 deselected** (no skips; both real-browser tests ran); `pytest -m determinism` = **2 passed, 517
deselected**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed (`graphify update .`): **3905 nodes,
13481 edges, 177 communities**.
**Not verified / limits (jump-cut punch-in):** synthetic plan only (no rendered review of the framing or real
footage); punch-in is a single fixed 1.08x zoom regardless of shot content; it only disguises same-take gaps larger
than 120 ms with default fill framing and cannot help jump cuts crossing different assets or custom paths; not built
yet in fine_cutter: J/L audio-lead cuts, cut-on-action motion, breath removal with room-tone fill, model-based filler
classification, zero-crossing cut points (12 ms minimum clip audio fades still come from the renderer), automated
click detector.

Wave B mixer/renderer two-pass loudness (v0.5 plan section 4 mixer) adds:
- **`render/ffmpeg_renderer.py`:** the audio path can be built alone (`build_graph(..., audio_only=True, loudnorm=...)`
  / `_build_graph_v3` / `_clip_io` / `_join_sequence` skip video chains; audio-only concat uses `n=2:v=0:a=1`).
  `measure_loudness()` runs that audio-only graph with `loudnorm=I=..:TP=-1.5:LRA=11:print_format=json` to `-f null -`,
  and `media/loudness.parse_loudnorm_json()` parses the printed JSON (`input_i`, `input_tp`, `input_lra`,
  `input_thresh`, `target_offset`). `render()` then builds the final graph with `loudnorm` linear=true from the
  measured values, followed by `alimiter=limit=0.891:level=false` (brickwall ceiling at -1 dBFS) and `aresample`.
  Three modes are recorded in the render manifest as `loudness: {mode, target_lufs, measured, error}`:
  `two_pass` (finite measurement), `silent` (non-finite measurement such as `-inf` for silent audio: loudnorm is
  skipped so the render succeeds instead of emitting NaN), `fallback` (measurement failed: single-pass dynamic
  loudnorm + limiter). The `detect_faces`-style doctor filter list now also checks `alimiter`.
- **`intent/ledger.py` + `qa/requirements.py`:** the loudness requirement tightened from within 1.5 LU to **within
  0.5 LU** of -14 LUFS (the existing `loudness_target` check enforces it; `true_peak_max` stays <= -1 dBTP).
- **`agents/renderer` v0.4.0 / skill v4; `agents/mixer` v0.3.0 / skill v3:** skills describe two-pass loudness,
  the limiter, silent-audio skip and fallback, and the tightened QA target; `docs/AGENTS.md` regenerated.
Tests: `tests/test_mix_mastering.py` (4): `_loudnorm_chain` modes and `parse_loudnorm_json` (golden values, junk,
bad JSON, `-inf`); a real render of a 3 s quiet (amp 0.05) + 3 s loud (amp 0.9) clip pair inside a 160x90/10 fps plan
uses two_pass, writes `linear=true` + `alimiter` into the graph, persists the `loudness` record in the render
manifest, and the rendered file measures within 0.5 LU of -14 LUFS with true peak <= -1 dBTP; a muted clip renders in
`silent` mode with no loudnorm/limiter in the graph and a silent file (<= -69 LUFS); a failed measurement (parser
stubbed to None) falls back to single-pass loudnorm + limiter and still lands within 1.5 LU.
**Verified (two-pass loudness):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not determinism"` =
**514 passed, 2 deselected** (no skips; both real-browser tests ran); `pytest -m determinism` = **2 passed, 514
deselected**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed (`graphify update .`): **3882 nodes,
13375 edges, 195 communities**.
**Not verified / limits (two-pass loudness):** measured only on synthetic sine-tone clips, not real dialogue/music
mixes; per-platform targets are not auto-selected (the requirement ledger still fixes -14 LUFS even if the UI target
is set to -16/-23); no look-ahead ducking envelope, dialogue-priority bus or stems export yet; linear loudnorm can
miss the target when heavy limiting is needed; the limiter is a sample-peak brickwall (loudnorm itself handles
true-peak limiting); every render now runs an extra audio-only measurement pass; range renders measure the full mix
and then trim output.

Wave A visual_analyst face-model auto-fetch (v0.5 plan section 4 visual_analyst) adds:
- **`media/face_model.py`:** resolves `CUTCRAFT_FACE_MODEL`: empty (default) = motion-centroid fallback; a path = that
  YuNet ONNX file; `auto` = `<workspace>/models/face_detection_yunet_2023mar.onnx`, using it when present and its
  SHA-256 matches, otherwise downloading from the pinned OpenCV Zoo URL (MIT, 232,589 bytes, bounded
  4,000,000-byte read, 30 s timeout) to a `.part` file, verifying the pinned SHA-256
  (`8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`) and replacing atomically. A checksum
  mismatch, failed/404 download or corrupt cached file returns status `failed` with the error, writes no model and
  leaves no partial file; nothing is downloaded unless `auto` is set. The result records status (`yunet`/`motion`/
  `failed`), source (`file`/`cache`/`fetched`/`none`), path, SHA-256 and error. `describe()` gives a no-network status
  line used by `cutcraft doctor` (`info face model: ...`).
- **`media/faces.py` + `analysis/pipeline.py`:** `detect_face_tracks` resolves the model, uses YuNet when resolved
  (loading failures degrade to provider `none` with the recorded reason) and otherwise the motion fallback; it returns
  `(provider, tracks, model_resolution)`. The faces cache (`faces_<asset>.json`, `STAGES["faces"] = "2"`) gains an
  additive `model` object; the `detect_faces` tool description/result expose the model resolution.
- **`agents/visual_analyst`:** reports fetched models as a decision note, warns when a model is unavailable, and the
  blocking `face_index_ok` gate now checks the cached faces report's provider matches the run and loaded provider, that
  a model record exists (status `yunet`/`motion`/`failed`), and that a `yunet` provider has a resolved `yunet` model
  with source `file`/`cache`/`fetched`, an existing file and a matching SHA-256. `agent.yaml` v0.8.0 / skill v8,
  `skill.md`, `.env.example` and README updated; `docs/AGENTS.md` regenerated.
Tests: `tests/test_face_model.py` (3): local-HTTP golden auto-fetch (download once, verify SHA-256, atomic file, no
`.part`; second resolve served from cache; corrupt cache re-fetched; checksum mismatch rejected with no file;
404 and oversized download rejected); empty/path/missing-path modes with fetch disabled and `describe()` lines;
a real-derived project where `stage_faces` records the model resolution and `face_index_ok` passes for motion, skips
when all providers are `none`, and rejects seeded defects (provider without a resolved model, wrong source/missing
file/hash mismatch/missing model record), plus an auto-mode fetch of a non-ONNX file that degrades honestly to
provider `none` with the YuNet load error recorded.
**Verified (face model auto-fetch):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), OpenCV available, CPU only; a real
`CUTCRAFT_FACE_MODEL=auto` run on the demo sample downloaded the pinned OpenCV Zoo YuNet ONNX, verified SHA-256, cached
it and loaded it (`provider="yunet"`, 0 tracks on the synthetic testsrc sample); `pytest -m "not determinism"` =
**510 passed, 2 deselected** (no skips; both real-browser tests ran); `pytest -m determinism` = **2 passed, 510
deselected**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed (`graphify update .`): **3829 nodes,
13242 edges, 183 communities**.
**Not verified / limits (face model auto-fetch):** no real face footage was run, so YuNet detection/framing accuracy
is still unverified (the demo sample has no faces); the download requires network access and the pinned hash must be
updated by hand if the upstream OpenCV Zoo model changes; only the single pinned YuNet model is supported, custom
models are trusted as given (their hash is recorded, not compared to a pin), and the model is cached per workspace
(no shared user-level cache) with no resumable/retried download.

Cross-cutting timeline interchange export (`export_timeline`; v0.5 plan section 4 cross-cutting tools / renderer export) adds:
- **`render/timeline_export.py`:** flattens the plan's main story cut (`core/timebase.layout`): each clip's source range
  (`src_in_ms`/`src_out_ms`), speed, role and contiguous timeline range, with transitions flattened to hard cuts and
  recorded separately with the overlap that was dropped. Writes three interchange files beside the render with
  no new dependency: CMX3600 EDL (`FCM: NON-DROP FRAME`, cut events with source/record timecodes, from-clip name,
  clip id and speed comments, frame timecode = `round(ms * fps / 1000)`), FCPXML 1.9 (`resources` formats and original
  assets as file URIs, `library > event > project > sequence > spine`, one `asset-clip` per clip with exact rational
  second times and a `timeMap` carrying source time for non-1x speeds) and OpenTimelineIO JSON (`Timeline.1` /
  `Stack.1` / `Track.1` / `Clip.1` with millisecond `RationalTime`, source range, `ExternalReference`, a
  `LinearTimeWarp.1` effect for speeds and CUTCRAFT metadata). A `reports/timeline_<render_id>.json` report lists the
  flattened segments/transitions, render/plan revision, profile, duration, per-format path + SHA-256, the documented
  omissions (captions, overlays, music/SFX, colour grade, crop/transform, audio effects) and any error. A missing,
  empty or broken plan (unknown asset) degrades to provider `none` with the error and writes no timeline files.
  Each format also has a parser used by the gate and tests.
- **`tools/registry.py` + `agents/renderer`:** new cross-cutting `export_timeline` tool (validated render id, looks up
  the render manifest). The renderer calls it after cover selection, records formats/duration (transitions
  flattened) as a decision note, lists the three files as artifacts, warns on failure and returns the report in run
  data. New blocking gate `timeline_export_valid` checks the cached report equals run data, provider `timeline_v1`,
  render id, plan/render revision and project id, profile fps/width/height, report segments and transitions equal the
  plan's recomputed flattened cut, documented omissions, duration, expected paths, file existence and SHA-256, then
  parses the EDL/FCPXML/OTIO back and compares every event/clip range and speed to the report; it skips provider `none`
  with a real error, no segments and zero duration (and fails `none` with segments, duration or no error).
  `agent.yaml` (v0.3.0, skill v3) and `skill.md` updated; `docs/AGENTS.md` regenerated (17 agents, 41 tools, 34 ops,
  90 gates).
Tests: `tests/test_timeline_export.py` (3): timecode/FCPXML-time helpers and error cases; a real ingested clip with a
three-clip plan (1x, 1.5x with a 300 ms fade, 1x) exported through the registered tool, asserting exact segments,
transitions, durations, EDL events, FCPXML offsets/starts/durations/source timeMap and OTIO clips/speed/metadata,
artifact hashes, cached report, idempotence, unknown-render and wrong-agent refusals; honest `none` degradation for
no plan, an empty plan and an unknown asset (no files written); gate pass/skip plus seeded defects (provider, error,
ids/revision, profile, segments, transitions, omissions, duration, paths, hashes, cached report, malformed/tampered
EDL/FCPXML/OTIO with matching hashes, missing file/report, stale manifest revision).
**Verified (timeline export):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not determinism"` =
**507 passed, 2 deselected** (no skips; both real-browser tests ran); `pytest -m determinism` = **2 passed, 507
deselected**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed (`graphify update .`): **3805 nodes,
13147 edges, 191 communities**.
**Not verified / limits (timeline export):** tested on one synthetic plan only; no real import into Premiere Pro,
DaVinci Resolve, Final Cut Pro or an OTIO library was run, so compatibility is by-schema, not field-verified.
Only the main story cut is exported: captions, overlays/graphics, music/SFX, colour grade, crop/transform and audio
effects are omitted; transitions are flattened to cuts so the exported duration is shorter than a rendered plan with
overlapping fades; FCPXML speed uses a two-point linear timeMap and drop-frame timecode is not handled; media file
paths in FCPXML/OTIO are absolute local file URIs.

Cross-cutting cover-frame selection (`thumbnail_pick`; v0.5 plan section 4 cross-cutting tools / renderer export) adds:
- **`media/thumbnail.py`:** samples a rendered video at a bounded rate (up to 24 candidates: 160x90 RGB frames, max 2 fps,
  at least 0.01 fps for long files), scores each frame with bounded 0..1 components measured by numpy/FFmpeg only:
  sharpness (Laplacian variance soft-saturated at 80), exposure (distance of mean luma from 0.5), contrast (luma std
  at 0.18), colour (mean HSV saturation at 0.35) and subject (spectral-residual saliency strength), weighted
  0.30/0.25/0.15/0.15/0.15; picks the highest score with earliest-time tie-break, then extracts that frame at the
  render's full resolution as `<render_id>_cover.jpg` and writes `reports/cover_<render_id>.json` with every candidate
  and the cover SHA-256. An undecodable file degrades to provider `none` with the error and no cover instead of
  guessing; no plan/schema migration (derived output).
- **`tools/registry.py` + `agents/renderer`:** new cross-cutting `thumbnail_pick` tool (validated render id, looks up
  the render manifest). The renderer calls it after decode, records the chosen time/score as a decision note, lists
  the cover as an artifact, exposes `cover_path` on the run blackboard and returns the report in run data. New blocking
  gate `thumbnail_cover_valid` checks the cached report equals run data, provider `rgb_frames`, render id, reported
  size equals the render manifest, expected cover/report paths, non-empty samples with strictly increasing integer
  times, finite 0..1 components whose weighted sum equals each score, the recorded winning index/time/score equals the
  recomputed earliest-max candidate, and the cover file exists with the recorded SHA-256 and the render's JPEG
  dimensions; it skips for provider `none` with no cover/samples (and fails `none` that still claims a cover).
  `agent.yaml` (v0.2.0, skill v2) and `skill.md` updated; `docs/AGENTS.md` regenerated (17 agents, 40 tools, 34 ops,
  89 gates).
Tests: `tests/test_thumbnail_pick.py` (3): golden scores on black/grey/mid-grey (0.25 exposure weight)/red-cyan
checkerboard/bright-block subject frames; a real 6 s three-segment H.264 clip (black, testsrc2, black) picks the middle
segment through the registered tool, checks 320x180 JPEG extraction, cached report, idempotence, unknown-render and
wrong-agent refusals; gate pass, skip, provider-none-with-cover failure and seeded defects (provider/error/size/render
id/paths/sample times/out-of-range or NaN components/bad score/winning index/time/score/hash/report mismatch/missing
report/missing cover/wrong-size image).
**Verified (thumbnail pick):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not determinism"` =
**504 passed, 2 deselected** (no skips; both real-browser tests ran); `pytest -m determinism` = **2 passed, 504
deselected**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed (`graphify update .`): **3769 nodes,
12958 edges, 189 communities**.
**Not verified / limits (thumbnail pick):** tested only on synthetic solid-colour/testsrc2 clips, not real talking-head
footage or actual rendered projects with burned captions; scoring uses only the frame's pixels (no face detection, eye
openness, text/logo placement, rule-of-thirds or caption-zone avoidance), the component scales and weights are fixed
heuristics not tuned against human choices, the picker samples at most 24 frames at 160x90 and can miss a short good
moment between samples, and the cover is saved as a file artifact only (not yet shown in the UI, API or export
presets).

Cross-cutting text embeddings (`embed_text`; v0.5 plan section 4 cross-cutting tools / story_editor) add:
- **`config.py` + `brain/providers/`:** `CUTCRAFT_EMBED_PROVIDER` (`auto` default, `openai_compat`, `none`),
  `CUTCRAFT_EMBED_URL` (empty = the LLM URL), `CUTCRAFT_EMBED_MODEL` (default `nomic-embed-text`) and
  `CUTCRAFT_EMBED_TIMEOUT`. The OpenAI-compatible provider gains `embed_texts` (POST `/embeddings`, rows reordered by
  `index`, one vector per input enforced); the mock provider raises `ProviderUnsupported`, so offline there is no fake
  vector. `auto` uses the server only when LLM mode is not `mock` and either an explicit embed URL is set or the LLM
  server answers; otherwise provider `none` with a note.
- **`brain/embeddings.py`:** `embed_texts(project, texts)` validates non-empty/finite/consistent dimensions, L2-normalises
  to 6 decimals and caches by SHA-256 of (provider, model, text) in `analysis/embeddings.json`; cached vectors are only
  reused when provider and model still match. A failed request (HTTP error, malformed rows, zero norm, NaN) returns
  provider `none` with the error and writes nothing, so a story edit is never failed by an embedding outage.
  `cluster_vectors` computes deterministic topic clusters (connected components over cosine >= threshold, stable
  `t0..tn` order) and near-duplicate pairs above a second threshold.
- **`tools/registry.py` + `agents/story_editor`:** new cross-cutting `embed_text` tool (1-64 texts, non-empty, max 2000
  chars) returns provider/model/dimension/vectors/keys/cache note. The Story Editor embeds up to 48 candidate transcript
  texts (500 chars each) after choosing beats, records topic clusters and near-duplicate pairs in run data, and notes
  them in the decision log; nothing re-ranks the model's choice yet. New blocking gate `embedding_index_valid` recomputes
  the clusters from the cached vectors and fails on missing/mismatched cache entries, wrong dimensions/norms,
  non-finite values, misaligned keys/ids, or recorded topics/pairs that do not match; it skips when no provider is
  configured. `agent.yaml` (v0.3.0, skill v3), `rules.yaml` (`embed_topic_cosine` 0.45,
  `embed_near_duplicate_cosine` 0.82) and `skill.md` updated; `docs/AGENTS.md` regenerated (17 agents, 39 tools, 34 ops,
  88 gates).
Tests: `tests/test_text_embeddings.py` (3): a fake OpenAI-compatible `/embeddings` server checks request/response
ordering, normalization, provider/model cache reuse, partial cache fill, HTTP 500 and zero-vector degradation with no
cache write, and tool input bounds; golden clustering checks topics/near-duplicates/threshold rejection; the Story
Editor runs offline (skip + honest note), then online against the fake server (hints, cache-hit rerun, gate pass) with
seeded gate defects (cache entry dropped/provider/model/dimension/NaN/zero/non-unit vector, key or id mismatch, topics
or pairs altered, thresholds out of range, cache missing).
**Verified (embeddings):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not determinism"` =
**501 passed, 2 deselected** (no skips; both real-browser tests ran; `tests/test_provider_conformance.py` re-run 14
passed after the embed-role assertion was added); `pytest -m determinism` = **2 passed, 501 deselected**;
`cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed (`graphify update .`): **3744 nodes, 12840 edges,
186 communities**.
**Not verified / limits (embeddings):** no real embedding model was run (tests use a fake server and hand-written
vectors); no local embedding backend, so offline installs get provider `none`; only candidate transcript text is
embedded (no titles, transcripts of whole sources or frame descriptions); the first 48 candidates and 500 characters
per candidate are used; topic/dedup thresholds are fixed defaults, not tuned on real footage; clusters and repeated-take
hints are recorded and logged but do not yet change selection, and nothing is shown in the UI; the per-project cache
has no eviction, and changing provider/model leaves old entries in place (ignored, not reused).

Cross-cutting colour scopes (`color_scopes`; v0.5 plan section 4 cross-cutting tools / colorist) add:
- **`media/colour.py`:** `measure_scopes(frames)` computes per-shot luma histogram (16 bins over 0..1, sums to 1),
  vectorscope summary in BT.709 Cb/Cr (mean `chroma_u`/`chroma_v` in -0.5..0.5, mean `chroma_radius` for saturation,
  `chroma_spread` around the mean), hue histogram (12 bins of 30 degrees over chromatic pixels, sum = chromatic pixel
  share; a neutral shot has an all-zero histogram), and clipped-highlight (luma >= 0.98) / crushed-shadow (<= 0.02)
  shares. `measure_colour` stores these in the existing per-shot colour report (derived cache, additive defaulted
  `ShotColour` fields, no plan migration) and `STAGES["colour"]` is bumped to `"2"` so old reports recompute.
- **`tools/registry.py` + `agents/colorist`:** new cross-cutting `color_scopes` tool returns cached/provider and the
  per-shot scope arrays. The colorist calls it once per measured asset, records provider/shot count in run data and
  new blocking gate `color_scopes_valid` checks the provider and shot count match run data, shots match the scene
  index ids/ms, histograms have the required bins with finite 0..1 values (luma sums to 1, hue sums to <= 1), Cb/Cr are
  in -0.5..0.5 and radius/spread/clipped/crushed are finite 0..1; it skips when no measured scopes exist.
  `agent.yaml` (v0.2.0, skill v2) and `skill.md` updated; `docs/AGENTS.md` regenerated (17 agents, 38 tools, 34 ops,
  87 gates).
Tests: `tests/test_color_scopes.py` (3): golden numpy frames check grey (luma bin 8, zero chroma/hue), red/green/blue
BT.709 vectors and hue bins (3/7/11, radius > 0.5), black/white clipped/crushed shares, and a red+blue mix
(spread > 0.3, 0.5/0.5 hue bins); a real synthetic H.264 clip checks stage caching, tool/manifest registration and
scope fields; gate pass, skip and seeded defects (provider, shot count, scene mismatch, bad histogram length/sum/NaN/
negative/over-1, chroma/u/v/radius/spread/rates out of range, run-data mismatch, missing report).
**Verified (color scopes):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not determinism"` =
**498 passed, 2 deselected** (no skips; both real-browser tests ran; one earlier full run hit the known 15 s timeout
in the existing real-browser Direct-tab test, which passed on isolated rerun and in the clean full rerun); `pytest -m
determinism` = **2 passed, 498 deselected**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed
(`graphify update .`): **3704 nodes, 12698 edges, 179 communities**.
**Not verified / limits (color scopes):** verified on synthetic solid-colour frames/clips only, not real footage;
scopes are whole-shot averages from 2 fps / 160x90 sRGB samples, not per-frame scopes, with no waveform or per-channel
RGB histogram and no colour-managed (linear/wide-gamut/HDR) interpretation; the colorist validates the scopes but does
not yet use them to choose corrections, auto white balance or LUT/curve grades; scopes are not exposed in the UI.

Cross-cutting EBU R128 loudness measurement (`loudness_measure`; v0.5 plan section 4 cross-cutting tools) adds:
- **`media/loudness.py`:** single FFmpeg `ebur128=peak=true` measurement returning integrated `lufs`, `true_peak` dBTP and
  `lra`, moved out of `qa/technical.py` so QA, the audio analyst and the tool share one implementation (`measure_audio`
  delegates unchanged). It measures, never normalises; silent audio reports about -70 LUFS with no true peak.
- **`core/schemas.py` + `analysis/pipeline.py`:** derived `LoudnessReport` model (no migration); cached stage
  `loudness` (`STAGES["loudness"]="1"`, `analysis/loudness_<asset>.json`) runs in the parallel audio thread. Missing
  audio or a failed probe degrades to `provider: "none"` with an error/note instead of guessing; `run_analysis` asset
  summaries add `loudness_lufs` and `true_peak`.
- **`tools/registry.py` + `agents/audio_analyst`:** new cross-cutting `loudness_measure` tool returns `cached`,
  `provider`, `lufs`, `true_peak`, `lra`, `error`. The audio analyst calls it per footage asset, records loudness in
  stats/run data and notes measured LUFS/true peak. New blocking gate `loudness_report_valid` checks the cached report
  matches provider/run data, provider `ebur128` with no error, finite LUFS in -100..5, finite LRA in 0..100 and true peak
  in -100..20 (None allowed only when the source is silent, LUFS <= -69); it skips when there are no audio assets.
  `agent.yaml` (v0.3.0, skill v3) and `skill.md` updated; `docs/AGENTS.md` regenerated (17 agents, 37 tools, 34 ops,
  86 gates).
Tests: `tests/test_audio_loudness.py` (3): synthetic sine golden values (0.5 amplitude = -9.0 LUFS / -6.0 dBTP; 0.05 =
-29.0 LUFS / -26.0 dBTP; silence about -70 LUFS, no true peak), QA `measure_audio` parity; stage cache, tool/manifest
and no-audio honest degradation; gate pass, skip for silence audio and seeded defects (provider none, error, None/NaN
LUFS, out-of-range LUFS, missing/infinite true peak, negative LRA, run-data mismatch, missing report).
**Verified (loudness):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not determinism"` =
**495 passed, 2 deselected** (no skips; both real-browser tests ran); `pytest -m determinism` = **2 passed, 495
deselected**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed (`graphify update .`): **3688 nodes,
12616 edges, 183 communities**.
**Not verified / limits (loudness):** measured on synthetic mono tones and silence only, not real dialogue/music
mixes; EBU R128 is whole-file only (no per-clip or per-shot loudness yet); per-platform loudness targets and a
streaming/momentary peak timeline are still not built (two-pass mixer normalisation arrived later, see the top
section).

Visual analyst saliency for non-face subjects (v0.5 plan section 4 visual_analyst) adds:
- **`media/saliency.py`:** numpy-only spectral-residual saliency (log-amplitude minus its box-blurred local average) on the
  sampled grey frames, averaged over each shot. Per-shot outputs are the salient-region weighted centre
  (`salient_x`, `salient_y`, normalised 0..1), contrast `saliency_strength` (0..1, peak-vs-median spread), and
  `saliency_area` (share of the frame above threshold). Flat frames (luma std < 1) have no subject and report the frame
  centre with zero strength and zero area instead of inventing one.
- **`core/schemas.py` + `media/shots.py`:** `ShotInfo` gains the four defaulted fields (derived cache, no migration);
  `measure_shots` fills them, `get_shots` exposes them. `STAGES["shots"]` bumped to `"2"` so cached reports recompute.
- **`agents/visual_analyst`:** the run note reports how many measured shots have a salient region; new blocking gate
  `saliency_scores_present` checks finite values and ranges (centre 0..1, strength/area 0..1, area > 0 whenever
  strength > 0), skips when no shots were measured. `agent.yaml` (v0.7.0, skill v7), `skill.md` updated;
  `docs/AGENTS.md` regenerated (17 agents, 36 tools, 34 ops, 85 gates).
Tests: `tests/test_visual_saliency.py` (3): synthetic two-shot left/right bright-block golden clip finds each subject on
its side with strength > 0.5 and area < 0.2, cached rerun; flat clip reports centre with zero saliency; gate pass, skip
and seeded defects (out-of-range centre/strength/area, NaN, strength without area).
**Verified (saliency):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not determinism"` =
**492 passed, 2 deselected** (no skips; one earlier full run hit the known 15 s timeout in the existing real-browser
Direct-tab test, which then passed 8/8 isolated and in the clean full rerun); `pytest -m determinism` = **2 passed,
492 deselected**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed (`graphify update .`): **3666
nodes, 12515 edges, 168 communities**.
**Not verified / limits (saliency):** tested only on synthetic grey blocks and a flat clip, not real non-face
footage (people, products, busy backgrounds); spectral residual is a coarse centre-of-interest hint and can latch onto
texture, gradients or lighting rather than the subject; the centre is not yet consumed by the Framer/Story Editor or
shown in the UI; one saliency map per shot from up to the existing sampled frames, no per-frame tracking.

Visual analyst on-screen text (OCR; v0.5 plan section 4 visual_analyst; cross-cutting tool `ocr_frames`) adds:
- **`core/schemas.py` + `media/ocr.py`:** derived `ShotText` report model (`shot_id`, `asset_id`, `start_ms`,
  `end_ms`, `text`, `provider`, `keyframe_sha256`, `error`). `read_shots` asks the configured vision provider
  (`get_provider(..., role="vision")`, i.e. `CUTCRAFT_VLM` / role "vision") to read all on-screen text in each shot's
  existing keyframe. The prompt asks for the text only (one line per block, `NONE` when absent); output is
  whitespace-cleaned per line, `NONE` becomes an empty text, and text is capped at `max_ocr_chars` (300). Empty text
  with no error means no text was seen and is a valid result. Results are cached per shot by keyframe SHA-256 and
  provider name in `analysis/ocr_<asset>.json`; offline (mock provider) or failed calls degrade honestly to provider
  `none` with a note and per-shot errors (later shots `not attempted`) - never invented text. No local OCR engine is
  used or added as a dependency.
- **`analysis/pipeline.py`:** cached stage `ocr` (`STAGES["ocr"]="1"`) runs after the VLM caption stage in
  `run_analysis`; asset summaries add `ocr_shots` (shots with non-empty text). Regenerating scenes unmarks `ocr` so
  text re-runs; unchanged keyframes reuse cached results.
- **`tools/registry.py` + `agents/visual_analyst`:** new `ocr_frames` tool returns `cached`, `provider`, `requested`,
  `note`, shot/with-text counts and the non-empty `texts`. The visual analyst calls it per asset, notes shots with
  on-screen text and records `ocr_providers` in run data. New blocking gate `ocr_frames_valid` skips when no vision
  provider produced results; otherwise it requires a report matching the provider, the same shot ids and ms as the
  scene index, no per-shot error, string text within the character cap, and a recorded provider and keyframe hash for
  every shot (including empty-text shots). `agent.yaml` (v0.6.0, skill v6), `rules.yaml` (`max_ocr_chars`),
  `skill.md` updated; `docs/AGENTS.md` regenerated (17 agents, 36 tools, 34 ops, 84 gates).
Tests: `tests/test_visual_ocr.py` (4): per-keyframe/provider cache, line cleaning and `NONE` -> empty text, changed
keyframe recache only, other provider recache; long text cap and honest offline/provider-failure degradation; tool
offline path and manifest/rules/stage registration; gate pass (empty text valid), skip and seeded defects (long text,
error, non-string text, wrong ms, missing provider/hash, dropped shot, wrong provider, missing report).
**Verified (OCR):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not determinism"` =
**489 passed, 2 deselected** (no skips; both Playwright browser tests ran; one earlier run hit a 15 s timeout in the
existing Direct-tab browser test, which passed on isolated rerun and in the clean full rerun); `pytest -m determinism`
= **2 passed, 489 deselected**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed
(`graphify update .`): **3644 nodes, 12425 edges, 179 communities**.
**Not verified / limits (OCR):** verified only with a fake vision provider and the offline mock, not a real
vision-language model; OCR reads one existing keyframe per shot, so text that appears later in a long shot (or is
tiny/stylised) can be missed; there is no local OCR engine and no text-region boxes, only a text string per shot;
the result is not yet shown in the UI or used by the Story Editor/QA.

Visual active speaker (v0.5 plan section 4 visual_analyst - mouth motion correlated with audio; cross-cutting tool
`active_speaker`) adds:
- **`media/visual_speaker.py`:** `analyze` samples grey frames at 10 fps (320x180), measures frame-to-frame mouth-region
  motion for each face track (lower 30% of the face box, nearest box within 600 ms) and correlates it with the log-RMS
  audio envelope inside every diarised speaker turn. A track wins a turn only when its Pearson correlation is >= 0.25 and
  at least 0.05 above the runner-up; otherwise the turn is `ambiguous` or unassigned (no guessing). Per-speaker track
  mapping is the track with >= 50% of that speaker's assigned turn time. It needs YuNet face tracks and diarised turns;
  with the motion-centroid fallback, no face tracks, no turns or no extracted audio it writes provider `none` with a note.
- **`analysis/pipeline.py`:** cached stage `active_speaker` (`STAGES["active_speaker"]="1"`, report in
  `analysis/active_speaker_<asset>.json`) runs after diarisation/language/VLM captions; `run_analysis` asset summaries add
  `speaker_tracks`. Re-running face detection or diarisation (and importing a transcript) unmarks the stage; diarisation
  recomputes the report once after writing new turns, so a rerun of the visual analyst stays cached.
- **`tools/registry.py` + `agents/visual_analyst`:** new `active_speaker` tool returns cached/provider/face-provider,
  note, track/turn/assigned/ambiguous counts and the speaker -> track map. The visual analyst calls it per asset, names
  the matched turns in its decision note and records providers in run data. New blocking gate `active_speaker_valid`
  skips when no asset ran it, and otherwise checks the report matches the asset/provider, track list matches the face
  tracks, turns match diarisation speaker/ms exactly, assigned correlations are finite in -1..1 and >= the rule
  (`min_active_speaker_corr: 0.25`) with a non-negative margin and no assigned turn marked ambiguous, assigned/ambiguous
  counts agree, and every speaker-track mapping is a known track covering >= 50% of that speaker's turn time.
  `agent.yaml` (v0.5.0, skill v5), `rules.yaml`, `skill.md` updated.
Tests: `tests/test_visual_active_speaker.py` (3): a synthetic 6 s two-person golden clip (two face boxes whose mouth
brightness changes only for the active turn, in sync with alternating audio energy) assigns all 4 turns correctly
(`S1->face0`, `S2->face1`, correlations >= 0.5, no ambiguity) and caches; the motion fallback degrades to provider `none`
with a note; tool registration/caching and the gate pass, skip and seeded defects (wrong turn ms, unknown track, low
correlation, count mismatch, wrong majority mapping, provider mismatch, missing report).
**Verified (visual active speaker):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not determinism"`
= **485 passed, 2 deselected** (no skips: both Playwright browser tests ran); `pytest -m determinism` = **2 passed, 485
deselected**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed (`graphify update .`): **3618 nodes,
12296 edges, 176 communities**.
**Not verified / limits (visual active speaker):** verified on a synthetic two-person clip only - no real two-person
footage and no YuNet model ran here, so the plan's "90% of turns" acceptance is met on the golden clip but unmeasured
on real faces; mouth motion is a 100 ms frame-difference proxy with no lag search, so fast speech, beards, hands or
head motion can confuse it; it needs diarised turns and real face boxes (motion fallback reports none); the report is
not yet consumed by the Framer or Assembler (geometric speaker assignment still governs two-shots), and no report is
surfaced in the UI.

Transcript word move (earlier/later) and real-browser transcript UI verification (v0.5 plan section 6.4 Transcript panel,
UI-4; plan section 4 transcriber) adds:
- **`core/ops.py`:** new `move_transcript_range` op (`clip_id`, `src_start_ms`, `src_end_ms`, `direction: earlier|later`,
  optional `snap_to_words`) splits the clip around the selected span and moves that span one clip-step earlier or later
  (swapping with the adjacent remainder piece or neighbouring clip). Whole-clip selections swap like `move_clip` while
  keeping the original clip id and role; partial moves keep the first remainder piece's id, give the moved piece a new
  id, cut transition and `body` role, and preserve clip styling. It refuses ranges outside the clip, inside one word,
  shorter than 200 ms, boundary no-ops ("already at the start/end") and speech slivers under 200 ms. No persisted plan
  fields changed (no `SCHEMA_VERSION` bump); `docs/AGENTS.md` regenerated (17 agents, 34 tools, 34 ops, 82 gates).
- **Transcript panel (`ui/js/transcript.js`):** `TranscriptView.moveDirections(placed, info)` enables Move earlier / Move
  later for a cut-capable selection (placed words in one clip) when the clip has an earlier/later neighbour or speech
  before/after the selection inside its clip. Move calls `move_transcript_range` and keeps the selection so repeated
  clicks step further; disabled for restore selections, placeholder transcripts and projects without a draft. The
  no-draft note now says "before editing words".
- **Playwright setup (local machine, not repo files):** Playwright is now installed globally in the user Python site
  (`playwright 1.66.0`) with Chromium/headless-shell installed under `%LOCALAPPDATA%\ms-playwright`; the repo `.venv`
  has `include-system-site-packages = true` in its untracked `pyvenv.cfg` so tests use the global package.
- **Real-browser test:** new test in `tests/test_phase1_ui.py` drives the Transcript tab in headless Chromium at
  1500x900: initial disabled states, click/Shift+click word selection, Move later/earlier with plan-order checks,
  Restore of a cut span, Cut of a two-word span, cut-word count and restore back into source order, with no page errors.
Tests: `tests/test_phase1_ops.py` (+3): split-and-step placement (earlier/later), whole-clip swap, boundary/bad-range/
intra-word/short/sliver refusals. `tests/test_transcript_ui.py`: moveDirections rules and Move earlier/later op calls
keeping the selection. `tests/test_phase1_ui.py` (+1 real-browser test; the existing Direct & QA browser test also now
runs instead of skipping).
**Verified (transcript word move + browser UI):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not
determinism"` = **482 passed, 2 deselected** (no skips: both Playwright real-browser tests ran); `pytest -m determinism`
= **2 passed, 482 deselected**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed (`graphify update
.`): **3590 nodes, 12162 edges, 175 communities**.
**Not verified / limits (transcript word move + browser UI):** move steps one clip at a time (no drag-and-drop or
arbitrary destination picker); the browser test writes a mock transcript directly into the project cache (no real
analysis/render); only the 1500x900 viewport was checked (narrow widths and hover styling stay unverified); a selection
mixing placed and cut words must be narrowed; moving a partial span can split a clip into up to three clips; cut,
restore and move are each separate undo steps; restoring inherits neighbour styling but resets transitions and fades.

Transcript text-based cut and word-level restore (v0.5 plan section 4 transcriber / 6.4 Transcript panel) adds:
- **`core/ops.py`:** new `restore_transcript_range` op (`asset_id`, `src_start_ms`, `src_end_ms`, optional `index`,
  `snap_to_words`) restores cut speech as a new clip. It snaps edges off whole words, refuses ranges that are under
  200 ms, beyond the source, overlap source already in the edit, or belong to non-footage assets; default placement puts
  the clip beside its source neighbours (before a clip starting at the range end, else after one ending at the range
  start, else appends), and it inherits the neighbour's speed, static crop, colour, gain, voice effect, audio chain and
  mute when there is one. The new clip is unlocked, role `body`, cut transition, reason `restored from transcript`.
  Existing `edit_transcript_range` continues to back cuts. No persisted plan fields changed (no `SCHEMA_VERSION` bump);
  `docs/AGENTS.md` regenerated (17 agents, 34 tools, 33 ops, 82 gates).
- **Transcript panel (`ui/js/transcript.js`):** `TranscriptView.states` marks each word placed/cut by the same midpoint
  rule as the confidence markers; `TranscriptView.selectionInfo` classifies a selected range as `cut` (all placed in
  one clip, at least 200 ms), `restore` (all cut, at least 200 ms) or explains why not. Plain click still seeks and
  selects one word; Shift+click extends the selection. The toolbar shows the selection/hint with Cut and Restore
  buttons; placeholder transcripts and projects with no draft disable editing; cut words are struck through and the
  selected range is outlined. Cut calls `edit_transcript_range`, restore calls `restore_transcript_range`, and success
  clears the selection. CSS in `ui/style.css`; selection resets on project/asset change.
Tests: `tests/test_phase1_ops.py` (+3): restore middle/head/tail placement and style inheritance; refusals for overlap,
short range, out-of-range, unknown asset and non-footage. `tests/test_transcript_ui.py` (+2): placement and selection
rules; panel cut/restore op calls, shift-selection without seek, disabled state and no-draft state.
**Verified (transcript cut/restore):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not
determinism"` = **477 passed, 1 skipped, 2 deselected** (the skip is the headless-browser UI test without Playwright);
`pytest -m determinism` = **2 passed, 1 skipped**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed
(`graphify update .`): **3582 nodes, 12112 edges, 180 communities**.
**Not verified / limits (transcript cut/restore):** op unit tests and Node DOM mocks at this slice; real-browser
interaction is covered by the top transcript test (1500x900 only, narrow widths still unchecked); cuts only act on
words placed inside one clip (cross-clip selections show a hint); a selection mixing placed and cut words must be
narrowed; word move was still open at this slice and is covered in the top section; restoring inherits neighbour styling
but resets transitions and fades; placeholder transcripts are not editable; each cut/restore is a separate undo step.

Visual Analyst Wave A vision-model shot captions (v0.5 plan section 4 visual_analyst; cross-cutting tool `vlm_describe`) adds:
- **`core/schemas.py` + `media/vlm_shots.py`:** derived `ShotCaption` report model (`shot_id`, `asset_id`, `start_ms`,
  `end_ms`, `caption`, `provider`, `keyframe_sha256`, `error`). `describe_shots` sends each shot's existing keyframe to
  the vision provider selected by `get_provider(..., role="vision")` (`CUTCRAFT_VLM` / model role) with a factual
  description prompt; the model only describes the frame and supplies no timestamps, ids or edit decisions. Captions
  are whitespace-cleaned and capped at `max_caption_chars` (280), cached per shot by keyframe SHA-256 and provider name
  in `analysis/vlm_captions_<asset>.json`. With no provider (offline mock) or a failed call, the report degrades
  honestly to `provider: "none"` with the requested provider, an error note and per-shot errors (remaining shots marked
  `not attempted`) - never invented captions.
- **`analysis/pipeline.py`:** cached stage `stage_vlm` (`STAGES["vlm"] = "1"`) runs after language ID in
  `run_analysis` (asset summary adds `shot_captions`); regenerating scenes unmarks `vlm` so captions re-run, while
  unchanged keyframes reuse their cached captions.
- **`tools/registry.py` + `agents/visual_analyst`:** new `vlm_describe` tool returns `cached`, `provider`, `requested`,
  `note`, shot/captioned counts and captions; the visual analyst calls it per asset, records `caption_providers`, and
  adds a note when shots are captioned or an honest offline note when no vision model is configured. New blocking gate
  `shot_captions_valid` skips when no vision provider produced captions; otherwise it requires a report matching the
  provider, the same shot ids and ms as the scene index, non-empty captions within the character cap, and a recorded
  provider and keyframe hash. `agent.yaml` (v0.4.0, skill v4), `rules.yaml`, `skill.md` updated; `docs/AGENTS.md`
  regenerated (17 agents, 34 tools, 32 ops, 82 gates).
Tests: `tests/test_visual_vlm.py` (4): captions and per-keyframe/per-provider cache reuse; honest offline/failed
provider degradation with no invented captions; tool offline path and manifest registration; gate pass, seeded
defects and skip.
**Verified (vision-model shot captions):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not
determinism"` = **472 passed, 1 skipped, 2 deselected** (the skip is the headless-browser UI test without Playwright);
`pytest -m determinism` = **2 passed, 1 skipped**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed
(`graphify update .`): **3573 nodes, 12092 edges, 177 communities**.
**Not verified / limits (vision-model shot captions):** only the fake provider and the offline mock degradation are
tested; no live VLM endpoint ran here, so real caption quality/latency is unmeasured (the conformance probe exists);
captions live in the analysis cache and are not yet surfaced in the UI or consumed by story/cutter/reviewer; keyframe
changes are only noticed when `stage_scenes` unmarks `vlm` (the hash cache itself is exercised on a direct rerun);
visual active speaker, OCR and saliency are covered in the top sections; landmarks and blink flags remain open
visual_analyst items.

Transcriber Wave A code-switch language ID (Hinglish) and per-language WER (v0.5 plan section 4 transcriber) adds:
- **`asr/language.py`:** deterministic word-level language tags from Unicode script (Devanagari -> `hi`, other Indic/
  Arabic scripts -> their code; Latin-script Hinglish words in a compact Roman-Hindi lexicon -> `hi-Latn`, else `en`;
  numbers/punctuation inherit the neighbouring language). `detect(transcript)` returns per-word `langs`, contiguous
  base-language `spans` (start/end ms, word count), `languages` ordered by share, `dominant`, `share`, `switch_count`
  and `code_switched`. Placeholder/empty transcripts get provider `none`. Words are never rewritten or relabelled.
- **`analysis/pipeline.py`:** new cached stage `stage_langid` (`STAGES["langid"] = "1"`, `analysis/langid_<asset>.json`)
  runs after speakers in `run_analysis` (asset summary adds `languages` and `code_switched`) and inside the
  `transcribe` tool after alignment. A new/forced ASR transcript or shifted word edges unmark `langid`; imported
  transcripts through the API also unmark it.
- **`tools/registry.py` + `agents/transcriber`:** `transcribe` returns `languages`, `dominant_language`,
  `language_share`, `language_switches` and `code_switched`; the agent stores them in run stats and names a
  code-switch mix in the decision note (e.g. `en 50%, hi 50% (2 switch(es))`). New blocking gate
  `language_mix_valid` checks a report exists for real transcripts, a provider is recorded, every word has one
  non-neutral tag, spans match the word tags, spans are ordered/in-clip/non-empty, switch count and `code_switched`
  agree, and shares/dominant match the word tags; it skips placeholders. `agent.yaml` (v0.3.0, skill v3),
  `skill.md` updated; `docs/AGENTS.md` regenerated (17 agents, 33 tools, 32 ops, 81 gates).
- **`eval/asr.py`:** `evaluate` adds `wer_by_language` (buckets from reference text or an explicit `lang` field via
  the same tagger; substitutions/deletions attributed to the reference word's language, insertions to the
  hypothesis word's language); `report` adds `failed_languages` and `threshold_wer_by_language` and no longer says
  `usable` when any language exceeds `--max-wer`.
Tests: `tests/test_transcriber_language.py` (7): script/lexicon tags and neutral inheritance; detect spans/shares/
switches on mixed Hinglish, pure Hindi, placeholder and empty; stage cache and invalidation on forced ASR; tool and
transcriber agent language stats/note; gate passes a real report and catches seeded defects; gate skips placeholders;
per-language WER attribution and per-language verdict failure while overall WER passes.
**Verified (code-switch language ID):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not
determinism"` = **468 passed, 1 skipped, 2 deselected** (the skip is the headless-browser UI test without Playwright);
`pytest -m determinism` = **2 passed, 1 skipped**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed
(`graphify update .`): **3546 nodes, 11968 edges, 165 communities**.
**Not verified / limits (code-switch language ID):** rule-based lexical ID only (Unicode script + small Roman-Hindi
word list), not acoustic language ID, so unknown romanised Hindi words and Hindi words spelled like English count as
English; verified on synthetic transcripts, not real speaker recordings; other scripts are tagged but only hi/en are
lexically distinguished; the WER harness still needs a hand-labelled reference and real ASR output to measure real
accuracy; per-language WER buckets use the same lexical tagger on the reference unless `lang` is supplied; language
spans are stored in analysis but not yet surfaced in the UI; stronger diarisation, acoustic forced alignment and
voice-activity-gated ASR remain open transcriber items.

Transcript confidence UI (v0.5 plan sections 4 transcriber, 6.4 Transcript panel, 6.5.7 uncertainty) adds:
- **API:** `GET /api/projects/{pid}/analysis` now returns `low_confidence` from the transcriber's `rules.yaml`
  (`0.5`), falling back to `0.5` when the optional agent platform is unavailable. Words already carry `prob` and
  `speaker`; the payload test pins those fields.
- **Transcript tab (`ui/js/transcript.js`):** footage picker when there is more than one source; words grouped by
  speaker label; a word below the threshold gets a dotted underline and a confidence/speaker/time tooltip; search
  filters and dims non-matches (Enter jumps to the first match); clicking a word selects its placed clip and seeks to
  the word's timeline time, or explains when the word was cut out. Placeholder transcripts are labelled. The pure
  `TranscriptView` helpers (`isLow`, `stats`, `markers`, `timelineTime`) use a strict `< threshold` rule, matching the
  transcriber agent/gate.
- **Timeline confidence strip (`ui/js/timeline.js`):** a `Confidence` row marks low-confidence words of placed clips,
  trimmed to the clip and speed-mapped to timeline time; clicking a mark selects that clip and seeks. Tooltips include
  probability, word, speaker and source time.
Tests: `tests/test_transcript_ui.py` (5): threshold/stats; marker mapping and seek for trimmed/fast clips and gaps;
panel DOM (speaker badges, low words, search filtering, click-to-seek); all UI scripts parse (`node --check`); analysis
payload threshold/word fields. The existing stale-asset test still passes.

**Not verified / limits (transcript confidence UI):** checked with Node and FastAPI payload tests, not a real browser
(Playwright is not installed here), so layout, hover and the five-tab fit at narrow widths are unverified; the strip
marks low ASR confidence only, not the plan's ambiguous-speaker or risky-cut signals; the threshold is global (`0.5`)
with no per-language calibration; a missing `prob` is treated as `1.0`; imported sidecar transcripts usually carry
`prob=1.0` and therefore show no marks; text-based cut/restore/move are covered in the top sections, and stronger
diarisation remains open (code-switch language ID and the per-language WER gate are covered in the section above).

**Verified (transcript confidence UI):** Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only; `pytest -m "not determinism"`
= **461 passed, 1 skipped, 2 deselected** (the skip is the headless-browser UI test without Playwright); `pytest -m
determinism` = **2 passed, 1 skipped**; `cutcraft doctor` = **17 agents, 0 degraded**; code graph refreshed
(`graphify update .`): **3515 nodes, 11804 edges, 182 communities**.

Transcriber Wave A custom vocabulary (v0.5 plan section 4 transcriber - custom vocabulary slice) adds:
- **`asr/vocabulary.py`:** `compile_terms(brief, brand)` takes `Brief.keywords` plus `BrandKit.name`, trims/collapses spaces,
  dedupes case-insensitively, caps at 32 terms and 40 chars each. `report(transcript, terms, provider)` never edits
  word text: it lists exact matches (single words or contiguous phrases, case/punctuation-insensitive) and single-token
  near misses (Levenshtein 1 for <=5 chars, 2 beyond) with location. Multi-word near misses are not matched.
- **ASR providers / `tools/registry.py`:** `transcribe` takes an optional `vocabulary` list (<=32) and returns
  `vocabulary_terms`, `vocabulary_matched`, `vocabulary_near_misses`. `FasterWhisperASR` passes the terms as
  `hotwords`; `SidecarASR` accepts the hint but imported/placeholder words stay untouched.
- **`analysis/pipeline.py`:** `stage_asr(..., vocabulary=...)` writes `analysis/asr_vocab_<asset>.json`. A cached
  transcript whose report terms differ from the requested vocabulary re-runs ASR; `vocabulary=None` keeps the cache
  as-is, and an imported transcript (`model == "imported"`, including the API import endpoint) is never
  re-transcribed - its match report is refreshed in place. `STAGES["asr"]` bumped 1 -> 2 so existing projects
  rebuild the report once; the API import endpoint now records the current stage version instead of a hardcoded 1.
- **`agents/transcriber`:** compiles the vocabulary from the run brief in its task objective (build_run now passes the
  brief text) plus `plan.brief.keywords` and the brand kit name, sends it via `transcribe`, stores term/match/near-miss
  counts in run stats and names them in the decision note. New blocking gate `vocabulary_report_valid` (rules
  `max_vocab_terms: 32`, `max_term_chars: 40`) checks the report exists for real transcripts and that terms are clean,
  word count / placeholder flag match, a provider is recorded, matched terms actually occur in the transcript and
  near misses name a term plus a heard word with an in-clip start; it skips placeholders. `agent.yaml`, `rules.yaml`,
  `skill.md` updated; `docs/AGENTS.md` regenerated.
Tests: `tests/test_transcriber_vocab.py` (8): term compilation/sanitising; exact and near-miss reporting; stage hint
recording, cache reuse, forced re-run on changed vocabulary and no-rewrite of words; tool output on an imported
sidecar; faster-whisper fake model receives `hotwords`; transcriber agent compiles terms from objective brief + brand
kit and reports counts/notes; gate passes a real report and catches seeded defects (missing report, over-long or
too-many terms, word count mismatch, unmatched term, bad near miss word or start, missing provider); gate skips
placeholders.

**Not verified / limits (custom vocabulary):** faster-whisper's use of `hotwords` was only checked with a fake model
(no real transcription run), so the WER improvement is unmeasured; only brief keywords (<=12 extracted words) and
the brand name are compiled - a user-supplied glossary, product names in the request text beyond parsed keywords,
and multi-word acronyms from the brief are not included unless they are the brand name. Vocabulary is sent on the
first transcribed run only when the brief arrives with the run; a cached earlier analysis re-runs ASR once when the
vocabulary changes. Near-miss detection is edit-distance on single words only and can flag a real different word
(e.g. a short keyword vs a lookalike), and terms are still not surfaced in the UI; acoustic forced alignment and
stronger diarisation remain open transcriber items (code-switch language ID and the per-language WER gate are covered
above).

Audio Analyst Wave A music structure (v0.5 plan section 4 audio_analyst - fourth slice) adds:
- **`core/schemas.py`:** new `MusicSection(kind, start_ms, end_ms, mean_db)`; `BeatGrid` gains additive defaulted
  `meter` (2/3/4, 0 = no accent stood out), `downbeats_ms` and `sections`. The beat grid is a derived analysis cache
  (`STAGES["beats"]` bumped 1 -> 2), not an `EditPlan` field, so old grid JSON still validates with empty defaults.
- **`media/music_structure.py`:** `annotate(wav, grid, duration_ms)` scores each beat by its level jump (peak vs the
  100-40 ms before it), tries meters 2/3/4 and phases, and picks the strongest accent-vs-weak contrast (>= 0.08, else
  no meter/downbeats). Sections come from energy-weighted 1 s power means: boundaries where before/after differ by
  >= 4 dB, kept >= 4 s apart; kinds are heuristic labels (first `intro`, loudest `drop`, after drop `outro`, rest
  `verse`; a single section is `intro`). `mean_db` is the section's energy-weighted level.
- **`analysis/pipeline.py` + `tools/registry.py`:** `stage_beats` annotates the detected grid before caching;
  `detect_beats` also returns `meter`, `downbeats` count and `sections` kinds; `get_beat_grid` returns the new
  fields. `agents/audio_analyst` stores them in run stats and its decision note names the meter and section kinds.
- **`agents/audio_analyst`:** new blocking gate `music_sections_valid` (rules `min_section_ms: 4000`,
  `section_slack_ms: 500`) rejects missing/unknown/overlapping/gapped/over-long/too-short/uncovered sections, a meter
  outside 2/3/4, fewer than 2 or non-increasing downbeats, downbeats off the beat grid, and downbeat spacing far
  from `meter` x the median beat gap; it skips when the agent measured no music pulse. `agent.yaml`, `rules.yaml`,
  `skill.md` updated; `docs/AGENTS.md` regenerated.
Tests: `tests/test_music_structure.py` (6): synthetic 24 s 120 BPM 4/4 accented track with three level sections
gets meter 4, downbeats on every 4th beat (within 40 ms), and sections `intro/verse/drop` at the true boundaries with
increasing mean levels; a 3/4 accented track gets meter 3; uniform clicks get no meter and one section; the cached
stage and both tools report the fields; the gate passes the measured grid and catches each seeded defect.

**Not verified / limits (music structure):** verified only on synthetic clicks in digital silence - no listening
test, no real-track labelled F1, no musical ground truth for section kinds. Labels read level only: a quiet verse,
a loud intro or a bridge will be named wrong; a track with no loudness change gets one section; sections shorter
than 4 s are merged away; unaccented material reports meter 0; tempo and beat phase errors from the tracker carry
over; sections/downbeats are not consumed by any downstream agent or op yet, and there is no beat-relative section
sync. Remaining Wave A audio_analyst items: none planned on the audio side (all listed rows now have a first
measured slice).

Audio Analyst Wave A laughter/emphasis detection (v0.5 plan section 4 audio_analyst - third slice) adds:
- **`media/audio_events.py`:** the same 32 ms/10 ms frames now also carry autocorrelation periodicity and pitch
  (80-400 Hz). Voiced frames (periodicity >=0.55, above the floor, flatness low) form runs; a run of 150-2500 ms whose
  mean level is >=6 dB above the clip's median voiced level and whose median pitch is >=1.20x the median voiced pitch
  is an `emphasis` candidate, and >=3 voiced pulses of 60-300 ms separated by 50-350 ms gaps spanning 400-4000 ms with
  median pitch >=1.20x baseline form a `laughter` candidate (emphasis inside laughter is suppressed). Events record
  span, duration, peak/mean dB, median `pitch_hz` and flatness; transient events still win on overlap.
- **`tools/registry.py` + `agents/audio_analyst`:** `analyse_audio` also returns `laughter` and `emphases` counts; agent
  stats and the decision note include them. The `audio_events_valid` gate now validates all four event kinds
  (laughter 400-4000 ms, emphasis 150-2500 ms) under the same `max_event_share` cap; `agent.yaml`, `rules.yaml`,
  `skill.md` updated and `docs/AGENTS.md` regenerated. No new stage: prosody rides the cached `audio_events` stage.
Tests: `tests/test_audio_prosody.py` (4): a synthetic clip (120 Hz calm voice, four 260 Hz laughter pulses, calm again,
one loud 285 Hz run, plus a breath) yields exactly one laughter, one emphasis and one breath with the right spans and
pitches; steady tone, continuous noise and silence produce no prosody events; stage/tool counts; gate rejects an
over-long emphasis and a tampered laughter duration.

**Not verified / limits (laughter/emphasis):** verified only on synthetic harmonic tones in digital silence - no
listening test, no F1 on real labelled clips. Rhythmic syllabic speech, chanting or a singer can look like laughter
pulses (the >=1.20x pitch-vs-baseline guard only helps when the clip has a calm baseline voice); a merely raised voice
is flagged as emphasis whether or not it is semantically stressed; autocorrelation pitch can octave-error on noisy or
creaky voices; 32 ms framing inflates pulse durations by roughly one frame; candidates are not linked to transcript
words, and no downstream agent consumes them yet. Music section/downbeat detection remains the open audio_analyst item.

Audio Analyst Wave A breath/lip-smack detection (v0.5 plan section 4 audio_analyst - second slice) adds:
- **`media/audio_events.py`:** 32 ms frames on a 10 ms hop; frames above the 10th-percentile floor by >=6 dB and with
  spectral flatness >=0.30 are grouped (gaps up to 20 ms tolerated). Runs <=90 ms become `lip_smack` candidates and
  runs of 120-900 ms become `breath` candidates; longer noise runs are ignored. Each event records type, span,
  duration, peak dB and mean flatness; the report also carries counts, floor and loudness levels.
- **`analysis/pipeline.py`:** new cached stage `audio_events` (`STAGES["audio_events"]="1"`) writing
  `analysis/audio_events_<aid>.json`, run after classification inside the parallel analysis thread; missing audio
  writes a `provider: "none"` report. `analyse_audio` now runs `stage_audio`, `stage_classify` and
  `stage_audio_events`, returning `breaths` and `lip_smacks` (cached only when all three are cached).
- **`agents/audio_analyst`:** per-asset stats carry breath/lip-smack counts and a decision note reports the totals;
  new blocking gate `audio_events_valid` (rule `max_event_share: 0.25`) rejects missing reports, unknown event types,
  unsorted/out-of-clip spans, duration/flatness mismatches, out-of-range durations, count mismatches and events covering
  more than 25% of the audio. `agent.yaml`, `rules.yaml`, `skill.md` updated; `docs/AGENTS.md` regenerated.
Tests: `tests/test_audio_events.py` (3): synthetic 5 s clip with two voiced tones, a 300 ms noise breath in a pause and
a 20 ms click gets one breath and one lip-smack while steady tone, continuous noise and silence produce none; stage
persistence/cache/force and `analyse_audio` tool counts; gate passes the measured report and catches seeded defects
(unknown type, bad span, count mismatch, over-long breath, event share cap, missing report, empty scope skip).

**Not verified / limits (breath/lip-smack):** verified only on synthetic noise/click bursts in digital silence; no
listening test and no labelled-clip precision/recall. Unvoiced fricatives and plosives in real speech, breaths at a
low level or in room noise, and short non-speech noises can be misclassified as breath/lip-smack; runs longer than
900 ms are ignored; the detector is audio-only and not linked to transcript words or fine-cutter cuts, and breath
removal with room-tone fill (Wave B) is still open. Laughter/emphasis (energy+pitch) and music sections/downbeats
remain open audio_analyst items.

Audio Analyst Wave A classification (v0.5 plan section 4 audio_analyst - first slice) adds:
- **`media/audio_class.py`:** numpy-only spectral + envelope features per 1 s window (spectral flatness, spectral flux,
  2.5-8 Hz envelope modulation, autocorrelation periodicity, RMS dB), returning one of `speech` / `music` / `noise` /
  `silence`, normalised class scores, confidence, merged same-label segments, duration shares and mean confidence.
  Digital silence (< -50 dBFS) is `silence`; there is no trained model and no new dependency.
- **`analysis/pipeline.py`:** new cached stage `classify` (`STAGES["classify"]="1"`) writing
  `analysis/audio_class_<aid>.json`, run after the audio stage inside the parallel analysis thread; missing audio writes
  a `provider: "none"` report. `analyse_audio` now runs both `stage_audio` and `stage_classify` and returns
  `audio_classes`, `class_segments`, `class_confidence`, `class_provider` (cached only when both stages are cached).
- **`agents/audio_analyst`:** stats carry per-asset class shares, a decision note names the dominant class per asset,
  and a new blocking gate `audio_classification_valid` (rule `min_mean_confidence: 0.5`) rejects missing reports, bad
  window coverage/spans, labels that disagree with the measured scores, silence windows with scores, share mismatches
  and mean confidence below the rule. `agent.yaml`, `rules.yaml`, `skill.md` updated; `docs/AGENTS.md` regenerated.
Tests: `tests/test_audio_class.py` (3): synthetic 8 s speech/music/noise/silence clip labels all 8 windows correctly,
merges 4 segments and equal shares; stage persistence/cache/force, `analyse_audio` tool summary and manifest/rules
declaration; gate passes the measured report and catches seeded defects (wrong label, tampered shares, low confidence,
missing report, empty scope skip).

**Not verified / limits (audio classification):** verified only on synthetically generated speech-like formant
tones, a chord pad, white noise and digital silence; **no F1 on real labelled clips** (the plan's acceptance metric
still needs the golden set), and real speech with music beds, room noise, compression or quiet/ whispered speech is
untested. The heuristic can confuse rhythmic/percussive music with speech, sparse transient noise or crowd noise with
silence at window edges, and a fixed 1 s window blurs boundaries within the second; it classifies footage sources only
(role `music` assets still get beat detection only). Breath/lip-smack detection, laughter and emphasis (energy+pitch),
music section/downbeat detection remain open audio_analyst items.

Transcriber Wave A edge alignment (v0.5 plan section 4 transcriber - first slice) adds:
- **`media/align.py`:** 5 ms-grid energy VAD (adaptive dB threshold, ignores blips <25 ms and dips <20 ms) measures speech
  regions; `align_transcript()` snaps each word start/end to the nearest silence<->speech transition within 80 ms
  (minimum word 20 ms, overlap cap 40 ms) and reports `edges_snapped`, `words_shifted`, `median_shift_ms`,
  `max_shift_ms`, median boundary error before/after and words wholly in silence. This is **not acoustic phoneme
  forced alignment**: boundaries between contiguous words inside one speech run have no transition and stay as
  transcribed; placeholder transcripts and audio with <12 dB dynamic range are left unchanged.
- **`analysis/pipeline.py`:** new cached stage `align` (`STAGES["align"]="1"`), report `analysis/align_<aid>.json`,
  run after ASR inside the parallel analysis thread; `stage_asr` unmarks `align` when it writes or repairs a transcript,
  and moved edges unmark `diar` so speaker turns/labels are recomputed. The transcript import API also unmarks
  `align` and `diar` for the new text.
- **`tools/registry.py` + `agents/transcriber`:** new `align_words` tool (returns the persisted report); `transcribe`
  runs alignment after ASR and returns `aligned_edges`; the Transcriber agent calls `align_words` and notes snapped
  edges; new blocking gate `word_edges_aligned` (rule `max_edge_error_ms: 30`) fails when a word lies wholly in
  measured silence or the median pause-adjacent word-edge distance to a measured transition exceeds 30 ms, and skips
  placeholder transcripts / missing audio. `agent.yaml`, `rules.yaml`, `skill.md` updated; `docs/AGENTS.md`
  regenerated.
Tests: `tests/test_transcriber_align.py` (6): synthetic 5 ms-aligned speech bursts snap six edges from 50 ms median
error to <=5 ms while keeping speaker labels; an interior boundary in one speech run is left alone; placeholder and
steady-tone audio are untouched; `stage_align` persistence/cache and the `align_words` tool; `transcribe` tool aligns a
sidecar transcript; gate fails on unaligned/silent words and passes after alignment (plus skips).

**Not verified / limits (edge alignment):** verified only on synthetic tones in digital silence, not on real
faster-whisper output, room noise or music/coughs near a word (a loud non-speech sound within 80 ms could pull an
edge); it snaps only the outer edges next to pauses and cannot tighten boundaries between words in continuous speech;
the gate checks pause-adjacent edges and words in silence, not error against ground truth; the report's boundary
error is measured against the same energy VAD that drives alignment; the Kaggle job contract still transcribes
directly without the alignment stage; voice-activity-gated ASR and stronger diarisation remain open (per-word
confidence is surfaced in the Transcript tab and timeline; code-switch language ID and per-language WER are covered in
the top section).

Intake Wave A perception (v0.5 plan section 4 intake - first slice) adds:
- **`core/schemas.py` / `media/ingest.py`:** `MediaAsset` records `probe_version="2"`, `colour_primaries`,
  `colour_transfer`, `colour_space`, `bit_depth` (from ffprobe/pix_fmt) and `av_offset_ms` (audio stream start minus video
  stream start, source clock); `is_hdr` is true for PQ/HLG transfers or BT.2020 at >=10-bit. The fields are additive with
  defaults, so old project.json files and 1.7 plans open unchanged; a legacy `probe_version="1"` asset is re-probed in
  `build_derivatives` and `STAGES["derive"]` is bumped to `"2"` so the next analysis rebuilds its derivatives.
- **`media/hdr.py` + `media/ingest.py` + `render/ffmpeg_renderer.py`:** HDR sources are tone-mapped to BT.709 SDR
  (`zscale` linearise -> Hable `tonemap` -> BT.709) for the 720p proxy and thumbnail, and MP4 outputs carry bt709 colour
  tags with yuv420p pixels. The renderer applies the same chain to clips decoded from an HDR original (final export;
  preview reads the already SDR proxy) and tags its MP4 outputs bt709; v1.7 and v3 graphs share `_clip_io`.
- **`agents/intake`:** `probe_asset` returns the colour/clock fields; the health report notes HDR tone-mapping and an A/V
  start offset beyond `warn_av_offset_ms` (50 ms), with a renderer handoff. New `hdr_handled` gate fails if an HDR
  source's proxy is missing or not `bt709/bt709/yuv420p`; `agent.yaml` updated and `docs/AGENTS.md` regenerated;
  `cutcraft doctor` now checks the `zscale` and `tonemap` filters.
Tests: `tests/test_intake_hdr.py` (5): HLG probe metadata/bit-depth/offset; proxy tone-map tags + pixel change + gate
pass/fail; manifest/rules and SDR skip; legacy asset refresh; HDR final graph/render tone-map vs SDR proxy preview and
untouched SDR.

**Not verified / limits:** tone-mapping is verified on a synthetic HLG-tagged 10-bit clip, not an iPhone recording or a
real PQ/HDR10 clip; output is SDR 8-bit BT.709 only (no HDR output); tone-mapping needs FFmpeg `zscale`+`tonemap` (checked
by doctor, not available in every FFmpeg build); the A/V start offset is measured and reported (raw ffprobe stream start
difference) but not corrected in the renderer or used to shift source timestamps; legacy HDR projects need a re-analysis
(or force re-derive) to get metadata + a tone-mapped proxy, and final export only tone-maps when that metadata is present;
audio extraction + ASR still run serially after the proxy and hardware encoding is not added (rest of the intake upgrade);
other Wave A items (stronger diarisation, embeddings, landmarks/blink flags) remain open (visual active speaker, OCR,
saliency, code-switch language ID and VLM shot captions are covered in the top sections).

Intake Wave A parallel analysis (v0.5 plan section 4 intake) adds:
- **`media/ingest.py`:** `ensure_audio()` extracts only the 16 kHz mono WAV so ASR can start early;
  `build_derivatives(..., audio=...)` and `stage_derive(..., skip_audio=...)` keep the old combined behaviour by default
  and let the pipeline own the audio step.
- **`analysis/pipeline.py`:** `run_analysis()` extracts the WAV, then runs the audio features stage followed by ASR in a
  background thread while the main thread builds the proxy/thumbnail and runs scenes, faces, shots and colour. The
  background thread is joined before diarisation and any background exception is re-raised on the main thread. Manifest
  reads/marks/unmarks are guarded by the project lock so concurrent stage marks are not lost; `force=True` refreshes the
  WAV once before the thread starts (and rebuilds the proxy/thumbnail without a second WAV write).
Tests: `tests/test_intake_parallel.py` (2): an event barrier proving ASR starts before proxy derivation finishes (with
cached and forced re-runs plus manifest completeness), and background ASR failure propagation.

**Not verified / limits (parallel analysis):** overlap is per asset (assets are still analysed one at a time); verified
with a synthetic 1 s clip and a synchronous fake ASR, so no wall-clock speedup was measured with real faster-whisper on
the 60 s sample; the `IntakeAgent` / `derive_media` tool path still builds proxy, thumbnail and audio serially; hardware
encoding is not added yet; audio features and ASR share one background thread and run alongside the main-thread stages on
the same CPU.

Provider upgrades and model-tier conformance (v0.5 plan sections 3.4 / 6.1) add:
- **`brain/providers/base.py`:** `ToolCall`, `ToolTurn`, `ProviderUnsupported`, and three new `ModelProvider` methods:
  `chat_structured(system, user, schema) -> BaseModel`, `chat_tools(system, user, tools) -> ToolTurn` and
  `describe_frames(images, prompt) -> str`.
- **`brain/providers/openai_compat.py`:** `chat_structured` asks for strict `json_schema` output, falls back to JSON mode
  when the server rejects that field (400/422), and validates up to 3 attempts client-side; `chat_tools` sends standard
  function tools and parses `tool_calls` (string or object arguments; malformed arguments become `{}`); `describe_frames`
  sends a text prompt plus one or more images (local paths are inlined as base64 data URLs; http/data URLs pass through)
  and returns the model text. Returned calls are just requests - the caller still validates names/params against its
  registry and tool belt.
- **Per-role models (`config.py`):** `CUTCRAFT_LLM_DIRECTOR`, `CUTCRAFT_LLM_AGENT` and `CUTCRAFT_VLM` select the model per
  role (empty falls back to `CUTCRAFT_LLM_MODEL`); same endpoint/key/timeout. `get_provider(settings, role=...)` passes
  the role through: Director/worker planning use `director`, run-engine agent tasks use `agent`, future vision callers
  use `vision`.
- **`brain/providers/mock.py`:** raises `ProviderUnsupported` for structured output, tool calling and vision, so
  deterministic agents keep their fallback.
- **`brain/providers/conformance.py`:** probes structured output, native tool calling and vision (a generated 64x64
  PNG of a yellow circle on blue, answered with "yellow circle"; latency recorded), and `capabilities(rows)` maps results
  to feature flags (`json_choices`, `structured_output`, `native_tools`, `vision`, `valid_ops`, `revision`, `run_plan`)
  and one text tier: `unusable` / `basic` / `agent` / `director` (vision is independent). CLI `cutcraft conformance`
  prints `TIER:` plus the capabilities that passed. Tests: `tests/test_provider_conformance.py` (14).
- **Limits:** capabilities/tier are reported, not yet enforced inside the app (no automatic feature switching); the
  top sections now use `describe_frames` for per-shot VLM captions and OCR, but there is still no contact-sheet frame
  sampler, framing critique or Reviewer sight; per-role config shares one endpoint/key and has no per-role timeout; the
  new methods are tested only against a simulated OpenAI-compatible server, not a real model or VLM; no agent uses
  native tool calls yet.

Data model v3 (3.1, v0.5 plan section 5.2 / Appendix C - days 8-10) adds:
- **`core/schemas.py`**: `Keyframe` + `Ease` (`linear/ease_in/ease_out/ease_in_out/hold`), `Prop` (constant or strictly
  ordered, non-empty finite keyframes), `Transform` (normalised 0..1 position + keyframed scale/rotation/opacity),
  `Provenance` (actor/agent/run/rationale/confidence/user_touched), typed items (`ClipItem`, `CaptionItem`,
  `GraphicItem`, `SoundTrackItem`, `AdjustmentItem`), `Track` (kind-checked items, locked/muted), `Marker`, and
  `EditPlanV3` (`SCHEMA_VERSION_V3 = "3.1"`) with the six canonical tracks already used by locks: `titles`, `video`,
  `dialogue`, `captions`, `music`, `sfx`. Plan-level caption defaults and the audio mix stay at plan level. v3.1 adds:
  `ClipItem.volume` / `speed_curve` / `color_keys` keyframes (speed 0..4, `color_keys` limited to `ColorSpec` numeric
  fields); `Word.emphasis` / `emoji` for caption emphasis (defaults leave transcript words unchanged); explicit
  `CaptionItem.words` timing-order validation beside `style` override; `GraphicShape` and `GraphicItem.template` /
  `image_asset_id` / `shape` / `params` (keyframed) / `animation_ease`; `SoundTrackItem.volume` (keyframed),
  `ducking_depth_db` and ordered `ducking_envelope` (negative dB within -48..0) beside inherited fades/loop/mute;
  `AdjustmentItem.params` (float/int/str/bool), keyframed `keyframes` and ordered `curves` (`CurvePoint` 0..1).
  Strict models forbid extra fields; unique track/item/marker ids, keyframe/curve ordering, finite values, easing
  enum and defaults are validated.
- **`core/migrations.py`**: pure `migrate_plan_v3()` deep-copies its input and chains any 1.0-1.7 plan through the
  existing 1.x steps and `1.7 -> 3.0` (clips to the video track, overlays to titles, sounds to music/sfx by kind)
  then `3.0 -> 3.1` (adds the new v3.1 defaults to persisted 3.0 items), while any current 3.x plan returns unchanged.
  `legacy_from_v3()` returns the 1.7 compatibility view and refuses anything v1.7 cannot represent (markers,
  extra/locked/muted tracks, per-item provenance, transforms, volume/speed/colour/graphic/sound/ducking keyframes,
  graphic template/image/shape/params/ease, caption/audio-track items, adjustments) rather than dropping it; plans
  whose v3.1 fields are all defaults strip back to the exact 1.7 dump.
- **Generalised placement (`core/timebase.py`):** `layout_v3()` places items per track: the video track ripples like
  v1.7 `layout()` (clips back to back, transitions bounded by half the shorter neighbour; video-track adjustments keep
  their own times and do not move the cursor), while captions, graphics, sounds and adjustments are placed at their
  explicit timeline times. `prop_value()` evaluates constant or keyframed transform properties with
  linear/ease-in/ease-out/ease-in-out/hold (ease on the keyframe that starts the segment; times are item-local ms).
  `plan_duration_ms()` accepts both plan versions (for v3: the latest item end across all tracks). `Transform` validates
  non-empty, strictly ordered keyframes.
- **Track-aware ops (`core/ops_v3.py`):** `V3_REGISTRY` now has 13 ops - the 11 planned ops (`add_track`, `move_item`,
  `ripple_delete`, `roll_edit`, `slip_clip`, `slide_clip`, `set_keyframe`, `set_transform`, `add_graphic`,
  `add_caption_item`, `add_marker`) plus `add_lock`/`remove_lock` - with strict pydantic params, `execute_v3()`
  (validate -> apply on a copy -> mark provenance -> check locks for the AI -> revalidate + warnings). `EditPlanV3`
  enforces unique track/item/marker ids. `txn.find_lock_violations_v3` extends lock scopes to v3: per-clip `locked`,
  clip scope, track scope (any track id, items plus matching plan-level caption/audio settings), element scope
  (graphic/sound/caption/adjustment/marker), time-range scope across every track including newly placed items, and whole
  plan; the user is never blocked. `txn.execute_one()`/`execute_batch()` are the unified dispatch: v3 plans route v3 ops
  through `execute_v3` and legacy ops through a lossless bridge; both are used by the API, agent tools and the run engine.
  Tests: `tests/test_ops_v3.py` and `tests/test_r12_ops_locks.py` (lock matrix, provenance, undo/redo, deterministic split ids).
- **v3 renderer (`render/ffmpeg_renderer.py`, `render/captions_ass.py`, `core/timebase.py`):** `build_graph` and `render`
  accept `EditPlanV3`; `plan_hash` hashes v3 content (ids/provenance/revision/warnings/locks/title/story/markers excluded,
  `word_fixes` included). The main video track (id `video`, else the first video track) ripples exactly like v1.7; extra
  video tracks are full-canvas layers composited over it (`overlay`, alpha, `scale`/`rotate`/`x`/`y`/`opacity` via
  expressions, constant or keyframed with linear/ease/hold). `ClipItem.color_keys` (exposure/contrast/saturation/temperature)
  render as per-frame `eq`/`colorbalance` expressions (`eval=frame`) so grades ramp across a clip. `AdjustmentItem` renders
  `effect="grade"` (exposure/brightness, contrast, saturation, temperature) over the composited picture between its times;
  V1 is black-padded when another track overhangs it. Sounds on `audio`/`music`/`sfx` tracks mix through the existing
  music-bed/ducking path (`music` track kind enables ducking for items with `ducking=True`); extra video track audio mixes
  free at full level. `captions_ass.build_ass_v3` renders explicit `CaptionItem`s on caption tracks (per-item `style` gets
  its own full ASS style line; `CaptionItem.words` render as per-word karaoke) or, when no caption items exist, transcript
  words mapped by `timeline_words_v3` (main video track; muted caption track suppresses them), plus `GraphicItem`s on
  non-muted graphics tracks. Tests: `tests/test_render_v3.py` (10): migrated plan graph/ASS equality, rendered picture
  SSIM >= 0.999 and decoded audio residual <= -50 dB vs legacy, caption style/mute rules, extra track keyframed
  transform/rotation/opacity + grade adjustment, colour keyframes, caption word karaoke, run_qc v3 acceptance, V1 overhang
  padding, unsupported adjustment failure, empty timeline rejection.
- **Runtime switch behind `CUTCRAFT_PLAN_V3=1` (plan 5.4; `config.py`, `.env.example`, `core/store.py`,
  `worker/runner.py`, `tools/registry.py`, `qa/suite.py`):** `Settings.plan_v3` is env-only (default off). With the flag
  off nothing changes: `Project.plan()` still reads/persists 1.7 `EditPlan`. With the flag on, the first `plan()` read of a
  1.7 file migrates it to the current v3 schema (3.1) via `migrate_plan_v3()`, backs it up once to `editplan.pre-3.0.bak.json`, persists the v3
  file and returns the lossless 1.7 compatibility view; `Project.plan_v3()` loads/migrates v3 directly. `commit_plan()`
  given a legacy `EditPlan` while the flag is on stores a v3 snapshot (history too) and still returns the 1.7 view so
  existing callers/API/planner/ops/agents are unchanged; undo/redo restores full v3 snapshots and keeps `editplan.json`
  on 3.1 while the flag is on. The worker render job and the `render_video` tool render `plan_v3()` through the v3
  compositor when the flag is on; QA baseline matching accepts both 1.7 and migrated-v3 `plan_hash` values. With the flag
  off, a stored v3 project still opens through the 1.7 view and is not downgraded on read. `import_archive` also accepts
  `editplan.pre-*.bak.json` migration backups so archived projects stay importable. Tests: `tests/test_store_v3.py` (4):
  flag-on migration/backup/round-trip/undo/redo/flag-off read + archive import with backup, v3-only plan refusal in legacy
  view, runner/tool render routing both flag states, v3 render hash in QA baseline.

**Not verified / limits:** the runtime switch covers persistence and render routing behind `CUTCRAFT_PLAN_V3=1`; v3 plans are
now editable through unified dispatch so the API, agent tools, worker and engine can run both legacy and v3 ops on v3 plans
with lock enforcement. Remaining: the planner/QC/UI still primarily read the 1.7 compatibility view (`Project.plan()` raises
`ValueError` for v3-only content such as markers, extra/muted/locked tracks, transforms, per-item provenance, caption/
audio-track items, adjustments — such projects are edited via `plan_v3()`); the flag is not yet removable; QC (`run_qc`)
now accepts `EditPlanV3` directly (legacy view used only as a fallback for v3-only plans). New schema keyframes consumed
by the renderer: `ClipItem.color_keys` (exposure/contrast/saturation/temperature) and `CaptionItem.words` (per-word karaoke);
speed keyframes, graphic template `params`, sound ducking envelope, adjustment keyframes/curves and other effects are not
yet rendered (`AdjustmentItem` still only `grade`). Migrated plans don't auto-produce `CaptionItem`s, and graphics remain
ASS text/boxes (no image/shape/template rendering).
parity is asserted as decoded PCM residual (measured ~-67 dB relative, max sample diff 47) alongside exact graph equality,
not bit-exact null; the v3.1 schema fields (volume/speed/graphic/adjustment keyframes, sound ducking envelope, graphic
template/image/shape/params, curves, caption emphasis/emoji) are persisted, validated and migrated but `ClipItem.color_keys`
(exposure/contrast/saturation/temperature) and `CaptionItem.words` are now consumed by the renderer; `set_keyframe` still
covers only the five `ClipItem` transform properties and `AdjustmentItem` still renders only `grade`; rotation uses a fixed
diagonal bounding box and opacity keyframes use `geq`; `AdjustmentItem` only supports `grade` on video/graphics tracks
(already applied before ASS captions/graphics; audio adjustments and other effects raise `ValueError`); extra video track
audio has no ducking/track-level gain; v3 timeline length can exceed the video track and V1 is padded with black frames;
extra/non-canonical track ids cannot be targeted by `ScopeRef.track` yet (canonical six
only; whole/element/clip/range locks and `Track.locked` apply).

**Verified on Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only:** `pytest -m "not determinism"` = **456 passed,
1 skipped, 2 deselected** (no failures this run); an earlier full run hit an intermittent `RuntimeError: cannot join
thread before it is started` in `Director.wait_idle` (also seen once in `test_unfixable_failure_is_reported_honestly_and_never_loops`)
- `on_finished` now appends and starts the repair thread under a lock and `wait_idle` snapshots it under the same
  lock, and the affected e2e test passed in the rerun;
`pytest -m determinism` = **2 passed, 1 skipped**; `cutcraft doctor` = **17 agents, 0 degraded** (now also checks
`zscale` and `tonemap` filters, both present); code graph refreshed (`graphify update .`): 3501 nodes, 11766 edges,
173 communities.
A real-model probe (`llama3.1:8b` via Ollama, CPU) read the Media Brief and returned a valid 5-beat story in 230 s;
a second read Media Brief + Treatment in 158 s; a third read Media Brief + Treatment + Playbook (3,103 chars) in 201 s;
a fourth read those plus the real workspace's Style Memory (808 chars) and returned 5 real candidate ids in 141 s.
The Reviewer scored an existing real render (real QA report, 238 s project) **4.62/5 (strong)** with hook 3, clarity 4,
pacing 5, visuals 5, audio 5 (-13.7 LUFS, -1.5 dBTP), captions 5, fit 5, brand/safety 5.

Tool-using agent loop (v0.5 plan section 3.3, Explore) adds:
- **`agents/loop.py:tool_choice`**: charter (manifest) + skill pack + the agent's playbook slice + rules + **its own tool
  schemas** (from the pydantic models behind the tools, `*` = required, capped at 6,000 chars) in one system prompt, then a
  JSON step protocol: `{"tool": name, "params": {...}}` inspects, a JSON object without `tool` is the answer. Read tools
  come from the agent's own belt, so a tool outside it is refused and the refusal is fed back. Caps: 8 steps by default
  (clamped to 0-12), the last 4 tool results and 12,000 chars of state resent per step, each result truncated, a repeated
  identical call stops the loop, and the last step is always a forced answer ("budget exhausted: answer with what you
  already have"). Wall clock is the task deadline (`ctx.check_cancel`), and task timeout still
  retries with the deterministic fallback. `max_steps=0` is the same seam with no tools (one answer), for an agent whose
  state already holds every measurement it needs.
- **Audit:** every tool call and its (truncated) result becomes a decision note, so the call trail lands in the task
  result, the `task.done` event and the UI's Why? panel, and replays unchanged. Playbook versions are recorded the same way.
- **One seam, one consumer:** `agents/reasoning.py:llm_choice` was deleted, so the colorist's look choice is the only
  reasoning step in the codebase and runs through `tool_choice` in `max_steps=0` mode. Measured, not assumed - see the
  probes below: with 2 inspection steps the 8B model spent 71 s reading colour and then refused to decide.
- **Safety unchanged:** the loop offers read tools only. Ops still come back from the agent and go through
  `execute_batch` on a copy, then the gates, inside the engine - so a model cannot commit around the gate runner.
  Tests: `tests/test_agent_loop.py`.

**Not verified / limits:** no native tool calling (JSON step protocol through `chat_json`); no mutating calls inside the
loop and therefore no in-loop simulate-and-adjust - the plan's steps 3-4 happen once, in the engine after the agent
returns, so a model cannot iterate on a trial diff; no agent needs inspection today (every reasoning state is preloaded),
so the loop's inspection mode is unit-tested but not on a production path - that changes with vision (plan 3.4, deferred);
a model that calls an expensive cached tool (`detect_scenes`, `detect_faces`) would pay its cost, bounded only by the task
deadline; tokens are bounded by characters, not counted.
Real-model probes (`llama3.1:8b` via Ollama, CPU, project `proj_6ab4b3c2`, 5 clips): inspection mode at 2 steps - 71 s,
two tool calls (both accepted, real colour), then no decision, so the deterministic grade ran; single-answer mode - 17 s
returned `{"look": "none"}` with a reason for a brief with no look, and 21 s chose `'luxury'` at 80% for "an expensive
watch commercial shot at night" and applied it to all 5 clips; with the provider unreachable (a model name that is not
pulled) the colorist still graded 5 clips deterministically in 4 s, which is the loop's failure path in a real run.

Learning flywheel / style memory (v0.5 plan section 3.8) adds:
- **`learning.py`: one derived `profile.json` at the workspace root** (not a project schema, so no `SCHEMA_VERSION`
  bump): it reads every project's `history/index.json` + `oplog.jsonl` and counts AI revisions, human edits that followed
  them, reverts, restores, the op a human applied right after an AI revision (`corrections`), free-text feedback the
  planner committed, and the human's latest revision per project (caption preset/off, non-`none` colour looks, music
  present/absent, stated target duration). Rebuilt from the records on demand (`build`, `refresh`); a missing or corrupt
  file is just regenerated, never migrated.
- **Style memory in prompts:** `learning.notes()` renders at most 1,500 chars of measured facts (ratio of human edits to AI
  revisions, recurring corrections, captions/looks/music counts, typical target, last three feedback lines) with an
  explicit "facts, not instructions; follow only when the brief is silent" frame. The story model gets it through the
  planner payload (`style_memory`) and `provenance["style_memory"]` says `used`/`empty`; every reasoning agent gets it in
  `tool_choice`'s system prompt (a broken profile is swallowed and never fails an edit). Nothing is applied silently and
  no timestamp/id/path is ever taken from the profile.
- **Visible:** `GET /api/profile` rebuilds and returns the profile plus those notes.

**Not verified / limits:** this is a per-workspace memory, not a per-OS-user identity; playbook/default *mining* from the
counters (plan 3.8 item 2) is not implemented - the profile is the data such a miner would read; the preference-dataset
export/fine-tune (item 4) is deferred because it needs explicit opt-in; no UI panel (like the treatment panel); the
counters are only as good as what is already logged - free-text feedback appears when the planner records it (a plain
manual op carries its tool/params, not a sentence), and a project whose history predates this build contributes no
corrections until a human edit follows an AI revision. Read-only measured on the real workspace: 3 projects, 38 AI
revisions, 29 human edits (0.76 per AI revision), 0 reverts, corrections `set_caption_style x2`, `add_sound/set_audio_mix/
update_overlay/set_crop x1`, captions `pop x2`, look `moody x1`, three real feedback lines - so the block is populated in a
real workspace, and `llama3.1:8b` read the 808-char block with the media brief, treatment and playbook and returned a
valid selection of 5 real candidate ids in 141 s. It has not been A/B-measured (same brief with and without the block),
so its effect on choices is unproven.

Reviewer (v0.5 plan section 3.6, Critique) adds:
- **`brain/reviewer.py`: a 0-5 scorecard from measured facts** on eight dimensions - hook (the opening clip's measured hook
  score, anchored at the coarse values the scorer actually produces), clarity (content requirements + transcript state),
  pacing (median/longest clip and total vs target), visuals (QC picture checks, colour requirements, perceptual checks),
  audio (loudness/true peak, QC audio checks, beat alignment), captions (caption and graphics checks), fit (duration, music
  ask) and brand/safety (lock/scope checks, the regression guard). Half points; the report's score is their mean with a
  `strong/good/fair/weak` grade. Nothing absent is guessed - an unmeasured dimension says so.
- **Defects mapped to agents** (`{dimension, agent, change_type, evidence}`): from QA's already-validated repair mappings,
  plus a measured weak opening (< 0.31 -> story_editor `content.hook`), a placeholder transcript (transcriber, no automatic
  fix) and unverified MUST requirements (their owner). Defects are advisory; automatic repairs still come only from QA's
  measured requirement checks.
- **Saved and visible:** `reports/review_<render>.json` next to the QA report, a decision note in the QA task
  (`review: 4.6/5 (strong); weakest hook 3.0, clarity 4.0`) and `GET /api/projects/{pid}/review` for the latest scorecard.
- **Improve loop (bounded):** a repair run records the score it started from; when the next cycle's score did not rise,
  `Director` refuses another render and emits `run.repair_stopped` with `prev -> now` (the plan's "stop when the score does
  not rise"). `run.repair_started` now carries the score. Tests: `tests/test_reviewer.py`.

**Not verified / limits:** no vision or contact sheets, no model judge and no calibration against human ratings - the
scores are rubric anchors over measurements, not taste; defects are advisory and never trigger extra passes on their own;
hook anchors are calibrated only against the discrete scores real candidates produce (0.12/0.25/0.37/0.5/0.75); clarity
falls back to 4 (real transcript) or 2 (placeholder) when no content requirement exists; the no-gain stop starts from the
second repair cycle, and a failed MUST can remain after it (the reason is emitted, then the user decides). A subjective
score is not a safe reason to auto-revert an edit, so only the measured baseline regression guard still reverts scope
damage; plan-time variants (plan 3.6) are not implemented.

Playbooks (v0.5 plan section 3.2, craft knowledge) adds:
- **`cutcraft/playbooks/*.yaml`: editorial knowledge as versioned data** - `id`, `version`, `agent`, `evidence`
  (`heuristic` unless backed by collected data), principles, decision rules (`trigger` -> `do`, where the trigger must
  name something the tools can measure), anti-patterns, rubric items and worked examples. Initial set: `hook_craft` and
  `story_structure` (story_editor), `colour` (colorist) - the craft areas with a model consumer today.
- **Capped retrieval** (`brain/playbooks.py`): `for_agent(agent, max_chars=6000)` selects only that agent's files in
  filename order (deterministic), renders them compactly, parses once per process, and truncates to the cap (~1.5k
  tokens, the plan's 1.5-2k budget). It returns `refs` (`id@version`).
- **Both model consumers read it:** the story prompt gains a PLAYBOOK block and the plan provenance records
  `playbooks: hook_craft@1, ...`; `agents/loop.tool_choice` adds the agent's playbook to its system prompt and appends
  `playbook: <id@version>` to the agent's decision notes, so the run record names the version used. Tests:
  `tests/test_playbooks.py`.

**Not verified / limits:** only 3 of the plan's ~20 craft areas exist; selection is by agent only (platform, genre and
language filters wait for a call site that knows them); playbook content is heuristic craft, not A/B validated on a
golden set (that authoring/validation workstream is not done); no provider prompt caching, so the block is resent each
call (201 s on CPU with a 4-minute source); a single playbook larger than the cap would be cut mid-rule (not reachable
with the current set).

Edit Treatment (v0.5 plan section 3.1, Plan) adds:
- **`brain/treatment.py`: the saved plan behind an edit** - five beats (`hook/setup/body/payoff/close`) each with a goal
  and a shortlist of candidate ids, pacing per beat from the brief's style, measured coverage (angles, shot types, face
  provider, loudness range, outline length), direction for captions/graphics/sound/colour, the specialists the request
  asks for, and the measured risks (Media Brief flags plus weak hook, thin material, no candidates). Code writes it from
  measurements and the brief; the story model executes it and still chooses the final moments.
- **Saved as `treatment.json` in the project** (`load_treatment`/`save_treatment`, schema-gated; no migration needed as
  it is a new file, not a persisted field). Reused only when the request, target and aspect are unchanged; a stale pool
  is advisory because candidate ids are re-ranked per analysis. `GET/PUT /api/projects/{pid}/treatment` lets the user
  read and edit the plan (the project id always comes from the path).
- **The Master schedules from it:** specialists named by the treatment (`graphics_designer`, `sound_designer`) are added
  to the create run in canonical order with the existing single-writer bridges, and `notes_for_ui` records the beat/risk
  counts. `planner.plan_story` hands the treatment to `select_story` (prompt block in `openai_compat.py`) and records
  `built`/`reused` in provenance. Tests: `tests/test_treatment.py`.

**Not verified / limits:** pacing and direction are style heuristics, not learned; beat pools are score-ranked, not
semantic; only the two existing optional specialists can be added by a treatment; the treatment is identified by the
request string, so editing the request field makes it a different plan (and it will be rebuilt). A create run before
analysis has no candidates, so the Master schedules nothing and the story step writes the treatment afterwards.

Media Brief (v0.5 plan section 3.1, Perceive) adds:
- **`brain/media_brief.py`: one compact measured outline of the footage.** Built on demand from cached analysis (no new
  stage, no cache to invalidate): per source, whether the transcript is real/placeholder/missing, speaker talk share,
  a 24-bucket loudness curve, shot-type counts, fire share of silence; a timed outline of what is said (pause- and
  length-split, per-word speaker labels); the music assets with their measured BPM; and quality flags (placeholder ASR,
  no speaker separation, no real face detector, crushed/blown shots, quiet source, silence-heavy source, music with no
  pulse). Nothing absent is guessed - a missing measurement becomes a flag.
- **The story model reads it before it picks beats** (`planner.plan_story` -> `select_story`, prompt in
  `brain/providers/openai_compat.py`); the plan provenance records how many sources/outline items/flags were supplied.
  Drill-down stays with the existing `get_transcript`, `get_shots`, `get_speakers` tools. Tests:
  `tests/test_media_brief.py` (shape, ordering, prompt cap, placeholder handling, wiring).

**Not verified / limits:** the outline splits on pauses and length, not on meaning - it is an index of what is said
where, not a topic model; the 40-item / 4,000-character cap means a one-hour source is summarised by its opening and by
whatever fits, not evenly; flags use the colorist's exposure band and a -45 dB quiet threshold, and shot labels are
"unknown" without a real face detector. Prompt growth on CPU costs time: the 4-minute source above took 230 s end to end
with `llama3.1:8b` (model latency, not analysis). Vision, playbooks, Reviewer and Parts B/C of the v0.5 plan are not
implemented.

Intent v2 (v0.5 plan section 3.5) adds:
- **One duration parser** (`core/duration.py`, used by create intent, revision intent and the Brief): digits and word
  numbers, `mm:ss` / `h:mm:ss` (not when it reads as a position: "from 1:15"), compound forms ("1 minute 15", "one and a
  half minutes"), ranges ("20-30s", "between 20 and 30 seconds" -> midpoint target + upper max), caps ("under 45 seconds",
  "don't make it longer than 30 seconds") and "about" / "at least". Tests: `tests/test_intent_v2.py`.
- **Negation-aware sanity pass** (`intent/revision._sanitize`): "don't use music" now means music off (it used to add
  music), "do not add captions" means captions off, "don't make the captions bigger, just make them yellow" drops only
  the size step, and a model-proposed change that contradicts a stated "don't" is dropped with a visible note. The
  rules were fixed at the source too, so the optional model pass starts from a correct base.
- **Vague taste becomes concrete moves** (`intent/revision._taste_moves`): "make it more energetic" -> tighter pacing,
  punch-ins, a louder music bed and a punchier caption style (inverse for "too energetic" / "calmer"); an explicit
  pacing ask wins, and the reading is recorded in the intent's assumptions.
- **Transcript references** (`intent/scope.resolve_text`): "where I talk about taxes" resolves to the clips containing
  that spoken phrase from the word-timed transcript; a named topic that is not found asks instead of applying a
  whole-video change.

**Not verified / limits:** the parser is English (plus "a minute" forms); a colon value after "edit at" is still read as a
duration; the negation pass covers captions, music, caption size, pacing, loudness and the hook, not every parameter;
topic references need a real (non-placeholder) word-timed transcript and match words literally (no stemming/synonyms).
Parts B (tools) and C (studio) of the v0.5 plan are not implemented.

# Status (v0.8.0 - Phase 3 complete: colour, graphics, motion, dialogue, sound design)

See `docs/PHASE3.md` for what exists, the evidence and the limits.

**Verified on Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only, with the real libraries:** `pytest -m "not determinism"`
= **316 passed, 1 skipped, 2 deselected** (the skip is the headless-browser UI test without Playwright); `pytest -m determinism` = **2 passed, 1 skipped**.
`cutcraft doctor` passes: **17 agents loaded and validated, 0 degraded** (the new `colorist`, `motion_editor`,
`graphics_designer`, `dialogue_engineer` and `sound_designer` manifests, their ops/tools/gates and the 1.7 schema all
validate).
The Phase 3 slices add:
- **Colour** (`colorist`): per-shot sRGB means measured from 2 fps / 160x90 frames, a conservative correction toward a
  neutral target, named looks at limited intensity, and renderer `eq`/`colorbalance`; schema 1.4, `set_color`, gates for
  shot match, skin (when a real face detector ran), exposure, product reference, legal range and locks.
- **Graphics** (`graphics_designer`): a project **brand kit** (`GET/PUT /api/projects/{pid}/brand`) and titles/lower
  thirds placed clear of captions and measured faces, with ASS position/size/colour/font/animation; schema 1.5, gates
  for legibility, dwell, collision, contrast, brand conformance and locks.
- **Motion** (`motion_editor`): speed changes and stepped two-half speed ramps within bounded limits; `set_speed` /
  `set_speed_ramp`, renderer speed already syncs picture and audio.
- **Dialogue** (`dialogue_engineer`): measured hum/hiss/rumble/click detection, a fixed ordered FFmpeg chain on the clip,
  bounded level matching, and before/after measurements on the 16 kHz derivative; schema 1.6, `set_audio_chain`, gates
  for noise floor, over-processing, level spread, clipping and locks.
- **Sound design** (`sound_designer`): built-in synthesised effects (nothing fetched) on the cuts and payoff, density
  limited, snapped to the measured beat grid (risers by their end), and a music-bed section start + fade-in; schema 1.7,
  `make_sfx`, gates for music duration, density, licence, beat alignment and locks.
- **QA**: colour match/exposure and graphics safe-zone checks in the ledger; the Director/scheduler routes the five new
  change types, the create template runs motion, colour and dialogue, and graphics/sound design stay opt-in.
- **Revision intent from a model** (`brain/providers/*.interpret_revision`, wired in `orchestrator/director.py`): a
  free-form request is also shown to the configured LLM, which may add directives drawn only from the supported change
  types. The regex pass still runs first and wins on a conflict; unknown change types and non-scalar params are dropped
  with a visible note, and the offline/mock provider returns nothing, so behaviour without a model is unchanged. The
  same model pass now runs on create requests (finishing choices only: look, ramp, title, cleanup, captions, framing).
- **Brain-managed scheduling** (`brain/providers/*.plan_run`, `orchestrator/master._model_schedule`): the configured LLM
  may name the specialists a request needs. The Master drops unknown names, restores the canonical order, and unions the
  proposal over what the directives already require (revise) or over the core template, optionally dropping the motion /
  colour / dialogue steps and adding graphics or sound design (create); a dropped step's dependencies expand to its own,
  so the single-writer ordering always validates. The choice is recorded in the run's notes.
- **Reasoning colorist** (`agents/loop.tool_choice`, `agents/colorist` now `kind: hybrid` / `resource_class: llm`):
  when nobody requested a look, the colorist shows the model its skill pack, rules, brief and measured per-clip colour and
  may take one validated look + intensity from it. Directives and the brief's own words still win, unknown looks are
  refused, and on a fallback attempt (or with no model) the deterministic correction runs unchanged. The generic
  `tool_choice` loop is the reusable seam; graphics/sound design are not converted yet.

**Not verified:** the colour model is a prediction from full-frame 160x90 means (no vectorscope, LUT files, input
transform or masks; skin needs a real face detector; the product reference has no UI/prose path and the agent does not
auto-reduce look intensity), graphics zones are estimated ASS anchors (no crop/zoom/text-height model; no logos/stickers),
speed ramps are stepped (no interpolation, no freeze frames), dialogue/sound criteria are measured on synthetic golden
signals (not the plan's golden sets), effects are the built-in palette only, and looping music keeps its loop seam
because no crossfade is built. The model passes (intent, scheduling, colorist choice) are tested against fake providers,
not a real one; the model can only add specialists and validated symbolic choices, never remove what a directive requires
or supply timestamps, and scheduling drops are limited to the create template's optional finishing steps. All of it is
Windows-only so far.

# Status (v0.7.0 - Phase 2 complete: framing, beats, speakers, shots, multicam, picture check, stabilisation)

See `docs/PHASE2.md` for what exists, the evidence and the limits.

**Verified on Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only, with the real libraries:** `pytest -m "not determinism"`
= **250 passed, 1 skipped, 2 deselected** (the headless-browser UI test skips without Playwright), and
`pytest -m determinism` = **2 passed, 1 skipped**.
`cutcraft doctor` passes: **12 agents loaded and validated, 0 degraded** (the new `assembler` manifest, the
`sync_cameras`/`get_multicam`/`estimate_shake` tools, the `set_clip_source` op and the new gates all validate).
The Phase 2 slices add:
- subject/face tracks (YuNet when `CUTCRAFT_FACE_MODEL` is set, else a motion-centroid fallback), a Framer agent, animated
  crop paths in the renderer, schema 1.3, and `framing.auto` / `framing.focus` as supported change types;
- crop-only **stabilisation**: `estimate_shake` reads the measured shot motion, and a shaky clip gets a wider smoothing
  window plus a dead zone, so the virtual camera glides instead of chasing jitter (no frame warping);
- a numpy-only music beat grid (spectral-flux onsets, autocorrelation tempo, DP tracking) measured into
  `analysis/beats_<asset>.json`, and hard cuts moved onto that pulse inside measured silence (`timing.beat_sync`: 40 ms
  budget, 80 ms reach, never through speech);
- measured speaker turns (`media/diarisation.py`: MFCC speech runs, agglomerative clustering, speaker count from a merge
  jump) persisted as `analysis/diar_<asset>.json` and labelled onto every `Word.speaker`; `tighten_silences` keeps a
  natural pause at a speaker change (`turn_keep_ms` 220), and the Framer follows the speaker's face track when the
  footage shows which face is talking;
- per-shot labels (`close_up`/`medium`/`wide`/`b_roll` from the face size) and quality scores (`media/shots.py`:
  Laplacian-variance sharpness, mean-luma exposure, frame-change motion, high-frequency noise) persisted as
  `analysis/shots_<asset>.json`; `visual_analyst` v0.4 gates that labels and scores exist and captions shots when a
  vision model is configured;
- **multicam**: angles aligned by log-RMS audio-envelope cross-correlation (`media/multicam.py`, `analysis/multicam.json`),
  a per-camera speaker-to-face mapping, and the deterministic **Assembler** agent switching whole clips with
  `set_clip_source` on the speaker's turn (gates: sync confidence >= 0.6, switch within 700 ms of a measured turn). It is
  scheduled only when the project has more than one footage asset;
- a **perceptual picture check** in the QA report (`qa/perceptual.py`): subject-in-picture (98%) and captions off the
  face (5%) are measured, while the two taste checks are honestly `unverified` (no vision-language model); advisory only;
- **range renders** (`start_ms`/`end_ms`, QA skipped) and a real **preview/final parity** test (SSIM 0.9967 vs the 0.95
  threshold).

**Fixed while making the suite green on Windows (real bugs, not test-only):** temp archives were created with
`tempfile.mkstemp` and never closed, so export/import kept the file locked (bg cleanup raised `PermissionError`);
the task-timeout message now says "timed out" as the test and the scheduler intend; the SIGKILL test uses
`Popen.kill()` (Windows has no `signal.SIGKILL`).

**Fixed after a real re-analysis stalled (v0.6.0):** faster-whisper can end a word late, across a pause ("cinematic"
136.8-141.1 s and "version" 183.7-187.4 s in the 4-minute test source). The transcriber's `word_timing_sane` gate then
fails, and every retry re-reads the same cached transcript, so the run stops in `awaiting_user`. ASR now ends such a word
where a detected silence starts (`asr/base.py:repair_word_timings`, called in `stage_asr` for new transcripts and
upgrading a cached one in place, so no re-transcription). The Queue panel now shows the blocked step with
Retry / Skip and continue in the run header, including after a reload, instead of a bare "Waiting for you".
`tests/test_pipeline.py` covers the repair and the cached upgrade.

**Not verified:** real YuNet detection or subject-in-frame on real footage (no model is bundled and the demo is a test
pattern; tests use synthetic tracks), real speech recognition, real LLM, GPU, very long sources. A render whose audio is
perfectly silent still fails inside `loudnorm` (NaN) - a pre-existing renderer limit, documented in `docs/PHASE2.md`.
The plan's Phase 2
exit criterion "beat error <= 40 ms" is measured on **synthetic click tracks and a synthetic cut plan** (60-200 BPM,
worst case 9 ms; cuts 50-110 ms off moved to 0 ms) - not yet on the plan's golden music set. Beat sync covers hard
cuts only: soft transitions and SFX/music-section placement are not aligned (no `sound_designer` yet), and a beat that
falls inside speech is honestly left unaligned.
**Diarisation is verified only on synthetic formant voices** (two alternating voices -> `S1,S2` with correct turns and
word labels; one voice with different vowels, breaths and seeds -> `S1`, so a monologue is never split). Real podcast
audio, overlapping speech, crosstalk and reverb are unverified, and the plan's "podcast set switches on turns, no
robotic pauses" exit criterion has **no golden podcast set here** - the turn-aware pause (220 ms each side, >= 300 ms on
the timeline) is checked on a synthetic conversation and the timeline gate. Active-speaker framing is still geometric: a
static two-shot where both faces are always visible falls back to the dominant subject and is reported as ambiguous;
the top section now measures visual active speaker from mouth motion, but the Framer/Assembler do not consume it yet.
**Shot quality is a proxy, not calibrated**: sharpness/exposure/motion/noise are measured on a 160x90 grey decode, their
absolute values are scale-dependent, and the label/quality gates are exercised on a synthetic two-shot video plus the
demo pattern - not on real footage with a YuNet model. Shot types are `unknown` under the motion fallback (no model).
VLM keyframe descriptions need a VLM provider, which does not exist here.
**Multicam is verified on synthetic audio only** (non-periodic bursts offset by 1.5 s, 1500 +/- 100 ms detected): real
camera audio, separate microphones, drift and 3+ camera chaining are unverified. The Assembler switches whole existing
clips at cut boundaries (never makes a cut), a wide two-shot holds the current angle (no lip reading), and candidates
come from the reference camera only.
**The perceptual reviewer is advisory geometry, not taste**: the VLM checks are `unverified`. Preview/final parity is one
SSIM measurement on one synthetic plan; range renders skip QA by design.
**Stabilisation is crop-only** (wider smoothing + dead zone from a 160x90 frame-change proxy, threshold 0.02): no
`vidstab`, no warping/rotation correction, and the threshold is untested on real handheld footage.

# Status (v0.5.0 - Phase 1: intent, requirements, QA with repair, re-edit, versions)

See `docs/PHASE1.md` for what exists, the evidence and the limits.

**Verified in the build sandbox** (Linux, FFmpeg 6.1, 1 CPU core): all Phase 0 suites after the Phase 1 changes (engine 38, core 10, projects 15, pipeline 10, render/API 16, provider conformance 9, ASR 1, Phase 0 e2e 11 + 2 determinism),
and the Phase 1 suites (77 unit/API tests, 11 end-to-end tests on real renders, 1 headless-browser test). Each e2e test passed against the final code; they ran in batches (each batch builds its own project), not as one single invocation.
**Important caveat:** the sandbox had no network, so pydantic, FastAPI, Starlette, httpx, uvicorn and pytest were replaced by small stand-ins written for the build. They reproduce the behaviour this code uses, but they are not the real libraries.
Please run the real suite on your machine (`pip install -e ".[dev]" && pytest -m "not determinism"`, then `pytest -m determinism`) and report anything that differs - the likeliest sources are pydantic coercion/strictness details and Starlette response/Range handling.
**Not verified:** any real LLM (intent refinement and the story planner against Ollama/llama.cpp/vLLM), real speech recognition accuracy (use `cutcraft eval-asr` on your footage), GPU, Windows, Firefox/Safari/touch, projects with many clips or long sources, multi-core parallelism.
**Known limits:** content requirements are keyword matches, not semantic understanding; the visual regression check is a heuristic; the repair loop covers duration, loudness/true peak, caption readability, missing/excluded phrases, tiny fragments, captions/music toggles - everything else is reported, not repaired;
the Master schedules from a fixed change-type table (no model-made plans); many request kinds are recognised but unavailable until their agent exists (framing, colour, graphics, sfx, voice cleanup, VFX, translation, variants).
**Watch item (from Phase 0):** two determinism checks once failed in a full run on another machine; they passed here, including after the Phase 1 changes. Keep running `pytest -m determinism`.

# Status (v0.4.0 - Phase 0: agent platform skeleton)

## Phase 0 - what is verified and what is not
Verified (see docs/PHASE0.md for the criteria): identical plan AND byte-identical render vs v0.2; event replay == state (Python and the browser's JS reducer); SIGKILL recovery;
tool-belt/op/lock enforcement; gates with retry, fallback, timeout, cancel, pause, approval before/after, per-task revert; Last-Event-ID resume; the Queue panel driven live in a real browser (watch, approve, cancel, reload-replay).
**Watch item:** one render of an unchanged plan once produced different bytes in a full test run (the SHOULD-severity determinism gate caught it). In total the two determinism checks (marked `determinism`) failed in 2 of 6 full-suite runs and passed in the rest; I could not reproduce it in 8 renders under heavy CPU load, nor by wiping the font cache or breaking fontconfig (bytes stayed identical), so the cause is unidentified. `pytest -m "not determinism"` skips them. Treat determinism as "usually, and the gate will tell you".
**Not verified:** a real Ollama / llama.cpp / vLLM model (conformance harness tested against a simulated server only - run `cutcraft conformance` on yours); GPU transcription; parallel analysis on a multi-core machine (switch off by default); runs on very long sources; Windows paths for the new run/event code.
**Known limits:** the Master is a fixed template (no model-made plans); QA reports but cannot repair; reject = cancel; the agents' "decisions" are templated rule-based explanations, not model reasoning.

# Status (v0.3.0 - projects step)

## Projects screen
Verified in headless Chromium (23 checks): home on first visit, thumbnails/status, create, rename (home and top bar), search, sort, duplicate, delete dialog gating (wrong name / Esc / exact name),
delete of a copy leaves the original, import of a backup, deleting the *open* project, resume-last-project on reload, shortcuts disabled on the home screen.
Verified by pytest (15): summaries, damaged-project isolation, hard-linked duplicate independence, delete wipes files + job rows + refuses without confirm / with a running job, read-only files,
usage/cleanup only touch rebuildable files, archive round trip, hostile archives (zip-slip, foreign files, non-zip) rejected with nothing left behind.
Not verified: Windows file-lock behaviour when deleting while a video is open in another program (the delete retries, then reports the error); NTFS hard links for duplicates (falls back to copying);
projects with many GB of footage (listing walks each folder, so the home screen may take a moment).

## Verified in a real browser (headless Chromium, 22+ scripted checks, 0 console errors)
Timeline render, selection, edge-trim, drag-reorder, split + undo, SFX drag-and-drop, inspector edits, caption overlay, title overlay,
live playback (time advances, music plays, crosses a cut), and Render preview from the button. Screenshots were reviewed by eye.
Not covered: touch devices, Safari/Firefox, very long (30+ min) sources, 20+ clip timelines.

Design pass (v0.6.0, Chrome on Windows, 1440/1024/390 px): provider chips, home cards (one "last edited", no raw paths), transition labels,
queue status colour, candidate rows, re-analysis emphasis, rendered-preview transport (click the stage to play/pause, no browser chrome), favicon, skip link.
Re-checked in the same browser after the changes: open/resume, play/pause, split + undo, render preview, Direct & QA "make the captions larger" + undo.
Below 1000 px the shell keeps its width and scrolls horizontally instead of collapsing (an editing bench needs its panels).

## Verified (automated tests + manual run, Linux, FFmpeg 6.1 and a Nov-2026 master build, CPU only)
- Ingest, proxy, silence/energy, scene detection (FFmpeg fallback), candidate ranking, planner, ops/undo/checkpoints
- Renders: crop-to-9:16, blur-fit, speed, fade/cut chains, burned captions with word highlight, title overlay, music ducking, loudnorm
- QC detects injected black frames, audio holes, wrong duration
- API: path traversal, non-whitelisted files, foreign import paths, cross-origin POST, token + cookie
- Kaggle job bundle: pack -> run -> ingest, checksum tamper rejected
- UI JavaScript parses and the server serves it

## Known limits of the live preview (by design)
Transitions, voice effects, loudness normalisation and the blurred backdrop appear only in the rendered preview; music ducking is approximate; gains above 0 dB are clamped by the browser.

## NOT verified yet (needs you)
- faster-whisper transcription quality/timing on real Hindi/English speech (not installed in the build sandbox)
- OpenAI-compatible provider against a real Ollama/llama.cpp server (only JSON extraction + fallback are tested)
- Anything running on an actual Kaggle T4 (notebook, Ollama install, cloudflared tunnel, CUDA/cuDNN compatibility of faster-whisper)
- The UI in a real browser (no browser in the sandbox): expect polish bugs
- Windows specifics (fontconfig fonts for the `ass` filter, paths)
- Render speed on an i5-1155G7 (sandbox is 1 core: a 33 s 540x960 preview took ~9 s; final 1080x1920 will be slower)

## Planned modules not built yet (updated at v0.8.0)
- Real-footage accuracy of visual speaker detection for a static two-shot (mouth-motion correlation is built in the top section); geometric active-speaker framing and multicam angle choice are built
- HyperFrames renderer adapter (animated graphics) - FFmpeg/ASS only for now
- Vision-language keyframe understanding (no VLM provider); the measurable picture checks are built
- Per-frame multicam switching inside a clip and `vidstab`-style pixel stabilisation (the Assembler switches whole clips; stabilisation is crop-only)
- Product-region masks and automatic look-intensity reduction (the product-colour gate predicts on a declared reference only), `.cube` LUT loading and log input transforms
- Smooth (interpolated) speed ramps, freeze frames and a separate punch-in op (framing.focus is the current punch-in)
- Brand logos, stickers, progress bars, end cards; an animated-graphics renderer beyond libass
- Dereverb, learned denoise, per-speaker level matching, A/B audition for the dialogue chain
- Ambience layers, music generation, a crossfade at a music loop point, and SFX/music-section alignment from the Fine Cutter
- (done in v0.5.0: automatic bounded render-inspect-repair loop, see PHASE1.md)
- (done in v0.6.0: subject framing, beat grid + beat-aware cutting, measured speaker turns + turn-aware pauses + geometric active-speaker framing; see PHASE2.md)
- (done in v0.7.0: multicam alignment + Assembler, advisory perceptual picture check, range renders, preview/final SSIM parity, crop-only auto-stabilisation; see PHASE2.md)
- (done in v0.8.0: colourist with shot matching/skin/product/legal gates, brand-kit graphics with collision checks, speed ramps, measured dialogue chains, built-in beat-snapped sound design + music section start; see PHASE3.md)
- Transcript word move to an arbitrary destination or by drag-and-drop (text cut, restore and one-step earlier/later move are built in the top section)

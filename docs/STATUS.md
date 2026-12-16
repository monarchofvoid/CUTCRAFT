# Status (v0.5 milestone on code 0.8.0 - Editor Brain, slices 1-7: Intent v2, Media Brief, Edit Treatment, Playbooks, Reviewer, Tool loop, Style memory)

**Verified on Windows 11, Python 3.14, FFmpeg 9.1 (gyan), CPU only:** `pytest -m "not determinism"` = **385 passed,
1 skipped, 2 deselected**; `pytest -m determinism` = **2 passed, 1 skipped**; `cutcraft doctor` = **17 agents, 0 degraded**.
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
  `analysis/shots_<asset>.json`; `visual_analyst` v0.3 gates that labels and scores exist;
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
the timeline) is checked on a synthetic conversation and the timeline gate. Active-speaker framing is geometric: a static
two-shot where both faces are always visible falls back to the dominant subject and is reported as ambiguous, because
visual speaker detection (lip movement) is not built.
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
- Visual speaker detection for a static two-shot (lip movement); geometric active-speaker framing and multicam angle choice are built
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
- Transcript-text editing UI (delete words to cut) - the data model supports it, the panel does not exist yet

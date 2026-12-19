# CUTCRAFT v0.5 Upgrade Plan

*An intelligent Editor Brain, sharper tools for every agent, and a professional studio with AI built in*

Prepared 16 December 2026 from a hands-on analysis of `cutcraft.zip` (13.6k lines of Python, 17 agents, 58 API routes, about 114 KB of vanilla-JS UI). Tags used below: **\[verified\]** = observed by running the code, **\[code\]** = read from source, **\[proposal\]** = new design, **\[verify\]** = a claim to check before relying on it (licences, library behaviour, current models).

**Version note.** The uploaded package reports `__version__` as 0.8.0. This document uses “v0.5” as the name you gave this milestone. If you want monotonic version numbers, ship it as 0.9; nothing in the plan changes.

## 1. The goal on one page

Three upgrades, governed by one rule.

1. **Brain.** Replace rule-driven decisions (regex intent parsing, keyword scoring, a fixed agent chain) with an LLM *Editor-in-Chief* that carries encoded editing craft, can see the footage, writes an edit treatment, delegates goals to agents, watches its own render, and iterates.
2. **Tools.** Upgrade what each agent can actually do, so the Brain’s decisions can be executed at professional quality: word-accurate cuts, J/L cuts, active-speaker framing, colour management, speech enhancement, animated graphics, per-platform mastering.
3. **Studio.** A real non-linear-editor interface (multi-track timeline, inspectors, program monitor, transcript editing) in which the AI’s result is an ordinary, fully editable timeline. Every AI decision can be inspected, undone, re-rolled or locked.

**The rule: the LLM decides *what* and *why*; deterministic code decides *how* and measures the result.** Keep what already makes CUTCRAFT trustworthy: atomic op batches, measurable gates, locks, revision history and the bounded repair loop. Intelligence is added above that layer, never instead of it. An LLM that can only propose operations the engine validates can be wrong without corrupting a project.

**North-star metric: human tuning effort**, the distance between the AI’s first cut and the version the user finally exports (fewer manual changes is better). History entries already carry an `actor` field, so this can be measured automatically. \[code\]

**Definition of done for v0.5** (targets are proposals; calibrate them after the Phase 0 baseline):

- Blind pairwise comparison on the golden set: v0.5 edits beat v0.8 edits in at least 65% of judgements.
- Zero mid-word cuts; audio/video sync error under 40 ms on every golden render.
- Instruction-following suite of 500+ phrases (negations, durations, scopes, vague taste requests) at 95% or better.
- Multi-track timeline with keyframes; every v0.8 project migrates losslessly.
- A user can change anything the AI did from the UI alone, without typing a prompt.
- Preview/export parity: SSIM at or above an agreed threshold (start at 0.95) on golden frames.
- Test suite and CI running on every commit; nightly LLM evals against a pinned model.

## 2. Baseline: what the code says today

| Finding | Evidence | What it means for the plan |
| --- | --- | --- |
| The LLM is used at four narrow points: picking candidate ids, proposing directives, naming *optional* extra agents, and a single-shot JSON choice inside agents. | `brain/providers/base.py`, `orchestrator/master.py`, `agents/reasoning.py` \[code\] | The Brain must become a loop with tools, memory and vision, not a one-shot picker. |
| The agent chain is a fixed template. A model may only *add* graphics or sound agents; eleven core agents always run. | `CORE_CREATE`, `templates/shorts_talking_head.yaml` \[code\] | Move to a treatment-driven, dynamic run that the existing validator still checks. |
| Instructions are parsed by regexes; negation is inverted and durations are mis-parsed. | Review findings 1–3 \[verified\] | LLM-first intent with a deterministic validator; regex only as offline fallback. |
| Story selection scores moments with keyword lists and fixed weights. | `analysis/candidates.py` (`HOOK_WORDS`, `WEIGHTS`) \[code\] | Semantic understanding plus an eval-calibrated rubric. |
| Agent skill packs are stubs: 240 B to 1.6 KB each. | `agents/*/skill.md` \[code\] | The craft knowledge is not written down yet; authoring playbooks is a first-class workstream. |
| One sequential video track; one global caption style; overlays are only title or lower third; keyframes exist only for the crop path; one constant speed per clip. | `core/timebase.layout`, `core/schemas.py` \[code\] | A pro timeline needs a new data model before the UI or the new tools can exist. |
| The backend already has scopes (clip, time range, element, caption words, frame point), 30+ ops, locks, history with actor, `plan_diff`, decision notes and an event stream. | `core/ops.py`, `core/txn.py`, `intent/scope.py` \[code\] | The AI-plus-human UI can be built on what exists; this is the biggest head start. |
| The UI is vanilla JS with a DOM timeline: five tracks, drag/trim/snap/zoom, waveforms; no inspectors for colour, audio or keyframes. | `ui/js/*` \[code\] | Rebuild on a typed framework; keep the API. |
| No tests, no edit-quality evaluation, no dependency manifest. | archive contents \[verified\] | Phase 0 builds the measurement system first. |

## 3. Part A: The Editor Brain

### 3.1 Target architecture

```
 request + UI selection + history
        │
 1 PERCEIVE   Media Brief (transcript, speakers, energy, shots, keyframe captions, quality flags)
        │
 2 UNDERSTAND Intent v2 → directives from the closed vocabulary, or a clarifying question
        │
 3 PLAN       Edit Treatment (structure, pacing curve, coverage, style, risks)  ← user can approve
        │
 4 DELEGATE   goals + constraints → agents, each running a bounded tool loop
        │
 5 CRITIQUE   Reviewer scores the render (metrics + vision + rubric) → defects mapped to agents
        │
 6 IMPROVE    ≤2 cycles, stop on no gain, revert on regression → 7 LEARN (log human deltas)
```

How it maps onto existing code \[proposal\]:

- `orchestrator/director.py`, `master.py` and `runs/engine.py` stay. The Master stops copying a template and instead derives tasks from the Treatment; `validate_run_plan` still enforces ordering and hard rules.
- `agents/reasoning.py` (`llm_choice`, single-shot) is replaced by `agents/loop.py` (tool-using loop, section 3.3).
- `brain/providers/base.py` gains `chat_tools()` (native tool calling), `chat_structured()` (schema-constrained output) and `describe_frames()` (vision).
- New `brain/` modules: `treatment.py`, `reviewer.py`, `playbooks.py`, `memory.py`.

**Stage 1, Perceive.** Analysis already produces transcripts, silences, scenes, faces, shots, colour, beats and speakers. Add a compact, hierarchical **Media Brief** the LLM can read: an outline first (topics, speakers, energy curve, shot list), with the existing `get_*` tools for drill-down. Hierarchy matters because a one-hour source cannot fit in a prompt.

**Stage 3, Plan.** The **Edit Treatment** is a saved document (`treatment.json`): target length and platform; structure (for example hook, problem, insight, proof, call to action) with the source moments assigned to each beat and a one-line reason; a pacing curve (fast open, breathing room before the payoff); a coverage plan (which angle or b-roll where); caption, graphics, sound and colour direction; and a list of risks the Brain wants checked. In `review_before` autonomy the user can approve or edit it. Every downstream agent receives its slice as a *goal with constraints*, for example “land the hook inside 3 s, keep the speaker’s meaning, style punchy”, not a list of parameters.

### 3.2 Editorial knowledge: playbooks

“Best skill of a video editor” cannot come from a prompt that says so; it has to be written down, retrieved at the right moment, and tested. \[proposal\]

- **Format.** Versioned files in `playbooks/`, one per craft area, each with: metadata (applies to agent, platform, genre, language), principles, *decision rules with measurable triggers* (“if the first sentence is a preamble over 2.5 s and a stronger line exists within the next 20 s, consider a cold open”), anti-patterns, rubric items for the Reviewer, and two or three worked examples (digest in, decision and reason out). The existing `skill.md` plus `rules.yaml` containers and the `skill_version` field are the right home; they just need real content.
- **Initial set (about 20).** Hook craft; story structures for shorts; pacing and retention; cutting on speech (J/L cuts, breaths, room tone); multicam switching; reframing; b-roll; captions; titles and graphics; sound design and music; mixing and loudness per platform; colour; speech cleanup; platform specifications; Hindi and Hinglish notes; meaning preservation and ethics; brand consistency; the Review rubric.
- **Retrieval.** Select by task, genre and language, and cap each call at roughly 1.5 to 2k tokens of playbook so small models are not drowned. Cache the static part with provider prompt caching where available.
- **Authoring process.** (1) Interview and shadow three to five working editors per genre. (2) Break down 50 high-performing shorts per genre shot by shot, noting why each choice works. (3) Convert findings into rules whose triggers the tools can actually measure. (4) Validate each playbook by A/B on the golden set; keep it only if it improves the score. (5) Version it and record the version in every run.
- **Honesty about knowledge.** Retention and “virality” claims in playbooks must be tagged as heuristics unless backed by data you collected.

### 3.3 The tool-using agent loop

Today each agent makes one JSON choice. Replace this with a bounded loop in `agents/loop.py`. \[proposal\]

1. **Prompt.** Agent charter + retrieved playbook slice + the goal and constraints + the tool schemas. Schemas come free from the existing pydantic models behind ops and read tools; the per-agent tool belt from `agent.yaml` stays authoritative.
2. **Step.** The model emits tool calls. Read tools (`get_transcript`, `get_shots`, `measure_dialogue`, and so on) run immediately.
3. **Simulate before commit.** Mutating calls run through `execute_batch` on a *copy* of the plan (already supported). The model gets back the diff, measured numbers (new duration, longest pause, loudness) and warnings, and may adjust.
4. **Commit.** The model requests commit; gates run; any gate failure is returned as feedback (the `ctx.feedback` mechanism exists) and the loop continues within budget.
5. **Budgets.** Maximum steps (8 to 12), tokens and wall-clock time; on exhaustion the deterministic fallback (`use_fallback`) takes over, so a weak model degrades quality, not reliability.
6. **Audit.** Every tool call and result is written to run events, so any decision is replayable and shown in the UI’s “Why?” panel (`decision_notes` already exist).

Safety is unchanged: no raw ffmpeg from the model, ids only from provided lists, numeric parameters clamped by pydantic, locks enforced, tool belts enforced.

### 3.4 Perception with vision

A text-only model cannot judge framing, b-roll relevance, expression or text collisions. Add `describe_frames(images, prompt)` to the provider. \[proposal\]

- **Sampling.** One keyframe per shot, plus one every few seconds in long talking-head shots; arrange them as timestamped contact sheets of 9 to 12 frames to save tokens. Cache by content hash.
- **Uses.** (a) Semantic caption and usefulness of each shot as b-roll; (b) framing critique (cut-off faces, headroom, subject near the caption zone) feeding the Framer and QA; (c) energy and emotion tags to help story choice; (d) on-screen text via OCR; (e) thumbnail selection; (f) the Reviewer “watching” the final render.
- **Hardware tiers.** Tier S, CPU only: no vision; text LLM plus measured signals. Tier M, 8 to 12 GB GPU: a 7B-class vision model plus an 8B text model. Tier L, 24 GB or more, or a hosted model: a large model for Director and Reviewer. Extend `brain/providers/conformance.py` into capability tests per tier, and let the app switch features on or off automatically from the results. \[verify current open vision models and their licences before choosing\]

### 3.5 Intent engine v2

- **LLM-first, schema-constrained.** Text, UI selection, playhead and the last few turns go in; directives from the closed `SUPPORTED_CHANGES` vocabulary come out, using constrained decoding (JSON schema or grammar, depending on the backend). The vocabulary stays the contract, so the model cannot invent an unsafe action.
- **Deterministic validator.** Types, ranges and scope checks after the model, as today, plus a negation-aware sanity pass (a directive must not contradict a stated “don’t”).
- **Vague taste becomes concrete moves.** “Make it more energetic” is not “nothing to do”: the Brain translates it into a proposal (tighter pacing, punch-ins on emphasis, a louder music bed, a brighter caption highlight) the user can accept item by item.
- **References.** “That part”, “the second clip”, “where I talk about taxes” resolve from UI selection, playhead and transcript search; ask only when a wrong guess is costly.
- **Regex demoted** to an offline fallback and a fast path for exact UI commands.
- **Duration parser** rewritten as one shared utility with unit tests: word numbers, `1:15`, compound forms (“1 minute 15”), ranges and “under”/“about”.

### 3.6 Critique and improvement loop

- **Reviewer.** Scores 0 to 5 on: hook (first 3 s), clarity and meaning, pacing, visuals (framing, colour), audio (intelligibility, mix), captions and graphics, brief fit, brand and safety. Inputs: the existing QA metrics, contact sheets of the render, sampled audio statistics and the final transcript. Output: scores plus defects, each with `{agent, change_type, scope, evidence}`.
- **Improve loop.** Generalise `Director._repair`: at most two cycles (`MAX_CYCLES` exists), stop when the score does not rise, revert on regression (`qa/regression` and `_revert` exist).
- **Variants at plan time.** Generate two or three Treatments (different hook or ordering) and pick by pairwise judgement plus metrics before spending render time; optionally render two previews and let the user choose.
- **Judge bias.** Use a different prompt (and a different model when possible) for Reviewer and generator, and calibrate the Reviewer against human ratings on the golden set before trusting it.

### 3.7 Model strategy

| Role | Needs | Suggested class |
| --- | --- | --- |
| Director, Treatment, Intent | Reliable tool calling, structured output, long-ish context | Large local model (30B-class or above) or a hosted model |
| Agent loops | Short tool loops, schema discipline | Mid-size model |
| Vision | Frame understanding, OCR | 7B-class vision model or hosted |
| ASR | Word timing, Hindi and English | Large Whisper-class model |
| Embeddings | Topic segmentation, duplicate-take detection | Small embedding model |

Make each role configurable in `config.py` (for example `CUTCRAFT_LLM_DIRECTOR`, `CUTCRAFT_LLM_AGENT`, `CUTCRAFT_VLM`). The default `qwen3:8b` is adequate for narrow JSON choices but should not be trusted with multi-step planning; Phase 2 therefore begins by measuring what each model passes and gating features by tier. \[verify current model choices at build time\]

### 3.8 Learning flywheel

Log, locally: the AI revision, the human’s final revision, op-level diffs by actor, accepted and rejected proposals, re-roll requests and free-text feedback. Use it for: (1) a per-user **style memory** (`profile.json`) that agents consult (“always larger captions, no music under 20 s”); (2) mining recurring corrections to update playbooks and defaults; (3) the north-star metric; (4) with explicit opt-in only, a preference dataset for a later fine-tune of an editor model.

## 4. Part B: Tool upgrades for every agent

Principle: every tool upgrade ships with (1) a measurable output, (2) a gate that checks it, and (3) a golden test. If a quality cannot be measured, the Brain cannot reason about it and QA cannot guard it.

| Agent | Today | Upgrade | Acceptance test |
| --- | --- | --- | --- |
| intake | Probe, 720p/30 fps proxy, thumbnail, 16 kHz audio; variable frame rate normalised; no HDR or colour-space awareness; the proxy is built serially before any analysis starts \[verified\] | Detect colour primaries, transfer and bit depth; tone-map HDR to SDR for proxy and export; start audio extraction and ASR in parallel with the proxy; hardware encode where present; check audio/video start offsets | An HLG iPhone clip looks correct in proxy and export; analysis of the 60 s sample at least 2× faster than the 35 s baseline |
| audio\_analyst | Silence map, energy, waveform, beat grid | Speech/music/noise classification; breath and lip-smack detection; laughter and emphasis detection (energy plus pitch); music section detection (intro, verse, drop) and downbeats | F1 at or above an agreed threshold on labelled clips; no audible breaths at cuts in a listening test |
| visual\_analyst | Scenes, face tracks (YuNet only if you download the model, else a motion centroid), shot labels, colour means | Auto-fetch a face model; landmarks and **active-speaker** detection (mouth motion correlated with audio); saliency for non-face subjects; OCR; vision-model caption per shot; blink and closed-eye flags for cut points | Active speaker correct on 90% or more of turns in a two-person golden clip |
| transcriber | faster-whisper if installed, else a placeholder; in-house lightweight diarisation | Voice-activity detection before ASR; forced alignment for tight word edges; language ID with code-switch handling (Hinglish); custom vocabulary from the brief and brand kit; per-word confidence surfaced to the UI; stronger diarisation | Median word-boundary error 30 ms or less against a hand-aligned set; WER gate per language |
| story\_editor | Heuristic candidate score; the LLM picks ids | Semantic topic segmentation (embeddings); LLM-written Treatment; best-take selection among repeated takes; tangent and preamble detection; cold-open construction by re-ordering, never rewording; two or three variant structures | Blind win-rate against v0.8; meaning-preserved gate passes on every golden clip |
| fine\_cutter | Silence tightening, exact-token filler removal, duration fit, beat snap, turn pauses; J/L cuts not built \[code\] | Phoneme- and zero-crossing-aware cut points with 5 to 15 ms micro-crossfades; breath removal with room-tone fill; **J/L cuts**; cut-on-action using motion; alternating punch-in to hide jump cuts; model-based filler classification, not only exact tokens | No audible clicks at cuts (automated click detector); J/L offsets verified in the plan |
| assembler | Audio-synced multicam, angle choice | Active-speaker-driven switching with a minimum shot length, reaction shots, a wide-shot reset every N seconds, cuts timed on breaths | Switch latency under 300 ms after a speaker change; no shot under the minimum length |
| framer | Face or motion path, moving-average smoothing, dead zone, jerk limit | A real tracker with identity (so two people are never swapped); One-Euro or Kalman smoothing; headroom and lead-room rules; reset at scene cuts; multi-person framing (split or wide); emphasis punch-ins requested by the Brain | Face inside the safe area in 98% or more of frames; pan jerk under the existing cap |
| motion\_editor | One constant speed per clip (0.5 to 2×); ramps approximated by splitting \[verify `set_speed_ramp`\] | Keyframed speed with easing; freeze frames; keyframed zoom and position; optional stabilisation \[verify the licence of the stabiliser build; vidstab is GPL\] | Ramps render without audio pitch artefacts or A/V drift |
| colorist | Per-clip exposure, contrast, saturation, temperature and named looks via `eq` and colour balance; no scopes, LUTs or curves | Colour-managed pipeline; histogram and vectorscope measurements; auto white balance with skin-tone protection; shot-to-shot matching; `.cube` LUT import with intensity; curves and wheels exposed to the UI | Colour distance (ΔE) between adjacent shots under a threshold after matching; skin hue stays in range |
| dialogue\_engineer | Measured chain: declick, dehum, dehiss, highpass, EQ, compress, de-ess; dereverb unsupported | Neural denoise and speech enhancement \[verify licences\]; dereverb; per-clip loudness matching; voice isolation from music; chain parameters exposed as sliders | Speech-to-noise ratio measured before and after; a spectral artefact check passes |
| graphics\_designer | Title and lower-third text through subtitle-format overlays; fade or pop | Template system (lower thirds, titles, kinetic text, callouts, progress bar, logo, stickers, end card) driven by the brand kit; real animation with easing; platform safe zones; image and shape items | Every template passes safe-zone and contrast checks at all three aspect ratios |
| captioner | Per-word karaoke highlight, four presets, Arial, 26-character wrapping, one global style | Captions as first-class editable items; linguistic phrase breaks instead of character counts; LLM-chosen emphasis words and emoji; bundled fonts with Indic coverage and correct shaping; per-caption style overrides; reading-speed gate | Characters-per-second cap holds; no missing glyphs on the Hindi golden clip; caption clear of the face in 99% or more of frames |
| sound\_designer | Built-in synthesised SFX, one music bed, beat-snapped cuts | Curated, licensed SFX and music library tagged by mood, BPM, key and energy, with semantic search; whoosh on transitions, riser into the hook, hit on text pops; section-aware music (drop on the hook); multiple music cues | Music BPM and mood match the brief; SFX never mask speech (measured) |
| mixer | Sidechain ducking, single-pass loudnorm to -14 LUFS | Two-pass loudness; true-peak limiter; per-platform targets; look-ahead ducking with an editable envelope; dialogue-priority bus; stems export | Integrated loudness within 0.5 LU of target and true peak under -1 dBTP on all golden renders |
| renderer | One filtergraph, software x264; range renders re-encode everything; no segment cache; no colour tags \[code\] | Hardware encoders; segment cache keyed by plan hash; true range rendering; parallel segments; colour tags and HDR handling; platform export presets; export to OpenTimelineIO, EDL and FCPXML for finishing in other editors \[verify OTIO licence and adapters\] | Re-render after a one-clip change costs under 25% of a full render; golden-frame parity |
| qa | Technical QC, requirement ledger, regression guard, a few perceptual checks | Flash and strobe detection; A/V sync check; jump-cut-rate and silence-run metrics; caption legibility; Reviewer integration (section 3.6) | Each metric has a unit test with a seeded defect it must catch |

**Cross-cutting tools to add:** `align_words`, `embed_text`, `vlm_describe`, `ocr_frames`, `active_speaker`, `loudness_measure`, `color_scopes`, `thumbnail_pick`, `export_timeline`. Register them all through `tools/registry.py` so manifests and validators keep working.

**Order of work.** Wave A, perception (intake, transcriber, visual and audio analysts), because everything downstream depends on better measurements. Wave B, cutting, framing, captions and audio quality. Wave C, colour, motion, graphics, sound design and export.

## 5. Part C: Data model v3 (the prerequisite for everything else)

### 5.1 Why first

The current `EditPlan` cannot represent what a professional editor, or the new tools, need. \[code\]

- One sequential video track: `layout()` places clips back to back, so there is no b-roll over A-roll, picture-in-picture or overlay.
- Captions are one global style; titles and lower thirds are the only graphics.
- Keyframes exist only for the crop path; none for position, scale, opacity, volume, speed or colour.
- No markers and no per-item provenance.

### 5.2 Proposed model \[proposal\]

- **Tracks.** `tracks: [Track]` with kinds video, audio, caption, graphics, music and sfx. V1 is the main story; V2 and above are overlays and b-roll. The track names already used by locks (`titles`, `video`, `dialogue`, `captions`, `music`, `sfx`) map onto these.
- **Items.** `ClipItem` (with a `Transform`: position, scale, rotation, opacity), `CaptionItem` (text, word timings, style override), `GraphicItem` (template id, text, image or shape, animation), `SoundItem` (exists), `AdjustmentItem` (an effect or grade applied to everything below it).
- **Keyframes.** A generic `Property → [Keyframe{t_ms, value, ease}]` for transform, volume, speed, colour and graphic parameters. The existing crop path becomes a special case.
- **Markers.** AI notes, beat markers, “review here” flags and user markers.
- **Provenance on every item.** `{actor, agent, run_id, rationale, confidence, user_touched}`. It drives the AI badge, the Why? popover, soft locks and the learning flywheel.
- **Time.** Keep the three clocks and integer milliseconds in `timebase.py`; generalise `layout()` to per-track placement with ripple rules.
- **Ops.** Keep current op names working. Add track-aware ones: `add_track`, `move_item`, `ripple_delete`, `roll_edit`, `slip_clip`, `slide_clip`, `set_keyframe`, `add_graphic`, `add_caption_item`, `set_transform`, `add_marker`. Extend locks to tracks and items (the `track` and `element` scopes already exist).
- **Migration.** A v2 to v3 step in `core/migrations.py` converts `clips` into track V1, global captions into caption items and overlays into graphic items. The migration code already writes a backup of the old plan; keep that.
- **Renderer.** Generalise `build_graph` to composite per track (overlay, blend, opacity, transform), using subtitle-format or pre-rendered layers for text.

### 5.3 Proof of correctness

Render every v0.8 golden project with the old and the new renderer: video must match within a tight SSIM/PSNR bound and audio must null-test. No migration ships without this.

### 5.4 Risk

This is the largest and riskiest change. Do it first, behind a feature flag, and keep v0.8 projects openable at every step.

## 6. Part D: The professional studio

### 6.1 Where the UI stands

&#91;code\] Vanilla JS, about 114 KB across nine live files, no build step. A DOM-based timeline (clips are elements) with five tracks, drag, trim, snap, zoom and waveforms; a player, a panel set, a job queue and a “direct” panel for AI instructions. It works as a single-track review tool but cannot carry multi-track editing, keyframes, per-property inspectors or long timelines, and it builds markup at 34 `innerHTML` sites that need an XSS audit. A legacy `ui/app.js` (about 28 KB) is not loaded by the page and should be deleted.

### 6.2 Stack decision \[proposal\]

Rebuild the front end with **TypeScript, a component framework (React or Svelte) and Vite**. Keep FastAPI and the existing REST and event-stream API, adding what is missing.

- **Why:** types generated from the backend’s OpenAPI/pydantic schemas (so the UI cannot drift from the model), a proper state store for selection, tool and zoom, component tests, and tooling for canvas work.
- **Timeline rendering:** canvas or WebGL (a custom canvas layer or PixiJS) instead of DOM nodes, for thousands of items and smooth zoom.
- **Delivery:** ship the built assets from FastAPI so `python -m cutcraft serve` stays a single command.
- **If you must stay build-free:** keep plain JS but adopt a strict module structure and a small reactive store. Expect to hit a ceiling at multi-track plus keyframes.

### 6.3 Screen layout

```
┌─ Top bar: project · undo/redo · history · A/B compare · AI mode · Export ───────────────┐
├───────────────┬────────────────────────────────────────────┬─────────────────────────────┤
│ LEFT          │ PROGRAM MONITOR                       │ INSPECTOR (context)         │
│ Media bin     │  safe zones · on-canvas handles       │  Clip / Audio / Caption /   │
│ Transcript    │  (crop, transform, caption, title)    │  Graphic / Colour / Speed   │
│ Templates     │  transport · timecode · loop range    │ ─────────────────────────── │
│ Sounds        │                                       │ AI PANEL                    │
│               │                                       │  scoped prompt · proposals · │
│               │                                       │  why? · alternatives       │
├───────────────┴────────────────────────────────────────────┴─────────────────────────────┤
│ TIMELINE  ruler · markers · beat grid                                                    │
│ V2 b-roll │ V1 story (filmstrip) │ A1 dialogue │ A2 music │ SFX │ CAPTIONS │ GFX      │
│ tools: select · blade · ripple · roll · slip · slide · hand · zoom                         │
└───────────────────────────────────────────────────────────────────────────────────────┘
```

### 6.4 Panels and what the backend already offers

| Panel | Contents | Backend support |
| --- | --- | --- |
| Media bin | Assets with thumbnails, role and analysis state; drag onto the timeline | Assets, thumbnails and waveform endpoints exist |
| Transcript | Text-based editing: select words to cut, restore or move; speaker labels; low-confidence underline; search | `edit_transcript_range`, transcripts and diarisation exist; add confidence and word-level restore |
| Timeline | Multi-track, filmstrip thumbnails, waveforms, beat grid, markers; ripple, roll, slip, slide; multi-select; snapping; track targeting | Needs data model v3 |
| Program monitor | Proxy playback, per-platform safe-zone guides, on-canvas handles for crop, transform, caption and title position | Needs the client compositor (6.6) |
| Inspector: Clip | Transform keyframes, speed-curve editor, crop and focus, transition, fades | `set_crop`, `set_speed_ramp`, `set_transition` exist; keyframes need v3 |
| Inspector: Audio | Gain, EQ, compressor, denoise and de-ess sliders with live preview; ducking envelope | `set_audio_chain` and `set_audio_mix` exist; live preview through WebAudio |
| Inspector: Colour | Exposure, contrast, saturation, temperature; wheels and curves; LUT with intensity; scopes; a match-shot button | `set_color` exists; scopes and LUTs need the Colorist upgrades |
| Inspector: Captions | Per-caption text, timing and style; presets; emphasis words; safe-zone check | `edit_caption_word` and `set_caption_style` exist; per-item control needs v3 |
| Inspector: Graphics | Template picker, brand kit, animation | `add_overlay` and `update_overlay` exist; templates need the Graphics upgrades |
| AI panel | Scoped prompt, proposals with accept and reject, Why?, alternatives, re-roll | Scopes, `plan_diff`, decision notes and the intent API exist |
| Export | Platform presets, thumbnail, loudness report, OpenTimelineIO, EDL and FCPXML | Render API exists; presets and exporters to add |

### 6.5 AI plus human: the collaboration model

This is the product’s differentiator; design it deliberately. \[proposal\]

1. **AI output is a normal timeline.** No hidden AI-only state. Anything the AI did, the user can do by hand.
2. **Provenance is visible.** Items carry a small AI badge and a tint per agent; hovering shows Why? (rationale, confidence, playbook used).
3. **Proposals, not surprises.** After the first draft, AI changes arrive as a diff (`plan_diff` exists) with per-change Accept and Reject and a one-click Apply all. First drafts follow the user’s autonomy setting (auto, review before, review after; already in the API).
4. **Scoped commands.** Select a clip, range, element or caption words, then type or pick: “make this punchier”, “shorter”, “another hook”. The backend scope kinds already exist; the UI only has to expose them.
5. **Re-roll and alternatives.** Any AI-made item offers Try another: three alternatives (a hook, a b-roll choice, a caption style) previewed in place.
6. **Human edits are protected.** Any item the user touches becomes *soft-locked*: later AI runs may not change it without asking. Hard locks remain available as a padlock over the existing lock ops.
7. **Uncertainty is shown.** A confidence strip on the timeline marks where the AI was unsure (low ASR confidence, ambiguous speaker, risky cut), so the user reviews the right 10%.
8. **Versions you can compare.** A history browser and A/B side-by-side playback of any two revisions; named checkpoints (they exist).
9. **Everything tunable without chat.** Chat is optional; every parameter has a direct control.

### 6.6 Preview engine

FFmpeg remains the export renderer. For interactive editing the browser needs instant scrubbing. Two options:

- **A. Server preview renders** (what exists): simple, but seconds of latency per change.
- **B. Client compositor** (recommended): play the 720p proxies in the browser and composite crop and transform, colour (WebGL shaders), captions and graphics on a canvas, with audio mixed through WebAudio. Instant feedback, at the price of a second implementation of the look.

Mitigate the parity risk with **golden-frame tests**: for each effect, render a frame in the browser compositor and in FFmpeg and compare them (SSIM threshold). Anything that cannot be matched is shown with an “approximate” badge, and Render preview stays available for exact checks. Phase it: transform, crop and captions first; colour next; speed ramps last.

### 6.7 Client–server sync

Keep the server authoritative. The client sends ops through the same op registry; the server validates, commits and returns the new revision. Do **not** re-implement op logic in TypeScript, because two implementations will drift. Make common ops fast (target under 50 ms), use optimistic visuals only during drags, and commit one op on release. Push revisions and run events through the existing event stream.

### 6.8 Pro-workflow features

Keyboard model (J/K/L shuttle, I/O marks, B blade, V select, ripple delete, nudge, marker); multi-select; track locks and targets; snapping to cuts, beats, markers and playhead; slip, slide, roll and ripple edits; copy and paste attributes; speed and transform keyframing; loop playback; proxy/original toggle; autosave with crash recovery; and project export to OpenTimelineIO, EDL and FCPXML so a professional can finish in another editor.

### 6.9 Performance and quality targets (proposals)

60 fps playhead scrubbing on a 5-minute, 300-item timeline; under 16 ms per interaction frame; median op round-trip under 50 ms; cold start under 3 s; full keyboard operability and sensible contrast.

### 6.10 UI milestones

- **UI-1.** App shell, typed API client, multi-track canvas timeline, selection, trim, move, split and ripple, inspectors for clips and audio.
- **UI-2.** AI panel: scoped prompts, proposals with accept and reject, provenance badges, Why?, soft locks.
- **UI-3.** Client compositor preview (transform, crop, captions, graphics), safe zones, on-canvas handles.
- **UI-4.** Transcript editing, caption and graphics inspectors, colour inspector with scopes, speed-curve editor.
- **UI-5.** Version compare, export dialog and presets, OpenTimelineIO and EDL export, polish and accessibility pass.

## 7. Evaluation: how “intelligent” becomes measurable

- **Golden set.** 30 to 50 clips: talking head in English, Hindi and Hinglish; a two-person podcast; screen recording with voice; vlog with b-roll; music-led video; tutorial; noisy, HDR, vertical and landscape sources. Store source, brief and human ratings or reference edits. Confirm you have the rights to use each clip.
- **Human ratings.** Three raters per edit on the Reviewer rubric, blind to version; use pairwise comparisons for every model or playbook change.
- **Automatic metrics.** Mid-word cuts, click detector, A/V sync, loudness and true peak, caption legibility and safe zone, face-in-frame, jump-cut rate, longest silence, render time, token cost and latency, and human tuning effort.
- **Intent suite.** 500+ phrases with expected directives (negation, durations, scope, vague taste, unsupported). It runs in seconds without a model (for the fallback) and nightly with a model.
- **CI.** pytest for ops, locks and parsers, with property tests for atomicity and lock preservation; golden renders; nightly LLM evals with a pinned model and a score history; block merges that regress agreed thresholds.
- **Calibrating the Reviewer.** Correlate its scores with human ratings and enable auto-improve only when the correlation is good enough. Set that bar in Phase 0.

## 8. Roadmap

Estimates assume two to three engineers; a single developer should plan roughly 1.5 to 2× the calendar time. They are planning figures, to be revised after Phase 0.

| Phase | Weeks | Deliverables | Exit criteria |
| --- | --- | --- | --- |
| 0. Foundations | 2–3 | Tests and CI; `pyproject` with pinned dependencies; fixes from the review (negation, durations, Host allowlist and token handling, ffmpeg watchdogs, transactional commits); eval harness skeleton; start the golden set; v0.8 baseline numbers | Baseline report; CI green; P0 defects closed |
| 1. Data model v3 | 4–6 | Tracks, items, keyframes, provenance, markers; migrations; generalised layout and renderer; track-aware ops and locks | All golden projects migrate; render parity proven; old API still works |
| 2. Editor Brain | 5–7 (overlaps Phase 1 after week 2) | Provider upgrades (tools, structured output, vision); playbooks v1; tool loop; Treatment; Intent v2; Reviewer and improve loop; model-tier conformance | Intent suite at 95% or better; blind win-rate of 65% or better against v0.8 on the text-only tier |
| 3. Tool upgrades | 8–10, in waves A, B, C | The section 4 table: Wave A perception; Wave B cut, frame, caption, audio; Wave C colour, motion, graphics, sound, export | Each tool meets its acceptance test; no golden regression |
| 4. Studio UI | 8–10 (starts once the Phase 1 API stabilises) | UI-1 to UI-5 | A tester completes a full edit tune-up without chat; parity tests green |
| 5. Hardening and beta | 3–4 | Performance pass; packaging (installer or container); docs; beta with real editors; flywheel logging on | Beta feedback triaged; human tuning effort trending down |

**Critical path:** Phase 0, then Phase 1, then Phase 2 in parallel with the early UI milestones, then the Phase 3 waves, then Phase 5. Roughly 6 to 8 months for a small team. If Phase 4 slips, ship Phase 2 value on the existing UI first.

## 9. Repository change map

| Area | Change |
| --- | --- |
| `brain/providers/` | Tool calling, structured output, vision, per-role config, conformance tiers |
| `brain/` (new modules) | `treatment.py`, `reviewer.py`, `playbooks.py`, `memory.py` |
| `agents/loop.py` (new) | Bounded tool loop, replacing `reasoning.llm_choice` |
| `agents/*/` | Real `skill.md` and `rules.yaml`; upgraded `impl.py` and gates |
| `playbooks/` (new) | Versioned editorial knowledge |
| `orchestrator/` | Treatment-driven runs; templates become defaults, not rules |
| `intent/` | LLM-first interpreter, shared duration parser, negation validator |
| `core/` | Schema v3, `timebase`, `ops`, `txn`, `migrations`, transactional store |
| `media/` | HDR handling, alignment, VAD, active speaker, OCR, scopes |
| `render/` | Track compositor, hardware encode, segment cache, presets, OpenTimelineIO export |
| `qa/` | New metrics; Reviewer integration |
| `ui/` | Replaced by a TypeScript app with generated API types |
| `eval/` (extend) | Golden runner, intent suite, rater tooling |
| `tests/` (new) | Unit, property, golden-render and API tests |

## 10. Risks and decisions needed

**Risks**

- **Local-model ceiling.** Small local models plan poorly. Mitigation: capability tiers, the deterministic fallback, and an optional hosted model.
- **Preview/export drift.** Mitigation: golden-frame tests and an approximate badge.
- **Scope.** This is three products in one. Mitigation: phase gates, and independent value at each phase.
- **Licensing.** Models, fonts, music and SFX libraries and open-source components must be checked; several candidates are GPL, non-commercial or gated. Code comments mention MIT and AGPL projects, yet the archive has no LICENSE or NOTICE file; fix that now. \[verify\]
- **Hardware.** Vision, ASR and rendering together are heavy; define a minimum and a recommended machine.
- **Privacy.** Footage stays local by default; any hosted model must be an explicit per-project opt-in.
- **Over-trusting the Reviewer.** Keep humans in the loop until its agreement with raters is shown.

**Decisions I need from you** (each changes the plan)

1. Target hardware: CPU only, a consumer GPU, Kaggle, or is a hosted model allowed?
2. Primary users: solo creators, agencies or teams? This affects collaboration features and licensing.
3. Languages: is Hindi and Hinglish a launch requirement?
4. Platforms: Shorts, Reels and TikTok only, or also YouTube long-form and podcasts?
5. Distribution: local app, self-hosted server or hosted service?
6. Can you share 30 to 50 representative clips and introduce a few working editors for interviews?

## 11. The first 14 days

1. **Days 1–2.** Add `pyproject.toml`, pin dependencies, set up pytest and CI, delete the dead `ui/app.js`, and resolve the duplicate `crop_window`.
2. **Days 2–4.** Write the intent test suite (500 phrases) and the duration-parser tests first; then fix both.
3. **Days 3–5.** Security fixes (Host allowlist, auto-generated token, byte-safe token comparison, input length limits); ffmpeg timeouts and a watchdog; a transactional `commit_plan`.
4. **Days 5–8.** Build the golden-set folder and runner; record the v0.8 baseline (render time, mid-word cuts, loudness, sync, the tuning-effort proxy).
5. **Days 8–10.** Draft the schema v3 pydantic models and the migration, with round-trip tests and no behaviour change yet.
6. **Days 10–12.** Add the provider interface for tool calling and structured output; run an extended conformance test on the models you plan to use.
7. **Days 12–14.** Write playbook v0 for three areas (hook, pacing, captions) with measurable triggers; run a first A/B on five clips; review the results and re-plan.

## Appendix A: Playbook entry (example)

```
id: hook_craft   version: 1   applies_to: [story_editor]   platforms: [shorts, reels, tiktok]
principles:
  - The first 3 seconds must state the payoff, create a question, or show motion; preamble is the enemy.
  - Never reword the speaker; re-order or trim only.
rules:
  - if: first_sentence.duration_s > 2.5 and is_preamble
    then: look for a stronger line in the next 20 s; consider a cold open with the payoff line
    check: hook starts within 0.3 s of speech onset; meaning_preserved gate passes
anti_patterns:
  - opening on a greeting or throat-clearing
  - a cold open that needs context the viewer does not have
rubric: [hook_lands_in_3s, no_dead_air_in_first_5s, meaning_preserved]
examples: [digest in -> decision + reason out]
```

## Appendix B: Tool loop (illustrative)

```
goal: fine_cutter: fit 28.5 s, punchy, keep hook
step 1 -> get_transcript, get_silences                              (read)
step 2 -> simulate [tighten_silences, edit_transcript_range]        diff: -3.1 s, longest pause 410 ms, 0 mid-word cuts
step 3 -> still 31.4 s: simulate [trim_clip c4 tail, delete_clip c6]  result: 28.7 s
step 4 -> commit -> gates: no_cut_inside_word ok, hook_clip_kept ok, dead_air_bounded ok
```

## Appendix C: Schema v3 sketch

```
class Keyframe(Strict):   t_ms: int; value: float; ease: Literal['linear','ease_in','ease_out','ease_in_out','hold']
class Provenance(Strict): actor: Literal['ai','user']; agent: str | None; run_id: str | None
                          rationale: str = ''; confidence: float | None; user_touched: bool = False
class Transform(Strict):  x, y, scale, rotation, opacity: Prop   # Prop = constant or list[Keyframe]
class Track(Strict):      id: str; kind: Literal['video','audio','caption','graphics','music','sfx']
                          items: list[Item]; locked: bool = False; muted: bool = False
class EditPlanV3(Strict): tracks: list[Track]; markers: list[Marker]; profile: OutputProfile
                          revision: int; schema_version: 3
```

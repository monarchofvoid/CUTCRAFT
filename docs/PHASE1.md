# Phase 1 - Intent, requirements, QA with repair, re-edit and versions (v0.5.0)

Phase 0 gave the platform a skeleton. Phase 1 makes it **trustworthy**: you say what you want, CUTCRAFT writes down what it will check, makes the edit,
verifies the result against that list, repairs what it can (a bounded number of times), and never lets a "fix" damage what you did not ask to change.

## What you can do now
Open the **Direct & QA** tab (right panel).
- **Create:** "A punchy 30 second YouTube Shorts about pricing. Must mention pricing. Don't talk about competitors. No music."
- **Revise:** "make the captions bigger and yellow", "tighten the pauses and remove the ums", "the music is too loud", "stronger hook", "make it 20 seconds",
  "use a dissolve between clips", `change "Chuck craft" to "CutCraft"`, "turn captions off".
- **Point at a part:** *Tag selected clip* / *Tag playhead*, then "remove this part" or "tighten this". Without a tag, words like "the intro" or "from 0:06 to 0:12" are understood; "this part" with no tag asks which one.
- **See what it assumed** (length, format, platform limits) and **what it will check** (the requirements list; drop any you disagree with).
- **Read the quality check**: every requirement with measured value vs expected, a verdict, and whether anything outside your change moved.
- **Versions:** every edit is a version; compare any two ("what changed") and restore one (a restore is itself a new, undoable version).

## How it works (one paragraph per piece)
**Intent Engine** (`cutcraft/intent/`). Deterministic rules turn text into an `IntentSpec` (platform, format, length/cap, style, must-haves, must-nots, "open with", tone). The same text always gives the same intent.
An optional model pass (`interpret_intent` on the OpenAI-compatible provider) may *add* must-haves/tone/assumptions; its output is whitelisted, size-bounded, merged additively, and can never change a number you stated.
A user-stated cap ("under 45 seconds") is a hard requirement; a platform-inferred cap (`intent/platforms.yaml`, conservative and editable data - verify against current platform rules) is only a warning.
At most two blocking questions are ever asked (conflicting length, "no captions" + "captions"); everything else becomes a visible assumption.

**Requirements Ledger** (`intent/ledger.py`). Each requirement carries *how it is verified* (`deterministic`, `plan_structural`, `transcript`, `human_only`), its severity (MUST/SHOULD) and which agent owns the fix.
IDs are stable, so "make it 20 seconds" replaces the old duration instead of stacking a contradiction. Subjective asks ("make it funny") become `human_only` items that are never auto-passed. Stored in the project (`intent/`), included in backups.

**Master v1** (`orchestrator/`). Creation uses the template (now with the Fine Cutter). A revision or repair is built from a change-type table (`impact.py`): only the agents that own the change, plus what a timing change invalidates (captions re-time, the mix re-checks),
then render and QA. Requests the platform cannot do yet (zoom/reframe, colour, titles/graphics, sound effects, voice cleanup, VFX, translation, extra versions) are **reported with the phase that adds them**, never dropped or faked.

**QA suite** (`cutcraft/qa/`). Technical QC (existing) + every ledger requirement + a regression guard, one report, a verdict computed by code: `passed`, `passed_with_warnings`, `failed`, `needs_human`.
An unverifiable MUST is never a silent pass. Loudness and true peak are *measured on the rendered file* (EBU R128). Two extra gates re-check the QA agent itself (every active requirement was evaluated; the stored verdict recomputes identically).

**Regression guard** (`qa/regression.py`). (1) Exact: the plan is diffed against the version before your request; what each change type is entitled to touch is a table - anything else (a clip outside the tagged part, the audio mix on a captions request) is a violation.
(2) Heuristic: perceptual hashes of frames from unchanged clips outside the scope are compared between the old and new render (caption band excluded; skipped when the change restyles captions on every frame).

**Repair loop** (`orchestrator/director.py`, `qa/repair.py`). QA `failed` -> a repair run for exactly what failed, at most **2** cycles. It stops - and says why - when: the same repair was already tried and changed nothing; no automatic fix exists (corrupt file, subjective item);
or the only fix would re-plan the story and undo your request. If the guard finds collateral damage, the version is **reverted** to the one before your request (as a new, undoable version).
Measure-then-correct loudness: QA measures, the Mixer moves the loudness target to cancel the observed error (bounded +/-3 dB around the platform value, true-peak aware).

**Fine Cutter** (`agents/fine_cutter/`). Removes pauses inside speech beyond the pacing profile (punchy/balanced/calm), removes *exact* filler words (um, uh, ...) never more than 15% of words, fits a length (tighten -> fillers -> drop lowest-value non-hook clips, never below a floor), removes tagged parts, applies transitions, adds breathing room ("let it breathe").
Every edit is simulated first; edges never land inside a word; locked clips are skipped; a pacing task may not remove a real word (gate `meaning_preserved`).

**Captioner / Mixer upgrades.** Captions: style by symbolic steps ("bigger" = +20%), colour/highlight/preset/position/words-per-caption, text corrections that never touch the audio (`edit_caption_word`, undoable plan state, schema 1.2), readability repair, and "no real transcript -> captions off" on every run.
Mixer: music on/off/louder/quieter (never louder than the dialogue-priority cap), voice-vs-music balance (and an honest message when loudness normalisation makes "voice louder" meaningless), loudness correction.

**Plan & versions.** Schema 1.2 (adds `word_fixes`; 1.1 plans migrate automatically). New ops: `edit_transcript_range`, `edit_caption_word`; `tighten_silences` can be scoped to clips. A story re-plan now **keeps** your caption style, audio mix, locks, titles and sounds (`init_plan(keep_presentation)`).

## API additions
`POST /api/projects/{id}/instruct` (text, tags, answers) - `POST .../scope/resolve` - `GET .../intent` - `DELETE .../ledger/{req}` - `GET .../qa`, `.../qa/{render}` - `GET .../versions`, `.../versions/compare?a=&b=`, `POST .../versions/{rev}/restore`.
`cutcraft eval-asr REF.json HYP.json` measures word error rate and word-timing error of the transcriber on **your** footage (run it before trusting captions or word-level cuts).

## Evidence (what ran, where)
Run on Linux, FFmpeg 6.1, one CPU core, **using stand-ins for pydantic / FastAPI / pytest** because the build sandbox had no network (see STATUS: please run the real suite).
- Unit: 77 new tests (intent, scope, revision, ledger, impact, QA verdicts, requirement checks, repairs, structural regression, ASR metrics, API, archive round-trip).
- End to end on real renders (11): create passes QA with measured evidence; a captions revision changes only captions (plan equality + guard); music/unsupported reporting; tagged removal touches only the tagged clip and does not get "repaired" back;
  a story re-plan keeps caption/audio settings; questions block until answered; versions list/compare/restore/undo; a seeded loudness defect is repaired within the bound; an unfixable failure is reported once and never loops;
  a deliberately greedy agent's collateral damage is detected and reverted; fillers and a 1.4 s pause are removed without losing a real word.
- Browser (1): the Direct & QA tab drives a create and a revision in headless Chromium with no page errors.
- Phase 0 suites re-run after the changes. Four Phase 0 assertions were deliberately restated: the agent roster, schema 1.2, ten tasks, and "agent plan = legacy plan" became "same moments, same words, dead air removed"
  (the Fine Cutter now splits each chosen moment at its long pauses). Render determinism (byte-identical re-render) still holds.

## Bugs the real-media runs caught (fixed, and now covered by tests)
A story re-plan wiped the user's music and caption styling; a repair re-planned the story and undid a user's removal; a new gate judged an absolute setting instead of its own change and parked unrelated runs;
the keyword matcher passed "question about sleep" on the single word "sleep"; comma-joined clauses ("no music, must mention pricing") lost the must-have; the captioner skipped the no-transcript rule in revisions.

## Limits (read these)
- Content checks (must mention / must not mention / opens with) are **keyword proximity on the transcript, not understanding**; the report says so. A paraphrase can fail; a coincidence can pass.
- The frame comparison is a heuristic; the plan comparison is exact. A bug that changes pixels without changing the plan on a short clip may only be caught if a long-enough unchanged clip exists to sample.
- "Let it breathe" extends cut edges into the silence on each side (it cannot restore pauses already removed).
- Not in Phase 1: J/L audio-lead cuts, beat-aware cutting, reframing/zoom, colour, graphics, sound design, voice cleanup, multi-language, extra versions, VFX, plugins, collaboration.
- LLM refinement is untested against a real model (only the validation and fallback paths are). The rules-only path is what the tests exercise.
- Platform defaults (`intent/platforms.yaml`) are conservative guesses, not authoritative.

# CUTCRAFT - the AI editing studio
*An AI editor that thinks in stories, not just cuts.*

Upload talking-head / podcast footage, describe the edit, get an **editable** vertical short: story-aware cuts, word-accurate captions, music with ducking, transitions, a quality-control report - and every change (yours or the AI's) goes through one undoable operation system.

Zero paid services. Runs **on your PC (CPU)** or **inside a Kaggle notebook (T4 x2)** from the same code.

## The editor (v0.2)
Multi-track timeline (titles, video, dialogue waveform, captions, music bed, sound effects) with drag-to-reorder, edge-trim, split, duplicate, snap, zoom;
a **Transcript** tab with speaker labels, per-word confidence (low-confidence words underlined, a confidence strip on the timeline), search, click-to-seek, and text-based cut, restore and move (click a word, Shift+click to select a range);
an **instant live preview** (plays your cuts from proxies with captions, titles, music and sound effects - no render wait) plus an exact **rendered preview**;
a built-in sound-effects library (synthesised, nothing to license); per-clip voice effects (clean voice, podcast, radio, warm, denoise), fades and mute;
context inspector, keyboard shortcuts (press Space / S / Del / Ctrl+Z / Ctrl+D / M / arrows / +/-).

## Direct it in words (v0.8 - Phase 3)
The **Direct & QA** tab takes plain instructions ("make the captions bigger and yellow", "tighten the pauses", "quieter music", "make it 20 seconds", "keep me in frame", "zoom in on my face", "make it warmer", "add my name as a lower third", "clean up the audio", "add whooshes"), optionally pointed at a tagged clip or the playhead.
CUTCRAFT shows what it assumed, writes a **requirements list** it will verify, makes the smallest edit that does the job, **checks the rendered result** (length, loudness, captions, content keywords, "nothing else changed"),
repairs failures a bounded number of times, and reverts if a change touched more than you asked. Every edit is a version you can compare and restore. See `docs/PHASE1.md`.

**Subject framing (v0.6).** Each run tracks the subject (OpenCV YuNet from `CUTCRAFT_FACE_MODEL` or auto-fetched and checksum-verified when set to `auto`, otherwise a coarse motion fallback) with one-to-one motion-predicted identity matching, and the Framer writes a One-Euro-smoothed, speed- and jerk-bounded crop path with headroom/lead room inside the 4% safe area, resetting at scene cuts so the vertical crop follows you instead of sitting centred. Two visible faces that fit one wide crop become a two-person wide shot; asking to "punch in on the emphasis" splits the clip on word edges around measured audio emphasis and zooms only that piece, and shaky footage gets a smoother crop (crop-only stabilisation).
Gates measure face-in-safe-area share, pan smoothness and emphasis punch-ins; the Audio Analyst measures a music **beat grid** (BPM + beat times), and the Fine Cutter moves hard cuts onto that pulse when the brief has music or you ask to "cut on the beat". When tightening or filler removal leaves adjacent same-take jump cuts, the Fine Cutter punches the later piece in (1.08x) so the framing alternates instead of jumping, preserving custom framing and locked clips.
The Speech agent also measures **speaker turns** from the audio and labels every word, so podcast-style cuts land on a turn and keep a natural pause instead of butting a reply against the previous voice; the Framer follows the speaker when the footage shows which face is talking, and the Visual agent measures a **visual active speaker** per turn from mouth motion correlated with the audio (YuNet face tracks required; honest `none` otherwise).
Every shot also gets a measured **shot type** (close-up / medium / wide / b-roll), quality scores (sharpness, exposure, motion, noise) and a spectral-residual **saliency** centre/strength/area for non-face subjects - signals for ranking and warnings, not a verdict. With a vision model configured, each shot keyframe also gets a factual **caption** and any **on-screen text (OCR)**, cached by provider and keyframe hash and honestly `none` offline.
The Audio Analyst also measures **EBU R128 loudness** per source (integrated LUFS, true peak, loudness range) through the cached `loudness_measure` tool instead of estimating from the RMS track.
Renders then master audio in two passes: loudnorm measures the mixed audio first, the final render applies that linear normalisation plus a brickwall limiter, and the manifest records the mode and measurement (silent audio skips loudnorm instead of failing). QA requires the rendered file within 0.5 LU of the target and true peak at or below -1 dBTP.
With an embedding model configured (`CUTCRAFT_EMBED_*`), the Story Editor embeds candidate moments (`embed_text`) and records topic clusters and possible repeated takes as measured hints; offline it reports provider `none` and proceeds on the measured signals.
Feed two or more angles of the same take and the **Assembler** aligns their audio and cuts to the camera that shows the person talking, including splitting a long clip on speaker-turn boundaries, holding every shot to a minimum length, snapping switches onto measured breath edges and inserting periodic wide-shot resets when a two-face camera exists; shaky footage gets a steadier crop (crop-only stabilisation, no frame warping).
The QA report carries a **Picture check** (subject in picture, captions off the face, and honest "unverified" taste checks), and renders can be limited to a time range.
See `docs/PHASE2.md` - real-footage accuracy (including the mouth-motion visual speaker check, VLM keyframe descriptions, OCR and saliency), SFX placement and soft-transition beat sync are not verified yet.

**Finishing (v0.8).** Every create run now measures shot colour, including per-shot luma histograms and vectorscope summaries (`color_scopes`), and grades conservatively (then applies a named look at limited intensity, with scope, shot-matching, skin, exposure and legal-range gates), places requested speed changes and stepped speed ramps, and repairs measured dialogue problems (hum, hiss, rumble, clicks, level spread) with a fixed, ordered FFmpeg chain that is measured before and after.
Titles and lower thirds come from a project **brand kit** and are placed clear of captions and measured faces; built-in synthesised **sound effects** land on the cuts and the payoff, snapped to the music's measured beat, and a beat-sync request starts the music bed on its first beat with a fade-in.
The QA ledger gained colour match/exposure and graphics safe-zone checks.
Every render also picks a cover frame (`thumbnail_pick`) from measured sharpness, exposure, contrast, colour and saliency, saving it beside the render as `<render_id>_cover.jpg` with a report; an undecodable render honestly reports `none` instead of inventing a cover.
It also exports the main story cut beside the render as CMX3600 EDL, FCPXML and OpenTimelineIO JSON (`export_timeline`) with a report; transitions are flattened to cuts and captions, overlays, colour and the audio mix are listed as omitted, and an unusable plan reports `none` instead of writing a wrong timeline.
See `docs/PHASE3.md` - the colour/skin/product checks are predictions from 160x90 frame means (skin and product need a reference; no masks or LUTs), graphics zones are estimated, speed ramps are stepped (no interpolation), and dialogue/sound criteria are verified on synthetic signals.

## Agents (v0.4 - Phase 0 of the multi-agent plan)
Pressing **Generate first draft** now starts a *run*: up to seventeen agents (intake, audio, visual, speech, story, fine cut, framing, motion, colour, dialogue, graphics, captions, sound design, mix, render, QA, plus the **Assembler** for multi-camera footage) execute as visible tasks in the **Queue & agents** tab; graphics and sound design are scheduled only when the request asks for them.
Each agent has a manifest, a tool belt, an edit-operation allow-list and measurable **gates** (what was measured vs the threshold is shown); a failed gate is retried with feedback, then falls back, then stops and asks you.
Edits are atomic, attributed to the agent that made them, and can be reverted per task. Lock a track, a time range or a clip with **Lock for AI** and agents cannot change it. Choose "Ask before applying the story" to review a proposal first.
See `docs/PHASE0.md` (what exists, the evidence, what does not) and `docs/AGENTS.md` (generated roster). Check your local model with `cutcraft conformance --url http://127.0.0.1:11434/v1 --model qwen3:8b`; `cutcraft agents` lists the roster; `pip install pyyaml` if `cutcraft doctor` says the agents are unavailable.

## Projects (v0.3)
A Projects home lists every project saved on this machine (thumbnail, status, length, size, last edited) with search and sort. Work is saved automatically after every edit and the editor reopens
the last project on launch. Per project: rename, **duplicate** (safe copy; media is hard-linked so it costs almost no disk), **download backup** / **import** (.zip - also the way to move a project between a PC and Kaggle),
**free up space** (removes rebuildable previews) and **permanent delete** (shows exactly what is erased and what is rebuildable, requires typing the project name, refuses while a job is running,
reports the bytes actually freed, removes files, history and job records).

## Run it

**Windows (PC):** install Python 3.10+ and FFmpeg (`winget install Gyan.FFmpeg`), then double-click `run_windows.bat`
(or `pip install -e ".[asr,scenes]"` then `cutcraft doctor` and `cutcraft serve`). Open http://127.0.0.1:8787.
Runtime settings (LLM provider/model, ASR, …) live in a repo-root `.env` (`Copy-Item .env.example .env` to create one);
the CLI loads it automatically — variables already set in your shell win over the file. In VS Code, **F5 → "CUTCRAFT: serve"** launches the server.

**Try without footage:** `cutcraft demo`, then `cutcraft serve` - a synthetic test-pattern project appears.

**Kaggle:** upload this folder as a Dataset `cutcraft-src`, open `notebooks/cutcraft_kaggle.ipynb`, set GPU T4 x2 + Internet on, run the cells. Mode A starts the full studio (GPU 0 = faster-whisper, GPU 1 = Ollama LLM) behind a token-protected tunnel. Mode B is a batch worker for jobs packed on your PC (`cutcraft kaggle pack <project>` / `cutcraft kaggle ingest <project> <result.zip>`).

**Speech recognition & the editor brain** (both optional - the product degrades gracefully):
| Missing | What happens |
|---|---|
| faster-whisper | placeholder transcript, moments chosen from audio energy, captions off, clearly flagged in the UI |
| local LLM | deterministic rule-based planner + rule-based chat revisions |
Point `CUTCRAFT_LLM_URL` / `CUTCRAFT_LLM_MODEL` at any OpenAI-compatible server (Ollama, llama.cpp, vLLM).

## Architecture (modular - each folder can be swapped alone)
```
cutcraft/core      schemas (EditPlan etc.), timebase, ops registry, project store + undo history
cutcraft/media     ffmpeg wrapper (arg arrays only), ingest/proxy, scenes, silence + energy, subject/face tracks
cutcraft/asr       faster-whisper | sidecar/placeholder          (provider interface)
cutcraft/analysis  explainable candidate moments, resumable stage pipeline
cutcraft/brain     media brief + edit treatment + playbooks + reviewer + planner; providers: mock rules | OpenAI-compatible (Ollama/llama.cpp/vLLM)
cutcraft/learning.py  style memory: a profile derived from committed AI/human revisions (learning flywheel)
cutcraft/render    EditPlan -> FFmpeg filtergraph, ASS captions
cutcraft/qc        black/frozen/audio/duration/profile/subtitle/word-boundary checks
cutcraft/intent    text -> IntentSpec, requirements ledger, scope tags, revision interpreter
cutcraft/agents    17 agent folders (charter + skill pack + rules + gates), tool belts, bounded tool-using loop
cutcraft/qa        requirement checks, regression guard, repair planner, QA report + verdict
cutcraft/orchestrator  Master (template + change-type table), Director (instruct + bounded repair loop)
cutcraft/eval      ASR accuracy harness (cutcraft eval-asr)
cutcraft/worker    SQLite job queue + background worker
cutcraft/api       FastAPI (local-only bind, token, origin check, path whitelist)
cutcraft/kaggle    job contract (pack / run / verify), notebook launcher
cutcraft/ui        static studio (no build step)
```
Principles: the LLM decides *what*, code decides *how* - it never supplies timestamps, paths or shell commands; source time and timeline time are separate; originals are immutable; every stage caches so a crash resumes.

## Tests
`pip install -e ".[dev]" && pytest` (about 300 test functions; the original 112: timebase, ops/locks/undo, boundary snapping, planner determinism and hallucination rejection, real FFmpeg renders, injected QC defects, API security, Kaggle bundle tamper detection; Phases 1-3 add intent/QA/repair, framing/beats/diarisation/multicam, and colour/graphics/motion/dialogue/sound suites).

## Honest status
See `docs/STATUS.md` (what is verified vs not) and `REUSE_AUDIT.md` (what was taken from which repo, licences).

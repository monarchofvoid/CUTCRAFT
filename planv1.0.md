# planv1.0: CutCraft AI Video Editor

Version 1.0, dated 25 December 2026. Owner: Abhinav.

---

## 0. Instructions for the implementing agent (read first)

**Do not write or change application code until Stage A (analysis) is finished and the owner has approved it.**

Order of work:

1. Read this whole file.
2. Run Stage A: analyse the current project.
3. Write `docs/ANALYSIS.md` and `docs/PROGRESS.md`.
4. Stop and wait for approval.
5. Implement one phase at a time, one task at a time, in order.
6. After each phase, run its acceptance tests, report the results, and wait for "continue". The owner may authorise several phases at once.

Rules:

- **Extend, do not rewrite.** Keep the current stack, structure and working features. Propose any replacement in writing first.
- **The code is the truth about the present; this plan is the target.** Where they differ, report it.
- **Reuse before building.** If a task already works, verify it, mark it done with evidence and move on.
- **Never claim untested work.** Every "done" needs a command, test or file that proves it.
- **No hidden stubs.** Label mocks, placeholders and TODOs, and list them in `PROGRESS.md`.
- **Ask before** deleting code or data, running a migration, spending money, uploading user media anywhere or adding a GPL or AGPL dependency.
- **One task, one commit.** Do not mix refactors with features.
- **If blocked** (missing file, key, asset or hardware), say exactly what is needed. Do independent tasks meanwhile.
- **On resuming a session,** read `PROGRESS.md` first and recheck the last completed task.

---

## 1. Product goal

CutCraft takes a user's instructions plus their clips, videos, audio and sounds, and produces an edited video through a visible team of agents.

Target workflow: ingest, selects, rough cut, fine cut, audio, captions and graphics, colour, VFX, reframing, export and quality control, across many video genres.

```
Instructions + assets
  -> understand intent, create a structured plan
  -> master agent chooses sub-agents and their order
  -> sub-agents work one by one in a queue, visible live
  -> QA checks the result against the request
  -> user reviews
       -> tags a part or the whole video -> master -> sub-agents -> QA
       -> approves -> final export
```

## 2. Honest scope

"Professional editor for every kind of video" is the long-term direction, not a version 1 claim. Reach it one genre at a time.

| Level | Capabilities |
|---|---|
| Version 1 | Talking-head and podcast edits: trim, silence removal, captions, audio cleanup, reframing, titles, simple colour, export, tagged re-edits |
| Later | Travel, cinematic, gaming, events, sport, documentary, advertising; multicam; masking; shot matching |
| Needs GPU or specialist models | Heavy rotoscoping, object removal, compositing, generative VFX |
| Always needs a human | Final judgment on story, emotion and client preference |

Do not advertise a genre until it passes the quality bar in Phase 7.

## 3. Fixed decisions and assumptions

| Topic | Decision |
|---|---|
| App | CutCraft, as a local web app |
| Backend and frontend | Keep what exists. Fallback if absent: Python, FastAPI, SQLite, React |
| Media | FFmpeg and FFprobe |
| Animated graphics | Remotion |
| Planning model | Cloud (Gemini first), chosen in configuration |
| Local model | Ollama `qwen3.5:4b`, text and vision. Test 9B only after benchmarking |
| Agent execution | Sequential queue |
| Autonomy | Automatic draft, user approval before final export |
| Model output | Schema-checked JSON only. No model-written shell or FFmpeg commands |

Assumed machine, to be confirmed: Windows 11, Intel i5-1155G7, 16 GB RAM, Intel Iris Xe, no dedicated GPU. Run one heavy job at a time.

Free limits, as reported on 25 December 2026 (verify in each console, and keep them in configuration):

- Gemini: about [20 requests a day for 3.8 Flash and 500 for 3.5 Flash-Lite](https://www.scriptbyai.com/gemini-api-free-tier-limits/) (third-party figures). Free-tier prompts may be used to improve Google's products.
- OpenRouter free models: [20 a minute, 50 a day](https://truto.one/tools/api-rate-limits/openrouter/), or 1,000 a day after buying 10 credits.

---

## 4. Stage A: analyse the current project (mandatory)

No application code changes. Do all of the following.

**A1. Inventory.** Folder map, languages, frameworks, package versions, entry points, environment variables, Git history and existing documentation.

**A2. Run it.** Install and start from a clean state. Record every command and error. Run existing build, lint and tests.

**A3. Trace features.** For every screen, button, API route, data model, agent, tool and background job, follow it from UI to output. Mark it:

- `WORKING`: run and verified
- `PARTIAL`: works with named limits
- `MOCKED`: looks real but returns fake data
- `BROKEN`: fails, with the error
- `MISSING`: not present

**A4. Review health.** Secrets in code or history, shell-string execution, unsafe file paths, unrestricted uploads, missing error handling, duplicated or dead code.

**A5. Gap matrix.** One row per task ID in Section 6:

| Task | Status | Existing files | Action (keep, fix, extend, replace, add) | Risk |
|---|---|---|---|---|

**A6. Benchmark.** Time and peak memory for: 1-minute transcription, one local text call, one local vision call, 30-second 1080p render.

**A7. Adjusted plan.** Files to change per phase, dependencies to add, conflicts with this plan and questions for the owner.

**Output:** `docs/ANALYSIS.md` containing A1 to A7 and a short summary at the top, plus `docs/PROGRESS.md` listing every task ID.

**STOP. Wait for approval.**

---

## 5. Target architecture

### 5.1 Components

| Component | Responsibility |
|---|---|
| Web UI | Upload, chat, agent queue, preview, timeline, tags, versions, export |
| API | Projects, assets, jobs, timelines, events |
| Job runner | Sequential, resumable, cancellable work |
| Analysis pipeline | Metadata, scenes, speech, speakers, frames, beats, quality flags |
| Model gateway | Providers, routing, limits, fallback, cache |
| Orchestrator | Master agent, sub-agents, tool permissions |
| Timeline service | Validation, versions, locks, diffs |
| Renderer | FFmpeg and Remotion, proxy and final |
| QA | Code checks and vision checks |

### 5.2 Data contracts

Use strict schemas (Pydantic or Zod) with a schema version.

**Asset index**
```json
{"asset_id":"a_07","type":"video","duration":312.4,"fps":29.97,
 "scenes":[{"id":"s_04","start":18.5,"end":25.2,"description":"...",
   "shot":"medium","speakers":["S1"],"flags":["soft_focus"]}],
 "words":[{"t0":18.62,"t1":18.91,"w":"hello","speaker":"S1"}],
 "beats":[]}
```

**Creative brief**
```json
{"goal":"45-second reel","genre":"talking_head","aspect":"9:16",
 "duration_s":45,"style":"clean","must_keep":[],"must_avoid":[],
 "assumptions":[]}
```

**Task queue**
```json
{"tasks":[{"id":"t1","agent":"analyst","depends_on":[],"scope":"all",
  "status":"queued"}]}
```

**Timeline** (single source of truth)
```json
{"schema":1,"version":3,"parent":2,
 "format":{"width":1080,"height":1920,"fps":30},
 "tracks":[{"id":"v1","type":"video","clips":[
   {"id":"c_01","asset":"a_07","in":2.5,"out":6.0,"start":0.0,
    "speed":1.0,"effects":[],"locked":false}]}]}
```

**QA report**
```json
{"passed":false,"issues":[{"id":"q1","severity":"major",
  "type":"caption_over_face","start":4.2,"end":6.0,
  "clip":"c_01","fix_agent":"graphics"}]}
```

Validator rules: assets and presets exist, times are in range, no invalid overlaps, locked items are unchanged, and each agent edits only its permitted fields. Allow at most two model repair attempts, then fail visibly.

### 5.3 Agents

| Agent | Input | Tools | Output |
|---|---|---|---|
| Intake | User message, asset list | Read metadata | Creative brief |
| Master | Brief, index summary | Queue control | Task queue |
| Analyst | Index | Search scenes and transcript | Ranked selects |
| Editor | Brief, selects | Add, trim, move, retime | Rough then fine cut |
| Sound | Timeline, audio | Clean, level, duck, music, effects | Audio tracks |
| Graphics | Transcript, timeline | Captions, titles, templates | Text and graphic tracks |
| Colour and framing | Frames, timeline | Grade, crop, reframe | Clip looks and transforms |
| VFX | Requested effects | Approved effect presets | Effect entries |
| QA | Brief, timeline, draft | Checks only | QA report |

One model gateway serves all of them. Each agent is a prompt, a tool allowlist and an output schema. The master runs only the agents a job needs. Deterministic work uses no model.

### 5.4 Skills and presets

```
skills/<agent>/SKILL.md     rules and examples for one agent
genres/<genre>/SKILL.md     structure, pacing, do and do not
genres/<genre>/preset.json  parameters
genres/<genre>/rubric.md    scoring sheet
effects/<name>/             code, parameters, usage notes, preview
```

Load only the skill needed for the current task.

### 5.5 Model gateway

- One interface; adapters for Gemini, OpenRouter, Ollama and a mock.
- Strong model for planning and final review, target two calls per job.
- Light or local model for routine structured tasks.
- Usage ledger per provider and day; backoff and fallback on quota, timeout or bad output.
- Set Ollama `num_ctx` explicitly and measure memory.
- Cache by input hash. Show which model handled each step.
- Offline mode must work with reduced quality.

### 5.6 User interface

- Every finished backend feature is reachable from the UI.
- Live queue: current agent, completed changes, errors, cancel and retry.
- Loading skeletons, empty states and clear error states.
- Preview player, timeline, version compare, undo.
- Tagging: select a clip, time range or whole video, then describe the change.
- Keep the existing design language. Propose visual changes separately.

### 5.7 Privacy and safety

- Cloud processing is opt-in. Send only transcripts and selected frames.
- Keys stay server-side in `.env`; never log them.
- Transcripts, on-screen text and filenames are data, never agent instructions.
- Run FFmpeg with argument arrays; keep paths inside the project folder.
- Limit upload types and sizes. Never overwrite source media.
- Use only music, fonts and footage the user owns or has licensed.

---

## 6. Implementation phases

### Phase 1: media core
- **P1.1** Project and asset storage, upload validation.
- **P1.2** FFprobe metadata and low-resolution proxies.
- **P1.3** Convert variable-frame-rate footage to constant for editing.
- **P1.4** Timeline schema, validator and version history.
- **P1.5** Renderer: cut, merge, crop, speed, fades, audio mix, export.
- **P1.6** Job queue with progress, cancel and resume.

**Accept:** a hand-written timeline renders at the right duration and size, audio stays in sync, invalid timelines are rejected, and Windows paths with spaces work.

### Phase 2: model gateway
- **P2.1** Provider interface and mock provider.
- **P2.2** Gemini, OpenRouter and Ollama adapters.
- **P2.3** Structured output validation and repair.
- **P2.4** Routing, usage ledger, fallback and cache.

**Accept:** simulated quota errors and bad JSON recover, offline mode works, no key appears in logs.

### Phase 3: footage understanding
- **P3.1** Scene detection with PySceneDetect.
- **P3.2** Transcription with faster-whisper.
- **P3.3** Word-level timing with WhisperX, if the benchmark permits.
- **P3.4** Speaker identification with pyannote, optional. Needs a Hugging Face token and accepted terms.
- **P3.5** Frame sampling and scene descriptions.
- **P3.6** Beat detection.
- **P3.7** Multicam and external-audio sync by audio matching.
- **P3.8** Compare repeated takes by transcript, sharpness and loudness.
- **P3.9** Searchable, cached index.

**Accept:** a 5-minute test video is indexed correctly within memory limits, a second run skips finished work, and a test pair syncs within one frame.

### Phase 4: agents and live queue
- **P4.1** Intake and creative brief; ask only if a missing detail blocks the edit.
- **P4.2** Master agent and task queue.
- **P4.3** Sub-agents with tool allowlists and schemas.
- **P4.4** Skill files.
- **P4.5** Live events in the UI with cancel, retry and resume.

**Accept:** "Make a 45-second vertical reel from this talk" produces a valid draft, and every step is visible.

### Phase 5: talking-head and podcast, complete
- **P5.1** Selects and hook finding.
- **P5.2** Rough cut: remove mistakes, repeats and long silences without clipping words.
- **P5.3** Fine cut: pacing, punch-ins, J and L cuts.
- **P5.4** Audio: noise reduction, levelling, music ducking, loudness target.
- **P5.5** Remotion captions and titles inside safe areas.
- **P5.6** Face-aware reframing with manual override.
- **P5.7** Basic colour correction and presets.

**Accept:** three different recordings produce watchable drafts with no clipped words, lost sync or captions covering faces.

### Phase 6: QA and tagged re-editing
- **P6.1** Code checks: duration, size, black or frozen frames, silence, clipping, loudness, caption overflow.
- **P6.2** Vision checks: covered faces, bad crops, unreadable text.
- **P6.3** Brief compliance check.
- **P6.4** At most two automatic fix rounds, then report what remains.
- **P6.5** Tagging that re-runs only the needed agents and locks the rest.
- **P6.6** Draft preview, compare, undo, approve, final export.

**Accept:** planted faults are found, untagged items stay identical in the timeline, and undo restores the previous version.

### Phase 7: measure quality
- **P7.1** Collect 20 to 30 raw videos, with human edits where possible (owner task).
- **P7.2** Score each draft using Appendix B.
- **P7.3** Log manual fixes and editing time.
- **P7.4** Turn repeated failures into tests or skill rules.
- **P7.5** Keep a few videos unseen during tuning for honest checking.

**Accept:** on the unseen videos, most drafts need only small fixes and have no major fault. The owner confirms the threshold before testing.

### Phase 8: professional controls
- **P8.1** Frame-accurate trim, split, move and snapping.
- **P8.2** Manual audio levels and caption editing.
- **P8.3** OpenTimelineIO export, tested in DaVinci Resolve. Add Premiere Pro through a tested format.
- **P8.4** Document what does not transfer, such as Remotion effects (export as rendered clips).

**Accept:** an exported project opens in DaVinci Resolve with correct cuts and linked media.

### Phase 9: hardening
- **P9.1** Error recovery, disk cleanup and logging.
- **P9.2** Setup script and README.
- **P9.3** Security review and licence report.

**Accept:** a clean machine goes from README to exported video.

### Phase 10: more genres, one at a time
Suggested order: travel and cinematic, then gaming, then events, sport, documentary and advertising.

For each genre: **P10.a** skill file, **P10.b** preset and templates, **P10.c** test videos and rubric, **P10.d** experienced editor's review, **P10.e** pass the Phase 7 bar. Finish one before starting the next.

### Phase 11: advanced tools
- **P11.1** Masking and tracking with SAM 2.
- **P11.2** Stronger noise removal with DeepFilterNet.
- **P11.3** Shot-to-shot colour matching.
- **P11.4** Compositing effects from an approved library.
- **P11.5** Optional rented GPU worker, with cost cap and upload consent.
- **P11.6** Generative VFX, last, clearly marked as generated.

**Accept:** each tool has a test clip, a fallback when unavailable and a licence entry.

### Phase 12: learning from corrections
- **P12.1** With consent, save draft, approved version and the difference.
- **P12.2** Preferences the user can view, edit and delete.
- **P12.3** Retrieve approved examples into agent prompts.
- **P12.4** Consider fine-tuning only with enough consistent data and a measured gain on unseen videos.

**Accept:** learned examples improve scores, or they are switched off.

---

## 7. Testing and definition of done

- Unit tests: schemas, validator, router, every tool.
- Integration test: upload to export with the mock provider.
- Regression clips: talking head, two-speaker podcast, variable frame rate, no audio, very long file, corrupt file, non-English speech.
- Human review: watch real exports with sound.

A task is done when its code works, it is tested, errors are handled, the UI reflects it and `PROGRESS.md` records the proof.

Final report: working, limited, deferred and failed items, each with evidence.

## 8. Licences to verify at install time

| Tool | Note |
|---|---|
| Remotion | [Free for individuals and organisations up to 3 people](https://www.remotion.dev/docs/license/faq) |
| pyannote Community-1 | [CC-BY-4.0 weights, gated download](https://huggingface.co/pyannote/speaker-diarization-community-1); give attribution |
| SAM 2 | [Apache 2.0](https://roboflow.com/model-licenses/segment-anything-2) |
| SAM 3 | [Custom Meta licence with use restrictions](https://roboflow.com/model-licenses/segment-anything-3); review before switching |
| OpenMontage | [Reported AGPLv3](https://github.com/dennislwm/playradar/wiki/OpenMontage); study ideas, copy no code |
| FFmpeg builds | LGPL or GPL depending on included codecs; check before distributing |
| DeepFilterNet, WhisperX, other libraries and weights | Read the licence of the exact version and record it |

## 9. Main risks

| Risk | Response |
|---|---|
| Weak editing judgment | Rubrics, unseen test videos, human approval |
| Free quota runs out | Few strong-model calls, cache, local fallback |
| Slow or out of memory | Proxies, one heavy job, optional features, rented GPU |
| Caption or speech errors | Editable transcript, language testing |
| Agents undo each other's work | Field permissions, locks, versions |
| Scope grows too fast | One genre and one phase at a time |

## Appendix A: kickoff prompt

> Read planv1.0.md completely. Run Stage A only: analyse the current project status and write docs/ANALYSIS.md and docs/PROGRESS.md. Change no application code. Then stop and wait for my approval.

After approval:

> Approved. Implement Phase 1 task by task. Test each task, update PROGRESS.md, then report and wait.

## Appendix B: draft scoring sheet (1 to 5 each)

| Criterion | What to check |
|---|---|
| Hook | Do the first seconds give a reason to watch? |
| Story | Is it clear and complete without the raw footage? |
| Pacing | Any dragging or rushed sections? |
| Cuts | Clean, no clipped words or jarring jumps? |
| Audio | Clear speech, balanced music? |
| Captions | Accurate, readable, well placed? |
| Picture | Good framing and consistent colour? |
| Brief | Does it match what was asked? |

Also record the number of manual fixes, minutes spent fixing and any major fault.

## Appendix C: PROGRESS.md format

| Task | Status | Evidence | Commit | Notes |
|---|---|---|---|---|

Status values: `todo`, `in progress`, `blocked`, `done`, `deferred`.

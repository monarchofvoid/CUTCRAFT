# CutCraft QA — Problems Found by Persona Testing

**Date:** 2026-12-24 · **Tester persona:** solo creator turning a raw talking-head clip into a vertical short
**Footage:** `172.0-325.0.mp4` — 154.2 s, 640×360 @ 29.97 fps, H.264 + Opus stereo, 6.9 MB, single speaker podcast-style recording (dim blue room, handheld mic)
**Project created for the test:** `proj_bc719e89` ("QA persona test - attached video") in the local workspace
**Stack under test:** `cutcraft serve` backend (0.8.0, faster-whisper:small:cpu, llama3.1:8b via Ollama) + Vue studio (Vite dev on :5173 proxying to :8787, and the production build served same-origin from :8787)
**Method:** created the project, uploaded the file through the real API, then drove the UI in a real browser through the whole creator arc — ingest → analyze → generate draft → edit (trim/split/speed/undo) → transcript → grease-pencil mark → instruct → run/relay → cancel/retry → preview + final export → projects search/sort → history/style. Console, network and server job/run state were inspected at each step.

Severity: **P1** blocks or strands the user · **P2** degrades the core loop · **P3** polish/edge. Status: **Fixed** = fixed and re-verified during this session · **Open** = recorded only.

---

## Fixed during this session

### 1. Transcript panel rendered no words at all — P1 · Fixed
- **Steps:** finish analyze → open Transcript tab.
- **Actual:** only the filename rendered; 0 of 478 words visible.
- **Cause:** `TranscriptPanel` destructured the API shape wrongly — `analysis.transcripts` is `{ assetId: { words: [...] } }`, but the panel iterated the Transcript object itself as if it were the word array.
- **Fix:** iterate `tr.words`; added regression tests with the real API shape (`TranscriptPanel.test.ts`, incl. click-seek mapping and cut-word marking). Re-verified live: 478 words render, click seeks, current word highlights.

### 2. `GET /api/projects/{pid}/qa` always 404 — P1 · Fixed (backend)
- **Steps:** render anything (reports are written), open Direct & QA.
- **Actual:** "no QA report yet" forever, despite `reports/qc_<render_id>.json` existing on disk.
- **Cause:** two QC writers exist — `qc/checks.py` writes `reports/qc_<id>.json`, `qa/suite.py` writes `reports/qa_<id>.json` — but the `/qa` reader only globbed `qa_*.json`.
- **Fix:** `latest_qa` accepts both prefixes newest-first; `qa_report` tries `qc_` then `qa_`. Re-verified: endpoint returns the latest report (200).

### 3. Style tab "Save treatment" always failed with 422 — P1 · Fixed
- **Steps:** Style tab → change anything → Save treatment.
- **Actual:** `422 Unprocessable Content` on `PUT /treatment` every time.
- **Cause:** the panel invented fields (`pace`, `music_mood`, `caption_preset`, `notes`) that don't exist on the strict `Treatment` model (a generated plan document: `style` Literal, `aspect`, `target_s`, structure/pacing/direction/risks…).
- **Fix:** panel rewritten against the real model — editable style/aspect/target length, read-only structure/pacing/direction/risks, save sends the full loaded document with steered fields overwritten. Re-verified save round-trip both ways via UI + API.

### 4. Double captions in Rendered preview — P2 · Fixed
- **Steps:** Render preview → switch to Rendered preview → play.
- **Actual:** burned-in rendered captions and the live caption layer rendered on top of each other (two overlapping texts).
- **Fix:** live caption layer is suppressed in rendered view. Re-verified: single caption text in rendered playback.

### 5. Story candidates all read "Untitled" — P2 · Fixed
- **Steps:** analyze → Story tab.
- **Actual:** 35 candidate cards, every one "Untitled" with no rationale — useless for choosing moments.
- **Cause:** card read `c.summary`/`c.rationale`, which don't exist on the `Candidate` model.
- **Fix:** cards now show the transcript excerpt, time range, score % and reason codes from the real fields.

### 6. Project inspector dimensions blank — P2 · Fixed
- **Steps:** deselect everything → Project inspector.
- **Actual:** Width/Height/Aspect empty.
- **Cause:** profile lives on the plan (`plan.profile`), not the project summary the panel read.
- **Fix:** read `pd.plan.profile` first (also fixed the same wrong source for the stage aspect ratio).

### 7. Timeline zoom slider stretched full-width — P3 · Fixed
- Range input took 100% width from base CSS despite the width utility. Fixed with explicit width.

### 8. Dev-server base broke all routing after cutover — P2 · Fixed
- `base: '/static/dist/'` applied to the dev server too, mounting the app under that prefix (404s on `/projects/...`). Base is now conditional: `/` in dev, `/static/dist/` for builds.

### 24. Video appears stuck/frozen while captions and audio keep running — P1 · Fixed after report
- **Report:** "the video is not even running properly in the editor, the captions are the audios are but the video is like stuck most of the time."
- **Diagnosis (instrumented live playback):** the active `<video>` element advanced smoothly, but the monitor issued **2–3 corrective seeks per second** and `readyState` oscillated 4 → 1, so frames repeatedly froze while the rAF-driven timecode/captions marched on. Cause: `Player.t` was advanced by `requestAnimationFrame` dt and `syncVideo` seeked the element whenever drift exceeded 0.35 s (0.08 s while momentarily paused) — two clocks fighting, amplified by the paused-branch seek firing during buffering.
- **Fix:** the active video element is now the master clock while playing (`Player.t` derives from its `currentTime`); corrective seeks only on >1.5 s drift, throttled to one per 800 ms and never while a seek is in flight; inactive A/B elements are paused on swap; on clip swap the element seeks once to the expected source position.
- **Re-verified:** 0 seeks over 7 s of playback (was 18), smooth readyState-4 advance, clean A/B swap at clip boundaries with the inactive element paused, captions in sync, no console errors.

Note: proxies are capped at 720p by the backend derive stage, so decode load was not the cause; assets without a proxy show the "Proxy not built yet" note and a black stage (by design — originals are not servable).

---

## Open issues

### 9. Agent runs fail the `av_sync_ok` gate on a file that passes QC — P1 · Open (backend)
- **Steps:** generate draft → change clip 2 speed to 1.25× → grease-pencil mark → Direct: "tighten the marked section" → run executes (fine cut splits clips, 29.3s → 24.3s) → Render preview task fails: `gate failed: av_sync_ok (9464 ms apart)`. Retry fails identically and deterministically.
- **Expected:** render gate agrees with the worker QC, or the failure explains itself.
- **Actual:** the *identical* rendered file (same SHA-256) passes the worker QC 10/10 (`POST /render` preview and final both succeed, QC `passed`). The run engine's `av_sync_ok` gate reports audio/video 9.46 s apart. Likely a stream-start-time comparison bug in the gate for plans with speed changes / many splits / Opus audio.
- **Impact:** every agent run that reaches render on such a plan strands at `awaiting_user` (see #10); QA task never runs.

### 10. Run strands at `awaiting_user` with no actionable task — P1 · Open (backend+UI)
- **Steps:** same run as #9.
- **Actual:** run status `awaiting_user`, banner says "Approve or reject the highlighted task to continue", but no task is awaiting — Render preview is `failed`, QA is `queued`, and no Approve/Reject buttons exist. The only way forward (Retry, visible on the failed task) is not mentioned by the banner. Retry re-fails (#9) and the run falls back to `awaiting_user` again. Relay strip shows the red failed station correctly, but the run-level state is a dead end for a user who doesn't read task rows carefully.

### 11. Instruct blocks the HTTP request for minutes with no progress or cancel — P1 · Open (backend+UX)
- **Steps:** Direct → mark a range → "tighten the marked section" → Apply.
- **Actual:** the composer shows only "Working…" for ~3.5 minutes. No run exists in Run/Relay during this time (the run row appears only after the intent stage completes), no progress %, no cancel button, no timeout. A user cannot tell whether anything is happening or abandon the attempt.
- **Expected:** instruct returns/starts a tracked run immediately (like generate/revise jobs) with relay progress and Cancel.

### 12. Analyze/generate progress freezes at one stage for minutes — P2 · Open (backend progress reporting)
- Analyze sat at `colour 70%` for ~190 s of the ~210 s job; generate sat at `story 35%` for ~160 s. Stage name/message update (good), but the percentage is fiction during the longest stages. Users will assume a hang.

### 13. `/qa` 404 in the console on every editor open — P2 · Open (UX noise)
- DirectView mounts hidden (`v-show`) and fetches QA immediately; projects without reports log a failed-resource 404 in the console every visit (caught in code, but the network error is noisy and looks like a bug). Defer the fetch until the tab is first shown or a render exists.

### 14. Misleading empty-timeline copy when footage exists — P2 · Open (copy)
- With footage uploaded and analyzed but no edit yet, both stage and timeline say "Add footage on the Media tab…" — the footage is already there. Expected: "Generate a first draft on Story, drag a moment here, or drop footage onto the timeline."

### 15. No feedback when clicking a cut transcript word — P2 · Open (UX)
- 379 of 478 words are outside placed clips in this edit (correctly struck through). Clicking one does nothing at all — no seek (correct), but also no hint. A toast like "That word isn't in the current cut" would close the loop.

### 16. Marks silently orphan when the agent rewrites clips — P2 · Open (UX)
- After the revise run replaced the clips, the clip mark's bracket collapsed to zero width at the timeline edge (its `clip_id` no longer exists). Stale marks should expire, remap, or be flagged in Direct instead of rendering invisible.

### 17. Sounds/music inaudible in live preview — P2 · Open (backend whitelist)
- The video element plays clip audio, but timeline sounds and the music bed are silent in Live preview. Partly by design (approximate badge), but a user who sets a music bed in Sounds gets no audible feedback. Root cause: `assets/audio/` and SFX files are outside the media `SERVED` whitelist, so WebAudio cannot fetch them. Needs a serving decision (serve `assets/audio/` + sfx dir read-only) plus WebAudio mixing.

### 18. Uploads have no progress — P3 · Open
- Media/Sounds uploads use fetch FormData: blind spinner text ("Uploading…") for the whole transfer. Fine at 7 MB; a 500 MB file would look hung. Spec asked for XHR progress.

### 19. Timeline lacks context menu, multi-select, auto-scroll — P3 · Open
- Right-click on a clip offers nothing (split/duplicate/mute/lock/mark/delete all exist as buttons/keys but undiscoverable in place). No multi-select. Playhead can scroll out of view during playback on long timelines (no follow toggle). Items are not keyboard-focusable with accessible names.

### 20. Monitor lacks volume, fullscreen, safe-area guides — P3 · Open
- Transport has no volume control (system volume only), no fullscreen, no title/action safe-zone overlay — all expected pro-preview affordances, listed in the upgrade spec.

### 21. Instruct completion is unexplained when a run gates — P3 · Open (UX copy)
- After Apply, Direct returns to idle with empty proposals and no message; the run sitting at `awaiting_user` is only discoverable via the Relay strip/Run tab. "Working…" → silence. A line like "Run started — watch it in Run" (or linking the relay) would close the loop. Related: the QA banner text in #10.

### 22. Projects list renders all 203 cards at once — P3 · Open (perf)
- The workspace has 203 projects; the grid renders every card (no pagination/virtualization). It worked (~1.8 s), but will not scale and makes first paint heavy.

### 23. Default stage is 9:16 before any plan exists — P3 · Open (expectation)
- A brand-new project with landscape footage opens with a portrait stage (pillarboxed with huge black bars) because the default profile is vertical. Defensible for a shorts tool, but a first-time user with landscape footage sees no explanation. The empty-state copy could name the output aspect.

---

## What worked well (verified happy paths)

- Ingest: 6.9 MB file probed correctly (duration, codecs, `av_offset_ms` −16 ms detected).
- Analyze: proxy + thumbnail built, real ASR (478 words, no placeholder), 35 scored candidates with reason codes, loudness measured.
- Generate: brief → 29.3 s draft vs 30 s target; LLM story stage completes via the real local model.
- Editing: timeline render, click-select, ruler seek to the exact frame, keyboard split (S) and undo (Ctrl+Z) round-trip through ops, speed change persists, inspector trims commit on change, drag trim/move/timed edits with Esc-cancel.
- Playback: live preview follows cuts (A/B swap), captions sync with word highlight, waveforms drawn, rendered preview switches cleanly with QC pass toast.
- Grease pencil: ruler drag + clip click marks render as numbered yellow brackets; tags resolve server-side to the exact marked range (1667–5278 ms); agent revise tightened the cut (29.3s → 24.3s) inside the marked scope.
- Run system: relay strip live during run, task retry/cancel work, past runs listed, History shows revision timeline with actors/labels.
- Export: preview + final + Shorts preset renders complete with loudness/QC surfacing and working downloads; past exports listed.
- Projects: search filters, no-match state, name sort, create dialog navigates into the new project.
- Keyboard: J/L exact 1 s steps, Home/End, Ctrl+K palette, `?` sheet, Esc layering all behave.
- Responsive: <1100 px drawer mode keeps the editor usable full-width.
- Style tab: treatment reads the real plan (structure/pacing/direction/risks) and brand kit loads/saves.

## Environment notes

- Test project `proj_bc719e89` was left in the workspace with its generated draft, marks are session-only (not persisted), and the run was cancelled by the tester. Re-running analyze on the golden demo project earlier in the session replaced its seeded transcript with real ASR output (0 words — synthetic tone footage); that project is a throwaway copy among 203.
- Two dev servers were used: Vite dev (:5173, HMR) for most checks and the production build served by FastAPI (:8787) for the cutover check; both behaved identically for the flows above.

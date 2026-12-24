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

## Fixed in the foundation pass (2026-12-24)

### 9. Agent runs fail the `av_sync_ok` gate on a file that passes QC — P1 · Fixed (backend, root cause corrected)
- **Original hypothesis was wrong.** The gate was right: probing the preserved render showed video ending at 14.93 s vs audio 24.40 s (9464 ms). The renderer built speed-change video with a bare-constant `setpts=1.2500`, collapsing the sped clip to ~1 frame; audio (`atempo`) was correctly retimed. Worker QC passed because it only compared *container* duration (the longest stream) against plan and never looked at per-stream durations.
- **Fix:** `setpts=PTS/{speed}` in `render/ffmpeg_renderer.py` (all three video chains); QC gained an `av_sync` per-stream-end check (`qc/checks.py`) so worker QC catches truncation too; regression test `test_constant_speed_video_not_truncated` + tightened the useless 30000 ms drift assertion in `test_r52_motion.py` to 250 ms.
- **Re-verified:** fresh preview render on the QA project: QC `av_sync passed — video ends 72.30s, audio ends 72.29s (8 ms apart)`; full agent runs in `test_phase0_e2e`/`test_phase1_e2e` now complete their renderer tasks (previously stranded forever).

### 10. Run strands at `awaiting_user` with no actionable task — P1 · Fixed (UI)
- **Cause:** the engine parks runs at `awaiting_user` for two different reasons (`needs: approval` vs `needs: decision` on a failed task), but the snapshot doesn't surface `needs` and the banner hard-coded approval wording. Retry (and Skip, valid on failed tasks) existed but were never mentioned.
- **Fix:** QueueView derives the needed action from task states: approval wording only when a task is `awaiting_approval`; otherwise the banner names the failed task, its error, and Retry/Skip. Retry is now the primary button; Skip is offered on failed tasks too.

### 11. Instruct blocks the HTTP request for minutes with no progress or cancel — P1 · Fixed (backend+UI)
- **Fix:** `POST /instruct` now validates synchronously (same 409/422/404 codes) then enqueues a worker job (`instruct` kind) and returns `{job}` immediately, like generate/revise. Intent interpretation runs on the worker with progress ticks; the director result lands in the job row. New `POST /api/jobs/{jid}/cancel` + cancel-safe worker loop (a cancel landing mid-LLM-call also cancels the just-created run). Direct shows stage + elapsed seconds + Cancel while working.
- **Re-verified live:** Apply → "interpreting your instruction · 3s" + Cancel during a real LLM call; cancel → job `cancelled` server-side, run auto-cancelled, UI back to idle. Regression test `test_instruct_job_runs_on_worker_and_cancel_wins`.

### 12. Analyze/generate progress freezes at one stage for minutes — P2 · Fixed (backend+UI)
- **Cause:** equal per-stage ticks emitted *before* each stage; ASR/colour/VLM tails had none (bar froze at the stage's start fraction; langid/vlm/ocr/active_speaker were unticked entirely).
- **Fix:** pipeline ticks the tail stages (13 ticks/asset); while the ASR-thread join blocks, progress creeps asymptotically toward the next tick with elapsed time in the message; the editor's job bar shows elapsed time (`analyse: colour · 1m 12s`) so legitimately long stages read as working, not hung.

### 13. `/qa` 404 in the console on every editor open — P2 · Fixed
- DirectView now fetches QA lazily on first showing the Direct tab (per project), not on mount. No 404 noise on plain editor opens.

### 14. Misleading empty-timeline copy when footage exists — P2 · Fixed
- Stage and timeline empty states branch on whether footage exists: with footage → "Your footage is ready — generate a first draft on Story, drag a moment here, or drop footage onto the timeline. Output is 9:16 … unless you change it in Style." (Also covers #23's aspect explanation.)

### 15. No feedback when clicking a cut transcript word — P2 · Fixed
- Clicking a cut (struck-through) word now toasts "That word isn't in the current cut" instead of silently doing nothing.

### 16. Marks silently orphan when the agent rewrites clips — P2 · Fixed
- Stale clip/element marks render as dashed red "!" brackets on the timeline (with an explanatory tooltip, min-width so they're visible), are flagged " (gone)" in Direct's chips, and are excluded from instruct tags so a dead `clip_id` can't fail a whole instruction. Time-range/track marks unaffected.

### 17. Sounds/music inaudible in live preview — P2 · Fixed (no whitelist change needed)
- Investigation: music/SFX assets already live under `assets/music/`, which IS served; no preview mixing existed at all. New `previewAudio.ts`: a WebAudio graph (master gain → destination) schedules the music bed (looped from `music_src_in_ms`, `music_gain_db`) and timeline sounds (start/src/gain/fades approximated, mute respected) synced to `Player.t`, rescheduled on play/seek/plan-change, stopped in Rendered view (audio baked in). Clip dialogue still comes from the `<video>` elements. Verified: playback with an SFX on the timeline runs error-free; actual audibility is by construction (same-origin fetch + decode), not headphone-verified in the test browser.

### 18. Uploads have no progress — P3 · Fixed
- Uploads now use XHR with progress events; Media and Sounds show "Uploading… N%" during transfer (same error shape as fetch).

### 19. Timeline lacks context menu, multi-select, auto-scroll — P3 · Fixed
- Right-click a clip/sound/title: context menu with Split at playhead / Duplicate / Mute / Mark for instruction / Delete. Shift+click multi-selects (dashed outline); Delete removes all selected (one op each — undo steps per clip). "Follow playhead" toggle (persisted, on by default) keeps the playhead in view during playback. Items are keyboard-focusable (`tabindex`, role, aria-labels; Enter/Space selects). Also replaced a native `prompt()` on title double-click with select + open-inspector (no native dialogs).

### 20. Monitor lacks volume, fullscreen, safe-area guides — P3 · Fixed
- Transport gained a volume slider (drives both `<video>` elements and the WebAudio master gain; persisted), a fullscreen-stage button, and a safe-area toggle overlaying title-safe (5%) / action-safe (10%) guides on the stage.

### 21. Instruct completion is unexplained when a run gates — P3 · Fixed
- Direct now ends every instruct with an explicit outcome: "Run started — watch it in the Run tab.", an unsupported-request explanation, or a "nothing to do" hint; failures surface the job error. (With #10/#11, runs are also visible/progressing immediately.)

### 22. Projects list renders all 203 cards at once — P3 · Fixed
- Incremental rendering: first 24 cards, then "Show more" (+24) with a "Showing X of Y" count; resets on search/sort change. Verified live (24 → 29 with probe projects, probes deleted after).

### 23. Default stage is 9:16 before any plan exists — P3 · Fixed
- Empty-state copy now names the output aspect ("Output is 9:16 (vertical short) unless you change it in Style") in both the no-footage and footage-ready variants.

### 25. Mixer agent crashes on music up/down/add and on loudness repair — P1 (found via test_phase1_e2e) · Fixed
- Two pre-existing crashes, masked while runs stranded at the renderer gate (#9): (a) `AttributeError: 'AudioMix' object has no attribute 'duck_depth_db'` — mixer/op still referenced a schema field that no longer exists (ducking depth is renderer-fixed sidechain compression); removed from `agents/mixer/impl.py` `want` and the `set_audio_mix` op params, regenerated `docs/AGENTS.md`. (b) `NameError: 'ctx'`/`'AgentContext' object has no attribute 'brief'` in loudness `_correct` — platform now comes from the directive param only.
- **Impact before fix:** any "music too loud/quieter", "add music", or loudness-repair run failed its mixer task and stranded at `awaiting_user`. `test_phase1_e2e` (11/11) passes: repair loop, unfixable-failure, collateral-damage, music-quieter all green.

### 26. Fine cutter leaks edits outside a tagged scope — P1 (found via test_phase1_e2e) · Fixed
- `_snap_cut_edges` (zero-crossing trims), `_punch_in` (zoom), `_fit` (whole-plan tighten + scope-blind drop/trim), and `_tiny` all ignored the run's `scope_clip_ids`. On a tagged "remove this part", out-of-scope clips got split/trimmed/zoomed → QA `scope_unchanged` failed → Director reverted everything, silently un-removing the requested clip (verdict `failed`, all tasks "done").
- **Fix:** all four passes now restrict to scope (split descendants stay in scope, as before). Verified: tagged removal verdict `passed`, victim removed, other clips byte-identical.

### 27. Stale tests masking real behaviour — P3 · Fixed
- `test_phase0_e2e`: expected task display order updated to the template's canonical order (dialogue_engineer before framer — identical on the clean tree; never caused by this pass), and the legacy-parity containment gained a ±100 ms tolerance (legacy bounds from transcript words, fine cutter from audio-silence frames; observed drift 14 ms). `test_render_api::test_ui_assets_cannot_be_served_stale` referenced the deleted legacy `ui/js/util.js`; it now probes `ui_version()` with a temp file (serving contract unchanged: no-store index, `?v=` URLs, no-cache static).

---

## Open issues

None remaining from the persona test. Notes: multi-delete undo is per-clip (sequential ops); live-preview SFX/bed mixing is approximate by design (no ducking in preview); the `determinism`-marked renders remain occasionally flaky (see `docs/STATUS.md`).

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

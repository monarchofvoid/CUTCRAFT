# Phase 2 - Perception, speakers, pulse, shots, multicam & stabilisation (v0.7.0, complete)

The plan's Phase 2 is broad (diarisation, beats, multicam, a perceptual reviewer). This release ships all of it as seven
slices end to end - subject tracks in, animated crop out; music pulse in, cuts measured against it; speaker turns in,
words labelled and pauses kept human; shots in, label and quality scores out; a picture check next to the QA report;
matching angles in, speaker-following cuts out; shaky footage in, a gliding crop out. What is measured, what is
approximated and what is still not built is stated below, not implied away.

## What you can do now

- Ask for it in words: "keep me in frame", "follow the speaker", "zoom in on my face", "punch in", "crop tighter".
  `framing.auto` and `framing.focus` are supported change types now (they were "unsupported, Phase 2" in v0.5).
- Every new run frames the video: a **Framer** task runs between the Fine Cutter and the Captioner in the
  `shorts_talking_head` template; for a multi-camera take the **Assembler** picks the speaker's angle first.
- The rendered crop follows the subject with smooth, speed-bounded panning instead of a static centre crop, and
  **holds steadier on shaky footage** (crop-only stabilisation, no frame warping).
- Every real transcript gets measured speaker turns: words carry `speaker`, clips cut on the turn, and the Framer
  follows the speaker whenever the footage itself shows who is talking.
- Every shot is measured: close_up / medium / wide / b_roll from the face size, plus sharpness, exposure, motion and
  noise scores (signals, not truth).
- Feed several angles of the same take: their audio is aligned, and the cut switches to the camera that shows the
  person talking (whole clips switch at existing cut boundaries, so the audio never jumps).
- The QA report carries a **Picture check**: subject-in-picture share and whether captions sit over a face, plus two
  honest `unverified` taste checks (no vision-language model is configured).
- Render any time range (`start_ms`/`end_ms`) for a fast look at one moment; the rendered preview and the final now
  have a measured parity test (SSIM), not just a promise.

## Pieces

**Subject tracks** (`media/faces.py`, analysis stage `faces`, `analysis/faces_<asset>.json`). Frames are sampled at
2.5 fps (capped at 600 samples) through FFmpeg into JPEGs. Two providers write the same data:
- `yunet`: OpenCV `FaceDetectorYN` when `CUTCRAFT_FACE_MODEL` points at a YuNet ONNX file (the OpenCV Zoo model,
  Apache-2.0). Up to three tracks, kept if they have 2+ hits, largest area first.
- `motion`: no model configured - the centroid of moving pixels is tracked instead. Coarse, honest, keeps a subject
  roughly centred; the Visual Analyst says which provider ran.
Tracks are `FaceTrack {track_id, asset_id, boxes: FaceBox {t_ms, x, y, w, h, score}}`, normalised 0..1, integer ms.
The stage is cached like every other stage (`STAGES["faces"] = "1"`).

**Visual Analyst v0.2** calls `detect_faces` + `get_scenes` and gates the index (`face_index_ok`: times strictly
increasing, boxes inside the source). It warns when only the motion fallback ran, or when no detector was available.

**Framer agent** (`agents/framer/`, v0.4). Per clip: if one subject track lives inside the clip's measured speaker turns
and outside the other speakers' turns, follow that track (**active speaker**); otherwise, if two or more faces are
visible and one 1.0x-wide crop can hold them all inside the safe area, frame their combined bounding box as a
**multi-person wide shot**; otherwise follow the largest subject track and report the mapping as ambiguous. Smooth the
subject x/y with a **One-Euro filter** (low-pass whose cutoff rises with speed, so the camera is smooth when still and
follows a real move at once), add **headroom** above the face and **lead room** ahead of horizontal motion, and clamp
every key so the face box stays inside the 4% **safe area**. Emit keys every 400 ms plus the clip edges, cap pan speed
at 0.45 of the frame per second **and jerk at 5/s^2**, and apply `set_crop_path`. The path filter, velocity and output
**reset at every measured scene cut** (`scene_index.json`), so a cut never pulls the camera across it. "Zoom in/out"
multiplies the crop zoom by 1.15 (max 2.5). A Brain-requested **emphasis punch-in** (`framing.focus` action
`punch_in`) splits an unlockable clip on word edges around measured `audio_events` emphasis spans with `split_clip`
and punches only the middle piece in by 1.25x (capped by `max_zoom`, at most three per clip, untouched pieces >= 400
ms). Locked clips and blur-fit shots are skipped. If `estimate_shake` reports the clip's measured shot motion at or
above 0.02, the Framer lowers the One-Euro cutoff and drops focus moves under 0.01: the virtual camera glides over the
jitter. That is **crop-only stabilisation** - frames are never warped or resampled differently, so it cannot introduce
warping artifacts. A static two-shot whose faces do not fit one wide crop cannot be split by geometry; that needs
visual speaker detection (lip movement), which is not built - the framer keeps the dominant subject instead of
pretending. The subject tracker (`media/faces.py`, stage `faces` **v3**) now matches all detections in a frame
one-to-one against velocity-predicted track positions, so a new face is never swallowed into an existing track and
two moving people keep their identities (no single-detection greedy `_match`).

**Crop path** (schema 1.3). `CropSpec.path: list[CropKey]` (source ms + focus point, empty = static framing). The
new op `set_crop_path` validates strictly increasing times inside the clip and stores the mid key as the static focus,
so the live preview and older readers show a representative frame. Plans at 1.2 and older migrate automatically
(`editplan.pre-1.3.bak.json` is kept).

**Renderer.** When a path exists, the crop x/y are FFmpeg expressions in output time (piecewise-linear between keys,
commas escaped, clamped to the frame); otherwise the existing static crop is used unchanged. `crop_window` math is
shared, so zoom/aspect behaviour is identical in both modes. The live browser preview stays static (it uses
focus_x/focus_y) - the rendered preview and final show the motion.

**Beat grid** (`media/beats.py`, analysis stage `beats`, `analysis/beats_<asset>.json`). `audio_analyst` v0.2 measures every
music asset with `detect_beats` (readers: `get_beat_grid`). The detector is numpy-only: spectral-flux onsets (32 ms window,
10 ms hop), autocorrelation tempo with fractional lags, a tempo prior, dynamic-programming beat tracking, then each beat is
snapped to the strongest nearby energy onset. Constant tones and other pulse-less material return an empty grid
(`provider: "none"`) instead of inventing a tempo; the advisory `beat_grid_valid` gate checks order, source bounds,
40-220 BPM and spacing. A midpoint test doubles a half-tempo lock (the classic 160 -> 80 octave error) when every
interval has a real onset in the middle. The stage is cached like every other stage (`STAGES["beats"] = "1"`).

**Jump-cut punch-in** (`fine_cutter` v0.3). Tightening or filler removal that leaves adjacent same-take pieces with a
removed gap (over 120 ms, hard cut, default 1.0x fill framing, unlocked) punches the later piece to 1.08x so the
framing alternates and the cut reads as intentional; custom framing and locked clips are preserved. The
`jump_cuts_disguised` gate checks changed jump cuts and the agent's `punch_ins` claims against the final plan. Split
pieces from `edit_transcript_range`, `tighten_silences`, `split_clip`, `set_speed_ramp` and `move_transcript_range`
now use deterministic IDs (`_piece_id`) so ops that target them replay identically in the engine.

**Beat-aware cutting** (`fine_cutter` v0.2, `timing.beat_sync`). Every create run whose brief asks for music, and any
edit that says "cut on the beat" / "beat-sync the cuts", runs a beat-sync pass after the pacing edits. For each hard
cut it finds the nearest measured beat; if it is within 80 ms it moves the outgoing clip's tail by that amount - but
only into measured silence (or a word-free gap, using the transcript), never past the next clip's head, never below
the minimum clip length, and never inside a locked clip. Soft transitions are left alone (a blend has no single beat
moment). Cuts that cannot move safely stay where the speech needs them and the run says how many. `beat_alignment_ms:
40` and `beat_snap_ms: 80` live in `agents/fine_cutter/rules.yaml`.

**Diarisation** (`media/diarisation.py`, analysis stage `diar`, `analysis/diar_<asset>.json`). Continuous speech runs
(words merged across gaps <= 200 ms) are described by mean MFCCs (26 mel bands -> 13 cepstra, c0 dropped so the
microphone level does not count). Average-linkage agglomerative clustering chooses the speaker count from the largest
jump in merge distance; splitting requires both a 10x jump and a real absolute separation, so one voice stays one
speaker (a synthetic monologue with different vowels and breaths measures a 5x jump and stays S1). Up to 60 speech runs
are clustered and the rest join the nearest centroid; clusters below 10% fold into the nearest big one. Turns break on
a speaker change or a pause over 700 ms. `transcriber` v0.2 runs `diarize` after ASR and persists the labels on
`Word.speaker` (the field already existed); the stage is cached (`STAGES["diar"] = "1"`) and is invalidated when a new
transcript is written. Tools: `diarize`, `get_speakers`; the blocking `speaker_labels_consistent` gate checks ordered
turns and that every word sits inside a turn of its own speaker.

**Speaker-aware cutting** (`fine_cutter` v0.2). `tighten_silences` gained `turn_keep_ms`: at a measured speaker change
the cutter keeps 220 ms of pause on each side instead of the pacing profile's 80-200 ms, so a reply is never butted
against the previous voice. The split itself is the cut, which therefore lands on the turn. The advisory
`turn_pauses_natural` gate re-measures the timeline: at a speaker switch inside one take the pause between the two
voices must be >= 300 ms for a two-speaker asset.

**Shots and quality** (`media/shots.py`, analysis stage `shots`, `analysis/shots_<asset>.json`). FFmpeg decodes 2 fps grey
frames at 160x90 into a raw buffer; numpy measures each shot: **sharpness** (variance of the Laplacian, higher = crisper,
not 0..1), **exposure** (mean luma / 255), **motion** (mean frame-to-frame change, a shake/handheld proxy) and **noise**
(mean high-frequency residual). The shot type is read off the largest face box inside the shot - `close_up` at >= 0.45 of
the frame height, `medium` at >= 0.18, `wide` below, and `b_roll` when a real face detector found no face. With the motion
fallback (no model) the type stays `unknown`: a motion blob does not know how big a face is. Tools: `measure_shots`,
`get_shots`; `visual_analyst` v0.3 runs it after scenes/faces and gates `shot_labels_assigned` (>= 95%, skipped without a
face model) and `quality_scores_present` (all scores finite and non-negative, exposure 0..1). Scenes and faces invalidate
the stage. VLM keyframe descriptions need a vision-language provider, which is not configured.

**Perceptual review** (`qa/perceptual.py`, `QAReport.perceptual`). Two checks are real geometry, computed from the same
crop and face tracks the gates use: `subject_in_picture` (share of face samples inside the output canvas, threshold
**98%**) and `captions_clear_of_subject` (share of word times whose nearest face lands in the caption band, threshold
**5%**). Two checks need a vision-language model and return `unverified` with the reason instead of a fake score:
`hook_visually_engaging` and `look_consistent`. The reviewer is **advisory**: it never changes the verdict. The QA suite
fills the block and adds picture warnings to the summary; the Direct & QA tab shows it as "Picture check".

**Range render and preview/final parity.** `render()` takes optional `start_ms`/`end_ms` (source-of-truth timeline ms);
the manifest records both plus `full`, QA is skipped for a partial render (`qc: null`) and the regression baseline ignores
range renders. The API validates `end_ms > start_ms`; the Direct tab has range inputs. `tests/test_phase2_render.py`
renders the same plan as a half-size preview and a full final and compares frames with SSIM (**>= 0.95** required,
0.9967 measured): same filtergraph, so the preview really predicts the final.

**Multicam** (`media/multicam.py`, project-level `analysis/multicam.json`). Footage with audio is cut into 50 ms log-RMS
envelopes; FFT cross-correlation aligns every other camera to the first (`cam_ms = ref_ms + start_ms`) and only lags with
normalised correlation **>= 0.6** and 2 s of overlap join a group, so unrelated footage stays independent. Per camera,
the speaker labels from its own diarisation are mapped onto the reference's labels by turn overlap; a camera "shows" a
speaker when exactly one face track covers that speaker's turns and not the other's (the Framer's rule). The
**Assembler** agent (v0.2) then walks the cut: for each clip it plans a shot per measured speaker turn in the reference
clock, keeps the current angle when it shows the speaker, otherwise switches to the camera that does, and splits a long
clip at each planned turn boundary with `split_clip` before pointing each piece at its camera with `set_clip_source`
(validated: role/duration, >= 200 ms, crop path cleared). Shots under `min_shot_ms` (1200 ms) hold the previous angle,
angle changes snap onto a nearby measured breath edge (`breath_snap_ms`, 150 ms) when both shots stay long enough, and
every `wide_shot_every_ms` (15 s) a `wide_shot_ms` (1.2 s) reset uses a camera with two or more face tracks. Tools:
`sync_cameras`, `get_multicam`; gates `multicam_synced` (min confidence), `angle_switches_on_turns` (an angle change
within **300 ms** of a measured turn boundary; wide resets excluded) and `min_shot_length` (every changed multicam shot
is at least 1200 ms). A wide two-shot always shows both faces and is never chosen for one speaker, so it is reserved for
resets and the current angle is held for a speaker switch.

**Candidates stay single-camera.** `refresh_candidates` builds candidate moments only from each group's reference
camera, so the story picks a moment once and the Assembler chooses the angle afterwards (no duplicate moments from two
angles of the same sentence).

**Gates** (measured; advisory marked):
- `subject_in_frame` - share of subject samples whose face box lies inside the crop's **safe area** (4% margin) at
  that time (from the track geometry, independent of rendering), threshold **98%**. Uses the track the framer chose
  (active speaker when resolvable, else the multi-person wide box when it fits, else the dominant one). A subject
  box larger than the safe span can only be kept centred in it, and the motion-centroid fallback has no face geometry
  so only its centroid is checked. Skipped when there are no tracks.
- `active_speaker_framed` - for every clip where one track can be tied to the measured speaker, the crop must follow
  that track inside the safe area; threshold **98%**. Skipped when the shot cannot tell the voices apart (one speaker,
  or both faces always visible).
- `framing_smooth` - peak pan speed between consecutive keys (**0.45/s**) and peak change of pan speed
  (**5/s^2**), so the camera eases instead of snapping. Key pairs that cross a measured scene cut are excluded (the
  path intentionally resets there). Skipped for static framing.
- `emphasis_punch_ins` - every claimed emphasis punch-in must name a clip in the final plan with the exact claimed
  source range and zoom > 1.0, and the clip must cover at least 50% of a measured `emphasis` event. Skipped when the
  run made no punch-in claim.
- `locked_regions_untouched` - the shared lock gate.
- `speaker_labels_consistent` - ordered, non-overlapping turns; every word labelled and inside a turn of its speaker.
  Skipped for a placeholder transcript or no diarisation.
- `beat_aligned_cuts` - re-computes each beat-synced cut from the plan and requires it to sit within **40 ms** of a
  beat that exists in a measured grid. Skipped when the run made no beat-sync claim.
- `beat_grid_valid` (*advisory*) - every measured grid is monotonic, inside the source, 40-220 BPM and regularly spaced;
  skipped when the music has no usable pulse (no beat-sync claims are made).
- `turn_pauses_natural` (*advisory*) - at a speaker switch inside one take, the timeline pause between the last word of
  one speaker and the first of the next must be >= **300 ms**; skipped when there is no such switch.
- `shot_labels_assigned` - share of shots (on assets where a real face detector ran) with a close_up/medium/wide/b_roll
  label, threshold **95%**; skipped when only the motion fallback ran.
- `quality_scores_present` - every measured shot has finite, non-negative sharpness/motion/noise and exposure in 0..1.
- `multicam_synced` - every non-reference angle used in the cut comes from a group whose audio correlation is
  **>= 0.6**. Skipped when the cut uses no second angle.
- `angle_switches_on_turns` - every angle change lands within **300 ms** of a measured speaker-turn boundary in the
  reference clock; switches into or out of a wide reset camera are deliberate resets and are excluded. Skipped when
  there is no angle switch or no diarisation to measure against.
- `min_shot_length` - every multicam shot this run created or changed is at least **1200 ms** (`min_shot_ms`). Skipped
  when no multicam shot changed.

The QA ledger gains the `beat_aligned_cuts` check for a `timing.beat_sync` request (worst cut error over the request's
scope, `unverified` when the music has no measured pulse), so the 40 ms criterion is verified on the rendered project,
not just inside the cutter.

**Orchestration.** `impact.CHANGES` maps `framing.auto` / `framing.focus` to the Framer and `timing.beat_sync` to the
Fine Cutter; the canonical order is
intake, audio, visual, speech, story, fine cut, **assembler**, **framer**, captions, mix, render, QA (twelve agents).
The assembler task (`t06a`, `when: multicam`) is inserted only when the project has more than one footage asset, and the
Framer then depends on it; single-camera runs keep their eleven tasks. A revise run re-adds the Assembler for a timing
change only when there is more than one footage asset. The revision interpreter emits
the two framing change types (including "zoom in/out" -> `framing.focus` action `in`/`out`, and "punch in" /
"punch in on the emphasis" -> `framing.focus` action `punch_in`) and the beat request ("cut on the beat",
"beat-sync the cuts"), the Director scopes them like other clip edits, and
the regression guard is entitled to touch `clips` for a framing request (nothing else). The template gained task
`t06b` between `t06` and `t07`.

## Evidence (what ran, where)

Run on **Windows 11, Python 3.14, FFmpeg 9.1 (gyan build), CPU only**, with the real pydantic/FastAPI/pytest.
- New suite `tests/test_phase2_framing.py` (11 tests): schema 1.2 -> 1.3 migration, `set_crop_path` rejects unsorted
  and out-of-clip keys, `plan_path` follows a synthetic subject and stays under the pan cap, the Framer applies a path
  and both gates pass, a deliberately wrong crop fails `subject_in_frame` at 0.0%, `estimate_shake` reads the measured
  shot motion per source range, shaky footage (motion 0.06) is damped to a slow < 0.03 One-Euro drift with a still
  final key and still passes `framing_smooth`, locked clips and missing tracks are
  left alone, the filtergraph contains the animated `if(lt(t,...))` expression and a **real preview render** of a
  synthetic project succeeds at 540x960 / 2500 ms, a red|blue split source proves the crop **actually moves**
  (frame luma 81 -> 41 across the path), and the framing change schedules `framer, renderer, qa`.
- New suite `tests/test_framer_upgrade.py` (11 tests): one-to-one tracker assignment does not swallow a new face and
  velocity prediction keeps two moving people's identities; One-Euro damps jitter while adapting to a real move;
  headroom/lead-room offsets stay inside the frame; `subject_in_frame` fails a face whose centre is in the crop but
  whose box crosses the safe-area margin, keeps an unfittable oversized box centred, and checks only the centroid for
  the motion-centroid fallback; the path resets at a scene cut (fresh filter, 0.3 -> 0.8 jump) and
  `framing_smooth` ignores that cut jump while failing a real 1.0/s pan; two faces in a landscape plan become a 1.0x
  multi-person wide crop and pass `subject_in_frame`; "punch in on emphasis" parses to action `punch_in` while "zoom
  in" stays `in`; an emphasis event inside two words splits into three pieces on word edges (3000 / 4100 ms), zooms
  only the middle piece to 1.25x, replays through `execute_batch` with identical IDs, passes `emphasis_punch_ins` and
  fails a false zoom claim, and needs the directive to act; locked clips are never punched.
- New suite `tests/test_phase2_beats.py` (13 tests): click tracks at 90/120/140/160/200 BPM land within **<= 40 ms**
  (measured worst case 9 ms), a steady tone produces no grid, the gate rejects out-of-range/unsorted/short/late grids,
  the stage caches, and a real `audio_analyst` run on a rhythmic music asset records the grid and passes the gate.
  Beat-aware cutting: three hard cuts 50-110 ms off a 120 BPM pulse are moved to 0 ms and the gate passes; a cut with
  only 30 ms of silence before a word is **not** moved and the QA check honestly fails it; with no measured pulse the
  cutter changes nothing and the gate skips; the interpreter recognises "cut on the beat" / "beat-sync the cuts" and
  does not mistake "story beats" for a beat request.
- New suite `tests/test_phase2_diarisation.py` (9 tests): two synthetic voices (110 Hz vs 205 Hz formant sets) become
  `S1,S2` with alternating turns and every word labelled by its turn; one voice with different vowels, breaths and seeds
  stays `S1` (confidence 0.0); `stage_diar` labels the persisted transcript and caches (`True` on the second call); a
  placeholder transcript yields `provider: "none"`, no turns and no labels; `tighten_silences` keeps 440 ms at a speaker
  change and 160 ms within one voice, and the `turn_pauses_natural` gate passes the first and fails the second; the framer
  follows the track that exists only during the speaker's turns (`active_speaker` 1, gate passed), keeps the dominant
  subject when both faces are always on screen (`ambiguous` 1, gate skipped); the `speaker_labels_consistent` gate passes
  a correctly labelled word and fails a mislabelled or unlabelled one.
- New suite `tests/test_phase2_visual.py` (4 tests): on a real two-shot video (textured `testsrc` then flat grey) with a
  written scene index and a YuNet-style face track, `measure_shots` returns `close_up` for the face shot and `b_roll` for
  the empty one, with the textured shot visibly sharper; the stage caches and re-runs when the face tracks are forced to
  change (labels fall to `unknown`); the two gates pass on a labelled, scored shot, fail on an `unknown` label or a NaN
  exposure, and skip honestly without a face model or measured shots; the manifest advertises the new tools and gates.
- New suite `tests/test_phase2_perceptual.py` (4 tests): a face inside the crop passes `subject_in_picture` at 100% and a
  face pushed outside warns; captions placed off the face pass `captions_clear_of_subject` while a caption over the face
  warns; the two VLM checks are `unverified` with their reason; the QA suite carries the block in `QAReport.perceptual`
  and appends picture warnings to the summary without changing the verdict.
- New suite `tests/test_phase2_render.py` (2 tests): a range render produces the requested window (duration and manifest
  `start_ms`/`end_ms`/`full`), and a real preview + final render of the same plan match at **SSIM 0.9967** (threshold
  0.95), measured with FFmpeg.
- Suite `tests/test_phase2_multicam.py` (10 tests, including the v0.5 assembler upgrade): two synthetic burst recordings
  offset by 1.5 s align to **1500 +/- 100 ms** with high correlation; per-camera speaker labels map onto the reference
  labels; the Assembler switches a four-clip cut between reference and second angle on the turns ([ref, cam, ref, cam])
  and both gates pass; a wide two-shot is never chosen for one speaker and the current angle is held; a weak-sync group
  fails `multicam_synced`; the template inserts the assembler task only with more than one footage asset. The upgrade
  adds: splitting inside a long clip on turn boundaries (4 pieces) with both gates passing; absorbing a short turn
  (no switch) and failing `min_shot_length` on a seeded 800 ms shot; snapping a switch onto a measured breath edge and
  passing the 300 ms `angle_switches_on_turns` tolerance; inserting a 1.2 s wide reset on a two-face camera every 8 s
  in the fixture and passing both gates.
- Existing suites re-run green after the changes: engine, core, projects, phase 1 ops/intent/qa/eval/API,
  phase 0 e2e, phase 1 e2e, pipeline, ASR, render/API. Two Phase 1 assertions were restated on purpose:  "framing is unsupported" became "framing is a supported change", and the parity test now compares story/timing/tone/
  transitions rather than the whole crop (framing is a Phase 2 addition the legacy planner does not make). The agent
  roster (12), template tasks (12 definitions, ten of which run for a single camera - `t06a` is conditional) and schema
  version (1.3) assertions were updated.
- `cutcraft doctor` passes (agents: 12 loaded and validated, 0 degraded; the registry validates every manifest, tool,
  op and gate).
- Full suite after all seven slices: `pytest -m "not determinism"` = **250 passed, 1 skipped, 2 deselected** on the
  machine above (the skip is the browser UI test without Playwright); `pytest -m determinism` = **2 passed, 1 skipped**.

## Not verified / not done

- **Real faces.** No YuNet model is bundled; the tests use synthetic tracks, and the demo video is a test pattern.
  Run it on your own footage with `CUTCRAFT_FACE_MODEL=<path to face_detection_yunet_2023mar.onnx>` and report the
  `subject_in_frame` measurement. The motion fallback is a hint, not face tracking.
- **Exit criterion "subject-in-frame >= 98%"** is measured by the gate on synthetic tracks here, not on real footage.
- **Beat-alignment error <= 40 ms** is measured on synthetic click tracks (60-200 BPM) and a synthetic cut plan in
  `tests/test_phase2_beats.py`, not on the plan's golden music set. Real music, swung/shuffle feels and tempo changes are
  unverified; a half-tempo lock is corrected by a midpoint test, but odd meters can still confuse the tempo estimate.
- **Beat-aware cutting covers hard cuts only.** Soft transitions are not beat-synced, and there is no `sound_designer`
  yet, so SFX hits and music-section placement are not aligned to the grid. A cut whose beat falls inside speech is left
  alone (and reported), which means a run can honestly fail the user's beat-sync requirement.
- **Shot types and quality** are measured, not model-graded: Laplacian variance, mean luma, frame change and a
  high-frequency residual are **proxies**, not calibrated scores, and their absolute values depend on the 160x90 decode
  scale. Shot type needs a real face detector (YuNet + a model file); the demo's motion fallback reports `unknown` and the
  gate skips. No threshold has been tuned on real footage, and **VLM keyframe descriptions** are not built (no VLM
  provider). Chat/ranking use of the scores is still open (multicam uses faces and speakers, not quality scores).
- **Diarisation** is MFCC + agglomerative clustering, not a trained model (no pyannote, no dependency added). It is
  verified only on synthetic formant voices and the demo's tone slot pattern (which correctly reads as one speaker).
  Overlapping speech, crosstalk, heavy reverb and >60 speech runs (the O(n^3) cap) are unverified; a two-voice clip whose
  merge-distance jump stays under 10x is reported as one speaker rather than guessed. `max_speakers: 4` is a hard cap.
- **Active-speaker framing** is geometric (which face track sits inside the speaker's turns), so it needs the faces to
  move or appear with the speaker - a static two-shot where both faces are always visible and fit a 1.0x wide crop is
  framed wide; one that does not fit a wide crop cannot be resolved without visual speaker detection (lip movement),
  which is not built: the framer follows the dominant subject and says the mapping was ambiguous. **Exit criterion
  "podcast set switches on turns, no robotic pauses"** is exercised on a synthetic two-voice conversation, not on the
  plan's golden podcast set (not available here). The tracker identity check is a synthetic detection framework test;
  YuNet tracking accuracy on real crossing faces is unverified. One-Euro cutoff/beta, headroom/lead-room and the 4%
  safe margin are not tuned on real footage; scene cuts come from the scene index (a missed or false cut resets or
  pulls the path); the multi-person option is wide only (split framing with separate crops is not built); emphasis
  punch-ins rely on measured `audio_events` emphasis spans (synthetic signals only, no real speaker emphasis accuracy)
  and word-edge snapping from the transcript, and are not rendered in a golden video render.
- **Multicam is verified on synthetic audio only.** The 1.5 s offset test uses non-periodic burst recordings; real
  camera audio, room reverb, different microphones, wind and clock drift are untested. Alignment is a log-energy
  envelope cross-correlation, so footage with no shared speech energy (or a periodic drone) will not group, and a
  confidence under 0.6 is reported rather than forced. Groups are built greedily around the first camera; 3+ angles are
  aligned to that one reference, not chained. The Assembler splits clips only on measured turn boundaries (and on
  breath edges near them) at a 1200 ms minimum shot length; reaction shots are not built yet, a wide two-shot is never
  picked for one speaker (no lip reading), and all multicam tests are synthetic plans over the demo sample. Breath
  snapping reads only the reference camera's cached `audio_events` report. Only the reference camera feeds candidate
  moments, so a second angle can never be the story source.
- **The perceptual reviewer checks geometry, not taste.** `subject_in_picture` and `captions_clear_of_subject` are
  measured from the plan's crop and face tracks; the two VLM checks return `unverified`. It is advisory and does not
  change the QA verdict. **Preview/final parity** is one SSIM measurement on one synthetic plan (0.9967); different
  encoders, scaling and real footage can move it, and a range render deliberately skips QA (no verdict for a partial
  file). The live browser preview still does not animate the crop path.
- **Stabilisation is crop-only and measurement-gated.** `estimate_shake` is the same 160x90 frame-change proxy as the
  shot `motion` score, so the 0.02 threshold is a heuristic, not a gyro reading; it is untested on real handheld
  footage. When it triggers, the Framer only lowers the One-Euro cutoff and adds a dead zone: it does not warp,
  rotate, or crop-shift per frame the way `vidstab` does, so rolling shutter, rotation and true pixel jitter remain.
  There is no schema change (the crop path already carries the result) and no un-stabilise toggle beyond a normal undo.
- **Windows-only verification so far** for the new render expression (it is pure FFmpeg, so Linux should match).
- **Silent audio is a known rendering limit** (not introduced here): `loudnorm` emits NaN on a perfectly silent
  audio track, so encoding such a render fails. Give the renderer a source with any real sound, or fix loudnorm's
  silent-input handling before relying on all-silent footage. (Fixed in v0.5: the renderer's first-pass measurement is
  non-finite for silence, so it skips loudnorm and the silent render succeeds - see `docs/STATUS.md`.)

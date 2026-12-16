# Phase 3 - Finishing: colour, graphics, motion, dialogue & sound (v0.8.0, complete)

The plan's Phase 3 is finishing: make the cut look, sound and read like it was finished by hand. This release ships it
as five slices end to end - measured shot colour in, a graded render out; requested motion in, a stepped ramp out; a
brand kit in, a collision-free title out; noisy speech in, a measured cleanup chain out; a cut plan in, built-in hits
on the beat and a music-bed section out. What is measured, what is approximated and what is still not built is stated
below, not implied away.

## What you can do now

- Ask for it in words: "make it warmer / more cinematic", "match the colours", "add my name as a lower third", "show a
  title", "slow this clip down", "speed up the body", "add a speed ramp", "clean up the audio", "add whooshes",
  "remove the sound effects", "sync the sound effects to the beat".
- Every create run now grades the picture (`colorist`), places requested speed changes (`motion_editor`) and repairs
  measured dialogue problems (`dialogue_engineer`) between the picture lock and the captions. Graphics and sound
  design stay opt-in: they run when the request asks for text or effects, not on every short.
- The project has a **brand kit** (`GET/PUT /api/projects/{pid}/brand`): font, primary/secondary colour and title /
  lower-third sizes. Titles and lower thirds use it instead of inventing a colour per run.
- Colour, graphics and dialogue each carry measurable gates; QA's Requirements Ledger gains colour and graphics checks
  so a request is verified on the plan and the render, not only inside the agent.

## Pieces

**Colorist v0.1** (`agents/colorist/`, analysis stage `colour`, schema 1.4, `set_color`). Frames are decoded at 2 fps as
160x90 sRGB through FFmpeg and averaged per shot (`media/colour.py`, `analysis/colour_<asset>.json`). A clip outside the
tolerance around the neutral target (luma 0.5 +/- 0.1) is pulled toward it by at most 0.18 brightness; a blue/warm cast
is balanced with the temperature control (at most 0.25 per pass); a flat shot gets a small saturation lift and a very
saturated one a small cut. Corrections are only emitted when they exceed 0.02, so a neutral shot is left alone. A named
look (`natural`, `warm`, `clean`, `cinematic`, `luxury`, `moody`, `pastel`) is applied at its intensity (default 80%, the
LUT-intensity analogue; no `.cube` files are bundled). Router: `set_color` writes the per-clip `ColorSpec`; the renderer
applies `colorbalance` for temperature and `eq` for brightness/contrast/saturation, so an ungraded plan renders
byte-for-byte as before. Gates: `shots_matched` (predicted adjacent delta-E <= 18, full-frame means, SHOULD),
`skin_tone_in_range` (hue 5-50 deg, saturation <= 0.65, value 0.15-0.98, only when a real face detector gave a skin
sample, SHOULD), `exposure_in_range` (predicted luma 0.12-0.88, SHOULD), `product_color_preserved` (a reference swatch
declared in a directive's `product_rgb` must not move more than delta-E 10, SHOULD; without one the gate skips),
`legal_range_ok` (the effective grade stays inside the renderer's safe parameter ranges) and `locked_regions_untouched`.

**Motion Editor v0.1** (`agents/motion_editor/`, `set_speed`, `set_speed_ramp`). A speed request sets the clip speed
between 0.5x and 2x; "slow it down" / "speed it up" uses 0.5x / 2x unless the request names a factor. A ramp is
**stepped**, not eased: the clip is split in two at a requested fraction and each half plays at its own speed, with the
slow/fast ratio capped at 2x and each half at least 250 ms on the timeline. The renderer already applies the same speed
to picture and audio (`setpts` + `atempo`), so speech stays in sync; no frame interpolation is used. Gates:
`speed_within_limits`, `ramp_bounded`, `transition_budget` (non-cut transitions per 30 s, SHOULD) and
`locked_regions_untouched`.

**Graphics Designer v0.2** (`agents/graphics_designer/`, schema 1.5, `Overlay` style fields + `BrandKit`). Titles and
lower thirds are added from text directives only (`graphics.text`); the agent never invents a logo, a claim or an emoji.
Placement tries the conventional anchor first (title top, lower third bottom), then the other positions, and rejects a
zone that overlaps the caption band or a measured subject box. The zone model (`agents/graphics_designer/layout.py`) is
shared by the agent and its gate and is an estimate from the ASS anchors (title ~6-20%, lower third ~58-70% of the
height) and the caption margins; it ignores crop/zoom and exact text height. Sizes default to the brand kit (title 96 px,
lower third 60 px at 1080 width) and must stay at or above 64 / 40 px. The renderer (`render/captions_ass.py`) gained
position, font, colour, size and a short fade/pop animation. Gates: `text_size_legible`, `min_dwell_ms` (about 250 ms per
word plus a beat, at least 1.2 s), `no_collision` (caption zone and face boxes), `contrast_ok` (WCAG ratio >= 4.5 against
the measured shot colour), `brand_conformance` (font and colours from the kit, SHOULD) and `locked_regions_untouched`.

**Dialogue Engineer v0.2** (`agents/dialogue_engineer/`, schema 1.6, `AudioStep` + `Clip.audio_chain`, `set_audio_chain`).
Only measured problems add a step: hum above the low-frequency median adds a 50/60 Hz band-reject, hiss above the quiet
frame's high band adds a conservative spectral denoise, rumble/wind adds a 90 Hz high-pass, clicks add `adeclick`, and a
muddy voice adds a small presence EQ. The chain is rendered in a fixed order (declick -> dehum -> dehiss -> highpass ->
EQ -> compress -> de-ess), never in the order the prose lists; compression is gentle (threshold 0.2, ratio 2.5). Clips are level-matched after the chain: each measured speech level
is moved toward the median of the clips in scope by at most 6 dB, in steps of at least 1 dB. All
measurements (`media/dialogue.py`: frame RMS, quiet-frame spectrum, sample-difference click count) are taken on the
16 kHz derivative before and after the chain - honest approximations, not a perceptual audio meter. The renderer injects
the chain into the clip's filtergraph. Gates: `noise_floor_improved` (a cleaned clip must drop the floor by >= 2 dB; any
clip must never get worse), `no_over_processing` (<= 5 steps; no more than 1.5 dB intelligibility or 6 dB speech loss),
`speaker_levels_matched` (<= 3 dB spread), `no_clipping_introduced` (peak <= -0.5 dBFS) and `locked_regions_untouched`.

**Sound Designer v0.2** (`agents/sound_designer/`, schema 1.7, `AudioMix.music_src_in_ms` / `music_fade_in_ms`). Every
effect is either the user's own upload or a built-in synthesised sound (`cutcraft/sfx.py`: whoosh, pop, click, riser,
impact, ding, swipe) generated from FFmpeg maths, so nothing is fetched and licensing is unambiguous. The agent places a
riser into the payoff (or an impact when the payoff is too early for a 1.6 s riser) and whooshes on hard cuts; it keeps
at least 2 s between new sound starts, caps the count at 8 and places them at -8 dB under the voice. When the music has a
measured beat grid, starts snap to it within 400 ms (risers are end-aligned, because they land on the hit) and the gate
allows 40 ms; without a grid the hits stay on the cuts and the run says so rather than guessing a tempo. A beat-sync
request also starts the music bed on its first measured beat and fades it in over 400 ms, but only when the track from
that point covers the edit - so the bed is a real section with no loop seam. The bed itself, ducking and loudness stay
with the mixer. Gates: `music_fits_duration`, `sfx_density_ok`, `license_ok`, `beat_aligned_hits` (40 ms, SHOULD) and
`locked_regions_untouched`.

**QA checks** (`qa/requirements.py`). The ledger gained `colour_shot_match` (worst predicted adjacent delta-E),
`colour_in_range` (predicted mean luma band) and `graphics_safe_zones` (every overlay clear of the caption zone and
measured faces). They are added as SHOULD defaults and again when a colour/graphics request arrives, and report
`unverified` with a reason when the measurements do not exist. The sound and dialogue criteria stay inside their gated
agents; no new QA check was invented for them.

**Orchestration.** `impact.CHANGES` maps `audio.cleanup` to the Dialogue Engineer, `audio.sfx` / `audio.beat_sync` to the
Sound Designer, `color.correct` / `color.match` / `color.look` to the Colorist, `motion.speed` / `motion.ramp` to the
Motion Editor and `graphics.text` to the Graphics Designer. The canonical order is intake, audio, visual, speech, story,
fine cut, assembler, framer, **motion editor**, **colorist**, **dialogue engineer**, **graphics designer**, captions,
**sound designer**, mixer, render, QA (17 agents). The create template gained `t06c` (motion), `t06d` (colour) and `t06e`
(dialogue, ordered after the colour pass); graphics and sound design are not in the template. The revision interpreter
parses "warmer / cinematic / match the shots", "clean up the audio", "slow down / speed up / ramp", "add a lower third /
title", "add whooshes / remove the sound effects / sync the sound effects to the beat"; a "beat-sync the cuts" request
still goes to the Fine Cutter, not the Sound Designer.

## Evidence (what ran, where)

Run on **Windows 11, Python 3.14, FFmpeg 9.1 (gyan build), CPU only**, with the real pydantic/FastAPI/pytest.
- New suite `tests/test_phase3_colour.py` (11 tests): schema 1.3 -> current migration with a default grade; `set_color`
  updates only the given fields and rejects out-of-range/unknown values; `auto_correct` lifts a dark blue cast and leaves
  a neutral shot alone; a warm look moves red up and blue down (delta-E sees it); the Colorist applies a requested look and
  all gates pass on a synthetic measured shot; a crushed exposure and unnatural skin fail their gates; the strongest
  look still stays inside the legal band; the product-colour gate skips without a reference, passes an ungraded clip and
  fails a heavy grade of a red product swatch; colour changes schedule `colorist, renderer, qa` and the template grades;
  a **real preview render** of a graded plan measures luma 81 -> brighter (`eq` in the graph), and the QA checks measure
  shot match/exposure on the same synthetic set.
- New suite `tests/test_phase3_motion.py` (8 tests): `set_speed` bounds, the agent's slow/fast factors, a stepped ramp
  split with bounded halves, the ramp never below the minimum segment, the renderer graph carries the speed, the gates
  pass/fail, locked clips are skipped, and motion changes schedule `motion_editor, renderer, qa`.
- New suite `tests/test_phase3_graphics.py` (12 tests): schema 1.4 -> 1.5 overlay defaults; `add_overlay` style bounds;
  brand-kit defaults and validation; the agent places a title clear of a measured face and the caption zone; a crowded
  frame is refused and reported; text size/dwell/collision/contrast/brand gates fail on bad input; ASS output carries
  position/size/colour/font/animation; a **real preview render** shows the overlay; the QA graphics check flags a
  collision and passes a clear overlay; the brand API round-trips; graphics changes schedule
  `graphics_designer, renderer, qa`.
- New suite `tests/test_phase3_dialogue.py` (9 tests): schema 1.5 -> 1.6 empty `audio_chain`; `set_audio_chain` orders
  steps and refuses unknown filters; the chain filter is in plan order and the renderer contains it; the agent fixes
  measured hum/hiss and the gates pass; two clips of different loudness are levelled; overlong chains, uneven levels and
  clipping fail; the interpreter parses the audio problems and keeps dereverb honest; cleanup is scheduled and in the
  create template; and on a **golden synthetic signal** the measured noise floor drops by >= 2 dB while the
  intelligibility proxy does not fall.
- New suite `tests/test_phase3_sound.py` (9 tests): schema 1.6 -> 1.7 section/fade defaults; a section start past the
  track is refused; candidates put a riser into the payoff and keep the density; the agent places snapped hits and all
  four gates pass on a real click-track project; beat sync snaps a placed hit and starts the bed on its first beat;
  beat sync moves a riser by its end; density and licence gates flag crowded, non-sound and unknown-library assets;
  the interpreter parses effects/beat sync without stealing a cut request; sound design schedules
  `sound_designer, renderer, qa` and stays out of the create template.
- Existing suites re-run green after the changes: engine, core, projects, phase 1 ops/intent/QA/eval/API, phase 0/1 e2e,
  pipeline, ASR, render/API, and the Phase 2 suites. The stale schema-version assertions were restated on
  `SCHEMA_VERSION`, the roster assertion now expects 17 agents, and the template's dialogue task was re-ordered after
  the colour task so the single-writer rule holds.
- `cutcraft doctor` passes (17 agents loaded and validated, 0 degraded).
- Full suite after all five slices: `pytest -m "not determinism"` = **316 passed, 1 skipped, 2 deselected** (the skip is
  the headless-browser UI test without Playwright); `pytest -m determinism` = **2 passed, 1 skipped**. The brain
  integration added after this release (model intent on create, model scheduling, reasoning colorist — `tests/test_brain_schedule.py`)
  is included in that count.

## Not verified / not done

- **Colour is measured, then predicted.** The analysis averages 2 fps / 160x90 sRGB frames per shot; the gate predictions
  (`apply_rgb`) approximate the FFmpeg `colorbalance`/`eq` chain. They are good enough to compare shots and protect a
  skin hue, but they are **not a calibrated colourimeter**: output-referred vs scene-referred, real log/HDR footage and
  the renderer's colour matrix are not modelled. There is no waveform/vectorscope, no `.cube` LUT loading, no input
  transform for log footage and no masks. **Skin protection needs a real face detector** (`CUTCRAFT_FACE_MODEL`); the
  motion fallback has no skin sample and the gate honestly skips. The **product reference is not in the UI or the prose
  parser**: it can only arrive as `product_rgb` in a directive's params, and the agent does not automatically lower the
  look intensity when the gate would fail - the gate reports instead (the plan's fallback step is still open).
- **The golden colour set is synthetic.** Shot-matching, exposure, skin and the product swatch are exercised on synthetic
  `ShotColour` records and one demo-derived render, not on the plan's golden colour set (not available here). The
  `shots_matched` threshold (delta-E 18) is deliberately loose because full-frame means cannot separate a colourful
  background from a bad cast.
- **Graphics zones are an estimate.** The collision model is derived from the ASS anchors and caption margins, and the
  agent and gate share it, so they agree - but it ignores crop/zoom, letter spacing, exact text height and line wrapping.
  Only titles and lower thirds are built: no logos, watermarks, stickers, emoji, progress bars, charts, end cards or
  brand logo clear-space. Animation is libass fade/pop, not a motion-graphics renderer. A face box is only available when
  a real face detector ran.
- **Motion is stepped, not smooth.** A ramp is a split with two constant speeds; there is no frame interpolation, no
  optical flow, no ease curve and no freeze frame. Punch-ins are a Framer action (`framing.focus`), not a Motion Editor
  op. Very slow clips can look choppy; speech can drag below 0.5x, which is why the floor exists.
- **Dialogue measurement is a proxy.** Frame RMS, a quiet-frame FFT and a click counter on the 16 kHz mono derivative are
  not a perceptual quality meter; they can miss reverb, plosives and codec artifacts, and over-denoising on unusual
  material can still pass. The chain is a closed set of seven FFmpeg steps; there is no dereverb, no learned denoiser, no
  per-speaker (rather than per-clip) level matching, no A/B audition and no UI toggle beyond plan undo. "Silent" audio
  has no meaningful floor measurement.
- **Sound design is a small deterministic palette.** Built-in synthesised effects only (never fetched), no ambience, no
  music generation, no SFX from the user's library beyond uploads. The music-bed section start only happens when the track
  from the first beat covers the whole edit, because there is no crossfade at a loop point; looping music therefore keeps
  its loop seam. Beat snapping only when a measured grid exists (no grid -> hits stay on the cuts and the claim is
  dropped). Density and gain are fixed heuristics, not a mix decision; final ducking and loudness belong to the mixer.
- **The golden audio set is synthetic.** The chain's noise-floor and intelligibility criteria are measured on generated
  tone/hiss/hum material, not on the plan's golden audio set. Real speech, music bleed, room reverb and different
  microphones are unverified.
- **Windows-only verification** for the new render paths (pure FFmpeg expressions, so Linux should match). A perfectly
  silent source still fails inside `loudnorm` (a pre-existing renderer limit documented in `docs/PHASE2.md`).

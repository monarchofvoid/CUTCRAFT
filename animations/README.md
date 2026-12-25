# CutCraft Motion Lab — animation demos for review

Standalone, self-contained HTML demos built around the splice mark. **Nothing here is
wired into the product yet** — review each piece, then say keep / tune / drop per piece
and the approved ones get integrated properly (startup → app boot, loading → job/route
loading, micro-interactions → Vue components, filmstrip → timeline thumbnails).

## Run them

```bash
cd animations && python -m http.server 8099
# open http://127.0.0.1:8099/   (gallery index)
```

Three.js loads from CDN (`three@0.170.0`); frames in `assets/frames/` are real stills
extracted from the QA project footage (192×108, every 4s) with FFmpeg — used only by
demo 05 (the approved filmstrip timeline). Demos 01–04 use no imagery at all (v2).

## The pieces

| # | Piece | Tech | Intended home | Notes |
|---|---|---|---|---|
| 01 | **Assembly** (startup, v2) | Three.js (orthographic) | App boot splash | Stop-motion assembly: tape slides in first, each blade lands with a ripple + tick, a playhead scrubs across the finished mark, wordmark staggers. 2.6s; click/Esc/Skip; optional synthesized ticks (Sound toggle, off by default). No imagery. |
| 02 | **The Gate** (loading, v2) | Three.js | App/job loading | Geometric sprocket ribbon (generated texture, zero photos) through splice-gate rollers; mini timeline scrubs ping-pong while named stages (Intake→Cut→Sound→Graphics→QA) light cyan→yellow. Indeterminate by design. |
| 03 | **Technical Drawing** (hero, v2) | Three.js | Empty states / about | Exploded view breathing along real assembly axes with dashed guide lines, on a rotary turntable with engraved ticks; light sweep, dust, contact shadow, pointer parallax, parts legend. |
| 04 | **Seam Press & Pipeline** (micro, v2) | DOM/CSS/JS | Buttons, segmented controls, render progress, toasts | Button halves part along the tape diagonal on press (seam flashes, springs shut); spring pill; staged render simulation with named stages, honest cancel stamp, QC PASSED stamp + check-draw + toast. |
| 05 | **Filmstrip Timeline** | DOM | Timeline clip thumbnails | Premiere-style: consecutive real frames tiled per clip, scaling with zoom (5–42 px/s), waveform + caption tracks, scrubbing ruler, playing playhead with follow-scroll. |

## Brand & motion rules applied

- The mark is always the real splice geometry (three polygons from `cutcraft/ui/cutcraft-mark.svg`), extruded — never redrawn approximations. No glow added to the mark itself.
- Palette/semantics from the product: yellow (`#F5C542`) = you/splice, cyan (`#62C7D9`) = agents, coral playhead, neutral glass bench.
- Motion tokens: durations 50/120/220/320/480ms; easings standard/decelerate/accelerate/spring; linear only for continuous loops (ribbon, rollers).
- `prefers-reduced-motion`: Three.js pieces jump to their end/held frame; loops freeze; CSS transitions collapse globally.
- Performance: no shadows/lights beyond 3-point setups, capped pixel ratio (2×), instanced/simple geometry; scenes are tens of draw calls.

## Review checklist (per piece)

1. Does it feel like *editing* (splice, bench, timeline) rather than generic tech?
2. Timing: 01 too slow/fast? 02 loop seam noticeable? 03 sweep period?
3. Any piece you'd merge (e.g. 02's gate into 01's ending) or drop entirely?
4. Integration targets: 01 → boot splash in `EditorView`/app mount (skippable, once per session); 05 → timeline clip backgrounds fed by proxy frame extraction (backend already builds proxies/thumbnails — needs a frame-tile endpoint or sprite).

## Known demo-only shortcuts

- 05's waveform is synthetic (seeded) — product integration would use real peaks (`/waveform/{aid}` already exists).
- 04's render is simulated; product integration binds to the real job progress (`S.job`).
- 01's slabs show two fixed frames; integration can cycle project frames.

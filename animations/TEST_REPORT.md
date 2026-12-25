# Motion Lab — test report (2026-12-25, polish pass)

Every control in every demo was exercised in a real Chromium tab (served from
`python -m http.server 8099`), asserting DOM/state via the demos' `window.__lab`
hooks plus screenshots at key phases. **19/19 checks pass, zero console errors**
on any page. Two real bugs were found and fixed by this testing (01 skip being
overwritten by the rAF loop; a `window.AudioCtx` typo killing the sound toggle).

## 01 — Assembly (startup)

| Check | Result |
|---|---|
| Clock advances after load | ✅ t > 0.3s at ~0.9s wall |
| Skip (button) jumps to end state and **sticks** | ✅ t = 2.6, tagline + all letters opacity 1 |
| Replay restarts from ~0 | ✅ |
| Sound toggle flips `aria-pressed` + label | ✅ (AudioContext created guarded; failure can't block the toggle) |
| Esc / click-to-skip paths | ✅ same `finishNow()` guard as Skip |
| Phases visually verified | tape arriving → blades landing (ripples) → playhead sweep → settle |

## 02 — The Gate (loading)

| Check | Result |
|---|---|
| Stage index advances over time (sampled 4,3,1,0,2 — ping-pong wrap) | ✅ |
| Exactly one stage `.on`, earlier stages `.done` | ✅ |
| Status phrase cycles | ✅ |
| Rollers/ribbon/mark animate (screenshots at two phases) | ✅ |

## 03 — Technical Drawing (hero)

| Check | Result |
|---|---|
| Explode factor breathes (0.52 → 1.00 over ~2s) | ✅ |
| Pointer parallax dispatches without errors | ✅ |
| Guide lines + anchor markers render | ✅ (screenshot) |

## 04 — Seam Press & Pipeline

| Check | Result |
|---|---|
| Press adds `.pressed`, release removes it | ✅ |
| Segmented pill moves to clicked tab | ✅ |
| Render mid-state: % > 0, a stage `.active` ("02 Story" at 34%) | ✅ |
| Cancel → CANCELLED stamp + error status | ✅ |
| Full run → 100% + QC PASSED stamp + toast | ✅ |
| Toast shows on demand | ✅ |

## 05 — Filmstrip Timeline

| Check | Result |
|---|---|
| Play advances playhead (9.1s → 10.2s over 1.1s) | ✅ |
| Pause holds playhead | ✅ |
| Zoom 14→30 px/s scales clip width (333px → 717px) | ✅ |
| Ruler click seeks (t ≈ 54.9s at 45% width) | ✅ |
| Clip click selects (sel = 4) | ✅ |

## Not covered here

- `prefers-reduced-motion` emulation (no CDP media emulation in the harness);
  code paths reviewed: all demos check the media query and jump to end/held states.
- Audible sound output (no audio device in the test browser); WebAudio graphs are
  constructed only after the Sound toggle gesture, and failures are caught.
- FPS numbers: background tabs throttle rAF, so frame-count measurements are
  meaningless here. Scenes are light (no shadow maps, capped pixel ratio).
- Product integration (all demos remain standalone pending per-piece approval).

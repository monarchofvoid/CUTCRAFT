# CutCraft Studio UI Remodel — Roadmap

Delivery plan for the glassmorphism remodel in [`plan.md`](./plan.md). Ordered by dependency; each phase ends at a hard exit gate — don't start the next phase's features until the gate passes. Sizes: S ≤ half day, M 1–2 days, L 3–5 days, XL 1–2 weeks (solo, including tests).

**Preconditions (already true):** backend API frozen (R1.4), v3 schema default (R1.x), ops registry + locked-scope enforcement, color LUT backend (R5.1), speed-curve ops (R5.2). This roadmap touches only `cutcraft/ui/**` unless a phase explicitly lists a backend dependency.

---

## Phase 0 — Design tokens & glass primitives
**Size: M · Depends on:** nothing

- Extract tokens to `src/design/tokens.css` (bench/glass/glass-2/inset, hairlines, accent, semantic, agent tints, radii, motion, type) as CSS variables; align `tailwind.config.js` to read the same values (no second source of truth).
- Build `components/ui/`: GlassPanel, Btn (ghost/mark/danger/sm), Chip, SegControl, Field (label above input), SliderRow, Badge (ok/warn/bad/locked/AI), Skeleton, `<details>` Section wrapper with caption-label summary.
- `index.css`: focus-visible ring system, reduced-motion media query, reduced-transparency fallback, scrollbar styling for glass wells.

**Exit gate:** ProjectsView + EditorView render pixel-identical (or better) using only primitives; grep finds no raw hex/radius/shadow utilities outside tokens & timeline track colours; Vitest still green.

## Phase 1 — Shell layout & top bar
**Size: M · Depends on:** Phase 0

- Rebuild `EditorView.vue` as layout-only: grid shell (40 px top / 1fr middle / `--tlh` timeline), resizable timeline via existing splitter (persisted), collapsible left/right panels with persisted state.
- TopBar to spec (plan §4.1): no-wrap with chip hiding at narrow widths, save state, undo/redo states, inline job progress, render/download states.
- Breakpoint behaviour: ≥1440 / 1100–1439 compact / <1100 drawer panels.

**Exit gate:** screenshots at 1440/1280/1024 reviewed; editor usable at each width with no overlap/clipping; Playwright smoke (open project) green.

## Phase 2 — Timeline rebuild
**Size: XL · Depends on:** Phase 1. Backend dependency: none required (plain ops suffice).

- Render: ruler ticks (zoom-adaptive), Confidence strip, Titles/Video/Dialogue/Captions/Music/Sounds tracks, locked-track lozenges, waveforms (lazy `/waveform/{aid}`, cached), playhead inside scrolled content, auto-scroll toggle.
- Interactions: click select, ruler seek, edge trim with snapping (cuts/beats/markers/playhead, ±9 px) and min-duration guards, clip move with drop line, timed-item move/trim (sounds/overlays), drag-from-panel onto lanes, Esc-cancel, single op on release.
- Toolbar states from selection; zoom slider + Ctrl-wheel zoom-to-cursor + Fit; keyboard ops already wired (S/M/Del/arrows) kept.
- Multi-select (Shift-click + box select) if time remains in phase.

**Exit gate:** real-browser test on a 5-min/300-item timeline — select/trim/move/split/delete all round-trip through ops and survive undo/redo; drag stays ≥ ~50 fps (transform-only); Vitest geometry tests added.

## Phase 3 — Monitor & player wiring
**Size: L · Depends on:** Phase 1 (parallel with Phase 2 after shell is stable)

- `player.ts` becomes real: resolves current clip at playhead, manages A/B `<video>` src + currentTime with proxy/original URLs from assets, handles speed, gap handling (previous clip hold), ended→advance; rendered view uses preview render file.
- Caption + overlay layers synced per frame (words at playhead, emphasis from caption style); safe-zone guides toggle; approximate badge logic (live vs rendered vs stale render).
- Transport completeness: frame step at plan fps, Home/End, timecode updates, play/pause sync with button state.

**Exit gate:** play a golden talking-head project: video follows cuts, captions track speech, playhead == Player time within a frame; rendered preview swaps in after Render and matches exactly; no black flash on cuts > 1 frame.

## Phase 4 — Inspector completion
**Size: L · Depends on:** Phases 1–2. Backend deps: none (LUT/speed ops already exist).

- Per plan §4.4: Clip (timing/framing/transition/fades/audio/color incl. LUT intensity + exposure, lock), Sound, Overlay (all kinds), Captions (full style), Project. Every control fires the real typed op; numeric fields clamp on blur; sliders show mono value readouts.
- Transcript panel upgrades: speaker labels, confidence underlines, search, word-range select → cut/restore (elements only; full transcript editing waits for its op if not present — check registry first, don't invent ops).

**Exit gate:** each inspector has an interaction test asserting its op + undo restores; a clip's color/speed/caption changes persist after reload (plan round-trip).

## Phase 5 — AI collaboration polish
**Size: M · Depends on:** Phase 4. Backend deps: proposals/diff shape from intent (R2.x) — adapt to whatever `instruct` returns; don't invent a diff protocol in TS.

- Assistant: scope chips (selection/range/playhead/caption words), autonomy segmented control, proposal cards (summary/rationale/confidence, Accept/Reject/Apply-all), re-roll, honest loading/error states.
- Provenance everywhere: agent tint + badge on timeline items and inspector headers; "Why?" popover (agent, rationale, confidence) on focus/hover.
- Treatment panel final polish (it's the AI's style contract): presets row + the existing save/reset, linked from Assistant and Direct & QA.

**Exit gate:** user accepts/rejects/re-rolls an AI proposal and overrides a soft-locked item without typing anything beyond the initial scoped instruction; Playwright flow green.

## Phase 6 — Versions, export dialog, pro workflows
**Size: L · Depends on:** Phase 5; backend deps: versions/compare API (exists), platform render presets (R4.7, exists), EDL/FCPXML/OTIO export (R5.5, exists).

- Versions: list + restore (exists) + A/B compare (dual stage/preview — stretch, only if Player supports two outputs cheaply).
- Export dialog: preset picker, kind (preview/final), thumbnail chooser, progress, loudness + QA verdict, downloads (MP4/EDL/FCPXML/OTIO).
- Pro keyboard: J/K/L shuttle, I/O range (visual range bar on ruler), B/V tools, nudge, prev/next edit point, copy attributes (if op exists).
- Autosave/crash recovery: shell state (panel collapse, zoom, playhead) persisted; project truth stays server-side.

**Exit gate:** full tune-up (open → cut → caption → color → mix → QA pass → export) completable UI-only; export artifacts download and validate; keyboard-only walkthrough recorded.

## Phase 7 — Hardening: a11y, perf, cutover
**Size: M · Depends on:** Phase 6

- Axe AA pass (editor + projects); contrast verification of text-on-glass over bright footage; focus-order audit; reduced-motion/transparency fallbacks verified.
- Perf pass: measure op medians, scrub fps, interaction frames, cold start on a 5-min timeline; record numbers in `docs/STATUS.md`; fix the worst offender only.
- Visual regression set (1440/1280/1024 screenshots in CI via Playwright).
- Cutover: confirm `cutcraft serve` serves the built app from `static/dist` as the single entry; remove dev-only remnants; update `docs/STATUS.md`, README screenshots.

**Exit gate:** budgets in plan §8 measured and met (or explicitly waived with rationale in STATUS); axe clean; a fresh clone runs doctor → serve → full edit tune-up.

---

## Milestone summary

| Milestone | Phase | Headline | Size |
|---|---|---|---|
| M0 | 0 | Tokens + glass primitives | M |
| M1 | 1 | Glass shell layout | M |
| M2 | 2 | Interactive timeline | XL |
| M3 | 3 | Real monitor playback (parallel-trackable with M2 after M1) | L |
| M4 | 4 | Complete inspectors | L |
| M5 | 5 | AI collaboration polish | M |
| M6 | 6 | Versions/export/pro workflows | L |
| M7 | 7 | A11y/perf/cutover | M |

## Sequencing notes

- M0 → M1 is strictly serial (everything styles against tokens/shell).
- M2 and M3 can overlap once M1 lands (different files: `timeline/` vs `player.ts`/monitor).
- M4 needs M2's selection model stable; M5 needs M4's inspector headers for provenance; M6 needs M5.
- If time-boxed, the minimum shippable remodel is M0+M1+M3+M4 (looks professional, plays, tunes) with M2's drag interactions following — timeline *rendering* already works at baseline, drag is the long pole.

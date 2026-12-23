# CutCraft Studio UI Remodel — Design Plan

**Status:** Plan (pre-implementation) · **Scope:** `cutcraft/ui` (Vue 3 + TypeScript + Vite + Pinia + Tailwind)
**Companion:** [`roadmap.md`](./roadmap.md) — phased delivery with exit gates.

---

## 1. Product context

CutCraft is a local-first AI video editor (binds `127.0.0.1:8787` via `cutcraft serve`): talking-head footage in → editable vertical short out. The user is an editor working iteratively with AI agents — they ingest footage, let the brain draft a cut, then tune it by hand (trim, caption, color, mix) and export per-platform.

Design implications:

- **Pro tool, not a wizard.** Dense, keyboard-driven, immediate feedback. Every parameter reachable without chat (that's the point of the inspectors), chat/AI panel as an accelerator, not a gate.
- **Local and fast.** No network latency excuses: ops round-trip target < 50 ms, scrub at 60 fps. The UI must never feel like it's waiting on the server except for renders/analysis, which are explicit async jobs with progress.
- **Trust through provenance.** AI-made edits are visually marked; the user can accept/reject/re-roll/lock anything. The UI is the trust surface of the whole agent system.
- **One screen, always.** This is a workstation layout, not pages. Projects list is a launcher; the editor is a single persistent shell.

### Current state (honest baseline)

Working today: app shell, projects list, project loading by route, left tabs (Media/Transcript/Story/Sounds/Assistant), program monitor shell, right tabs (Inspector/Direct & QA/Queue/Treatment/Versions), timeline render + click-select + ruler seek, clip/sound/overlay/caption inspectors, AI proposal accept/reject, treatment panel, versions panel, 34 Vitest tests. **Not yet:** monitor video playback wiring (stage renders black), timeline drag/trim/waveforms/multi-select, most keyboard pro-workflows, the glass design system (current styling is flat panels + ad-hoc classes), Playwright e2e.

This plan remodels the presentation and interaction layer to a professional glassmorphism system. It does not change backend contracts, the ops registry, or the integer-ms timebase.

---

## 2. Design principles

1. **Glass with a job.** Glassmorphism is used to layer tool chrome over the content (monitor, timeline, media) — never to decorate empty space. Every glass surface must separate *tools* from *media*, not add noise.
2. **Media is the hero.** Footage, waveform, and transcript get the contrast and saturation; chrome stays quiet (desaturated dark glass, one accent).
3. **One accent.** Brand red (`#D2402B`, already our token) means *action/selection/playhead*. Everything else is neutral. Semantic colors (ok/warn/bad) appear only as status, never as decoration.
4. **AI is visible, never magical.** Agent-made items carry agent tint + badge; low-confidence ASR/cuts are marked, not hidden. No "unverified" badges are faked — if it's approximate (live preview), it says so.
5. **Keyboard is a first-class input.** Every mouse action has a shortcut; the shortcut is shown in the tooltip. J/K/L shuttle semantics are respected.
6. **Server-authoritative, locally instant.** Drags are optimistic; the op fires on release through the typed registry. Undo/redo always reflects server truth. No duplicated edit logic in TypeScript.
7. **Calm density.** Pro tools are dense, but density comes from a strict 4 pt spacing grid and type scale — not from shrinking everything.

## 3. Visual design system — "bench glass"

### 3.1 Base and surfaces

The app sits on a near-black bench (`#0B0C0C`–`#101312`). Panels are glass over it:

| Layer | Token | Value | Use |
|---|---|---|---|
| Bench | `--bench` | `#0B0C0C` | App background behind everything |
| Glass panel | `--glass` | `rgba(23, 27, 25, 0.72)` + `backdrop-filter: blur(14px) saturate(1.2)` | Left/right panels, top bar, floating cards |
| Glass raised | `--glass-2` | `rgba(32, 37, 34, 0.82)` + blur 18px | Inspector cards, menus, popovers, dialogs |
| Glass inset | `--glass-inset` | `rgba(16, 19, 18, 0.55)` (no blur needed) | Track lanes, wells, code/JSON blocks |
| Hairline | `--line` | `rgba(217, 223, 216, 0.10)` | All borders (1 px) |
| Top highlight | inset shadow | `inset 0 1px 0 rgba(255,255,255,0.06)` | Every glass surface — the "edge light" that makes glass read as glass |

Rules: blur is expensive — max two stacked blurred layers anywhere; the monitor/timeline media never gets blurred. When content scrolls under a glass bar, the bar gets a bottom hairline + slight opacity increase (`--glass-solid` on scroll shadow).

### 3.2 Colour

Evolve existing tokens, don't reinvent the brand:

- Accent: `red #D2402B` (actions, selection outline, playhead, active tab underline).
- Neutrals: existing `bench/panel/ink/mute/line` light-side tokens are retired in the editor (dark-only tool); projects launcher may keep a light bench for contrast of entry point — decide in Phase 1, default: dark everywhere for one system.
- Semantic: `ok #2F7A52`, `warn #D9A81A`, `bad #D2402B` (bad reuses accent intentionally — errors are the one place red shouts).
- Agent tints (provenance): 6 muted hues, used only as a 3 px left edge + badge on AI-touched items. Never fill.
- Timeline track colours: video = desaturated green-grey, dialogue = neutral, captions = amber-tinted, music = blue-grey, SFX = olive. Always < 40% saturation so media thumbnails/waveforms dominate.

### 3.3 Typography

Existing stacks kept (system fonts, zero webfont cost): serif display (`Iowan Old Style/Palatino/Georgia`) for the wordmark and panel headings only; sans (`Segoe UI/system-ui`) for all UI; mono (`Cascadia Mono/ui-monospace`) for timecode, numbers, JSON. Scale (1.25 ratio):

| Token | Size/leading | Use |
|---|---|---|
| `display` | 20/24 serif 700 | Wordmark, empty-state headlines |
| `title` | 15/20 sans 600 | Panel headings |
| `body` | 13/18 sans 400 | Default UI text |
| `small` | 12/16 sans 400 | Secondary text, chips |
| `caption` | 11/14 sans 500 uppercase, tracking .04em | Section labels, tab labels |
| `mono` | 12/16 mono | Timecode `00:12.4`, durations, dB values |

Timecode is always mono and tabular — never allow layout shift from digit width changes during playback.

### 3.4 Shape, spacing, elevation

- Radius: panels 10 px, cards/inputs 8 px, chips/pills full, timeline clips 4 px. One scale, no arbitrary radii.
- Spacing: 4 pt grid only (4/8/12/16/24/32). Panel padding 12–16 px; control rows 28 px standard, 24 px dense (timeline toolbar).
- Elevation: three levels only — bench (0), glass panel (1), glass raised + shadow `0 8px 32px rgba(0,0,0,.45)` (2: popovers/menus/dialogs). No purple/blue glows, no drop shadows on flat panels.
- Focus: 2 px accent outline, offset 1 px, on `:focus-visible` everywhere. Glass never removes focus visibility — contrast of the ring is checked against both glass and bench.

### 3.5 Motion

Tokens: `--dur-fast 120ms`, `--dur-med 200ms`, `--dur-slow 320ms`; easing `--ease-out cubic-bezier(.2,.8,.2,1)` for entrances, `--ease-inout` for layout. Used for: panel tab crossfades, inspector swaps, popover scale-from-95%, timeline clip lift during drag, playhead (continuous, no transition — driven by rAF). `prefers-reduced-motion`: all non-essential animation off, drag lift becomes outline-only.

## 4. Information architecture — the shell

```
┌──────────────────────────────────────────────────────────────────────┐
│ TopBar: brand · Projects / <project name> · saved state · undo/redo  │
│         system chips · Render preview · Export final                 │
├──────────┬────────────────────────────────────────────┬──────────────┤
│ Left     │  Monitor: viewbar (Live/Rendered, notes)   │  Right tabs  │
│ tabs     │  Stage (program video + caption/overlay    │  Inspector / │
│ Media    │  layers + safe zones + approximate badge)  │  Direct & QA │
│ Transcript│ Transport (start/frame/play/frame/end      │  Queue       │
│ Story    │  + mono timecode)                          │  Treatment   │
│ Sounds   │                                            │  Versions    │
│ Assistant│                                            │              │
├──────────┴────────────────────────────────────────────┴──────────────┤
│ Timeline: toolbar (Split/Dup/Mute/Delete/Snap/zoom/Fit)              │
│           ruler · tracks (Titles/Video/Dialogue/Captions/Music/SFX)  │
│           playhead · drop line                                       │
└──────────────────────────────────────────────────────────────────────┘
```

Layout rules:

- Shell = CSS grid: `grid-template-rows: 40px minmax(0,1fr) auto`; middle row = `grid-template-columns: 300px minmax(0,1fr) 340px`; timeline height via `--tlh` (default 260 px, splitter-draggable, persisted to localStorage — already implemented, keep).
- Panels collapsible (chevron on tab bars) to give the monitor/timeline room; collapsed state persists per panel.
- Breakpoints: ≥1440 full three-column; 1100–1439 right panel 300 px, left 264 px; <1100 left/right become overlay drawers toggled from top bar (editor remains usable, timeline keeps full width). Below 760 px the editor is read/trim-only with a "desktop recommended" notice — this is a desktop pro tool, mobile gets the projects list + preview, not a pretend editor.
- The monitor stage preserves project aspect (9:16 default) letterboxed on black; safe-zone guides (title/action safe per platform) toggleable, drawn as hairlines, never baked into the video element.

### 4.1 TopBar

Brand (serif wordmark, click → projects) · breadcrumb (Projects / name-as-button → rename) · save state (mono-ish small: "All changes saved 14:32" / "Saving…") · Undo/Redo (disabled states from history cursor) · system chips (FFmpeg ok/warn, runtime/GPU, ASR provider, LLM provider — each with tooltip of full version string) · job progress (inline bar when render/analyze/generate running) · Render preview (ghost) · Export final MP4 (accent) · Download MP4 (appears when a render exists). Chips hide on narrow widths rather than wrapping — the bar never wraps (this was a bug in the first pass).

### 4.2 Left panel (library)

Tabs: Media · Transcript · Story · Sounds · Assistant.

- **Media:** footage cards (thumb/proxy still, duration, dims) + Add video (file input + drag-drop onto panel). Card actions: add to timeline end, analyze. Music/SFX assets listed in Sounds, not here.
- **Transcript:** per-asset word list, speaker labels when available, click-to-seek (done), word confidence underlines for low-confidence words, search box filtering words, click-drag word-range selection → "cut / restore" actions (Phase 4). Long lists virtualized.
- **Story:** brief textarea, target duration + aspect, Generate. Candidate moments list with rationale; drag a moment onto the timeline adds the clip (op on drop).
- **Sounds:** SFX catalogue by name (add-to-playhead / drag to timeline at drop time), music bed picker (sets `music_asset_id`, gain, ducking toggle), sounds currently on timeline with remove.
- **Assistant:** scoped prompt box (scope = current selection/playhead/range shown as removable chips), autonomy segmented control (Auto / Review after / Review before), Apply + Re-roll, proposal cards with summary/rationale/confidence and Accept/Reject/Apply-all, treatment link. This is UI-2, mostly built — remodel aligns it to the glass system and adds scope chips.

### 4.3 Monitor + transport

- Stage: stacked `<video>` elements (A/B for cuts, R for rendered preview) — `Player` (player.ts) drives src switching by timeline position; caption layer renders current caption group; overlay layer renders title/overlay items; both pointer-events none.
- Viewbar: Live preview / Rendered preview segmented control (rendered disabled until a preview render exists), contextual note ("Instant, approximate…" vs "Out of date — re-render" vs "Exact render"), approximate badge on live view.
- Transport: |◀ ▶|◀ Play/Pause ▶| ▶| emulated glyphs consistent cross-platform (text buttons, aria-labels), mono timecode `now / total`, frame-step ±1 frame (plan fps), Home/End.
- Honest states: empty timeline message; "no audio" films still play; preview renders marked with plan revision mismatch warning.

### 4.4 Right panel

Tabs: Inspector · Direct & QA · Queue · Treatment · Versions. Inspector content swaps by selection (already the pattern), always with a header naming the object type + key attribute (role/name).

- **Inspector·Clip:** Timing (in/out/speed), Framing (focus x/y, zoom, mode), Transition (kind/duration), Fades, Audio (gain, fx chain select, mute), Color (LUT + intensity slider, exposure — backend ready since R5.1), lock toggle, Split-at-playhead, Delete. Structured as `<details>` sections with the caption-label style.
- **Inspector·Sound:** start/duration (computed from ms fields), gain, fades, loop, mute, delete.
- **Inspector·Caption/Overlay:** text, kind (title/lower_third/callout/progress_bar/logo/sticker/end_card), timing, size, position, color, animation.
- **Inspector·Captions:** enabled, preset, position, size, color/highlight, words-per-caption/line.
- **Inspector·Project:** name, dimensions/aspect, versions count.
- **Direct & QA:** feedback box → Request revision; QA verdict card (status badge, checks passed/total, details); requirements ledger (toggle-off/drop). Treatment link.
- **Queue:** active + recent jobs (kind, status, progress bar, pause/cancel where the run API allows).
- **Treatment:** style/pace/music-mood/caption-preset/notes with save/reset — the style contract the AI works to. Getting this right matters more than its size: it's the "direct the AI" surface.
- **Versions:** revision list (actor, duration, clips, label), Restore, current marker. A/B compare playback is a Phase-6 stretch (needs dual Player outputs).

### 4.5 Timeline (the centrepiece)

Tracks top→bottom: Ruler · Confidence · Titles · Video · Dialogue · Captions · Music · Sounds. Locked tracks show a "locked" lozenge in the label gutter (agents can't touch them — visual promise must match backend enforcement).

- Geometry: px-per-second zoom (6–260, slider + Ctrl-wheel zoom-to-cursor + Fit), 98 px label gutter (frozen while scrolling lanes), lane packing for sounds (already the model).
- Rendering: DOM for ≤ ~300 items (our scale: golden sets are 1 clip/short, real projects minutes-long with hundreds of items) with waveform `<canvas>` per audio clip (peak data from `/waveform/{aid}`, fetched lazily, cached in store). No canvas/WebGL timeline rewrite — DOM is enough at this scale and keeps a11y/keyboard simple. (This revises the roadmap's "canvas timeline" line: DOM first, measure, canvas only if profiling demands.)
- Interactions (server-authoritative on release, optimistic visuals during):
  - Select (click), seek (click ruler/dialogue lane), split at playhead (S/button), trim edges (drag handles, snap to cuts/beats/markers/playhead ±9 px, min duration guard), move clip (drag between slots with drop line), move/trim sounds & overlays (timed items), ripple delete (Shift+Del → `ripple_delete_clip` if/when op exists; else plain delete until then — no fake ripple).
  - Multi-select: Shift-click add, drag-box select (later phase).
  - Drag from Media/Story/Sounds onto lanes → op at drop position (`add_clip`/`add_sound`), drop-line follows pointer.
  - Double-click overlay → inline rename prompt (exists); double-click caption → Captions inspector.
  - Playhead: red 2 px line, follows Player time via rAF; auto-scroll toggle (keep playhead visible during playback).
- Toolbar: Split · Duplicate · Mute · Delete (danger) | Snap toggle | zoom −/slider/+/Fit. Buttons enable/disable by selection (already modeled).
- Empty state differs by cause: no project loaded / no footage ("Add footage…") / footage but no edit ("…generate a first draft or drag a moment here").

### 4.6 Export

Export is a dialog, not a button-with-hope (Phase 6 of roadmap): platform preset (reuse backend presets), exact vs preview kind, thumbnail pick (frame scrubber or auto), loudness/QA result after completion, download (MP4 + EDL/FCPXML/OTIO when available), range render (in/out) if backend exposes it. Triggered from "Export final MP4" in top bar; Render preview stays one click.

## 5. Interaction & keyboard map

Existing: Space play · Ctrl/Cmd+Z undo · Ctrl/Cmd+Shift+Z / Ctrl+Y redo · S split · M mute · Del/Backspace delete · ←/→ frame step (Shift = 1 s) · Home/End · +/− zoom · Esc clear selection. Guarded while typing in inputs (already correct).

Add in pro-workflow phase: J/K/L shuttle (reverse-pause-forward, repeat = faster), I/O set range, B blade toggle, V select tool, Ctrl+D duplicate, Ctrl+wheel zoom, ,/. nudge selected ±1 frame, Ctrl+Enter apply proposal, [ ] prev/next edit point. Every shortcut listed in its button tooltip (`title="Split at playhead (S)"` pattern already in use).

Drag rules: 4 px movement threshold before a drag "starts" (click stays click); Esc cancels mid-drag and restores visuals; during drag the item lifts (translate + shadow), peers don't move; on release exactly one op fires; failed ops revert via plan refresh from server (store already replaces plan from op response).

## 6. States catalogue (every component needs all of these)

- **Empty:** projects (none yet), media (no footage), timeline (three variants above), transcript (not analyzed), queue (no jobs), versions (none saved).
- **Loading:** job progress in top bar + panel-local skeletons (not spinners for panel loads); button busy state disables re-entry.
- **Error:** toast (7 s, red-accent) for op failures; inline error card for panel loads (treatment/versions/QA) with retry implied by tab re-open. Never silent failure, never fake success.
- **Disabled:** reason in tooltip where non-obvious (e.g. Rendered preview: "Render a preview first").
- **Selection:** accent outline 2 px on timeline items + inspector swap; multi-select later adds filled tint.

## 7. Accessibility (WCAG 2.2 AA)

- Contrast: text on glass ≥ 4.5:1 verified against worst-case backdrop (bright video under glass → glass opacity steps up; measure with the monitor playing bright footage).
- Focus-visible ring on every interactive element; tab order follows visual order; timeline is a `role="slider"`-adjacent pattern: clips focusable, arrow keys move playhead when timeline focused, Enter selects.
- Tabs use real `tablist` semantics (already), aria-selected, arrow-key tab navigation.
- All icon/text buttons carry `aria-label`; icon glyphs are text, not emoji.
- `prefers-reduced-motion` disables panel/drag animations.
- Touch targets ≥ 36 px on panel controls (28 px allowed only in dense timeline toolbar with keyboard parity).

## 8. Performance budgets

| Metric | Budget | How measured |
|---|---|---|
| Op round-trip (median) | < 50 ms | Existing backend; UI adds no debounce on commit |
| Scrub/playback | 60 fps, playhead rAF | Playwright + manual frame timing on 5-min timeline |
| Cold start (dev → first paint) | < 3 s | Vite ready + mount; prod bundle ≤ ~180 KB gz JS |
| Timeline interaction frame | < 16 ms | DOM transforms only during drag; no layout thrash (cache lane widths) |
| Transcript/candidate lists | virtualize > 200 rows | windowing |

`backdrop-filter` discipline: blur only on panel chrome, never on scrolling content wells; if a low-end machine struggles, `--glass-alpha` can be raised (less transparency = cheaper than blur) via a "reduce transparency" media query fallback.

## 9. Technical structure (target)

```
src/
  design/tokens.css        # CSS vars: colour, glass, radii, motion, type (single source; Tailwind config reads the same values)
  components/ui/           # GlassPanel, Btn, Chip, SegControl, SliderRow, Field, Badge, Skeleton, Toast host
  components/panels/       # MediaPanel, TranscriptPanel, StoryPanel, SoundsPanel, Assistant(=views/AssistantView)
  components/inspectors/   # Clip, Sound, Overlay, Captions, Project, ColorSection
  components/timeline/     # TimelineCanvas (+ ruler/track/item), timeline-ops, commands
  components/monitor/      # Stage, Transport, ViewBar (extracted from EditorView)
  views/                   # ProjectsView, EditorView (shell only), DirectView, QueueView
  player.ts                # Real playback: drives <video> A/B/R, time, captions/overlay sync
  store.ts                 # Pinia: project/plan/selection/jobs/waveforms; loadProject/applyOp already server-authoritative
  api.ts                   # Typed client (already mirrors FastAPI; add missing wrappers as phases need them)
```

EditorView becomes layout-only (~150 lines); feature logic lives in `commands.ts` (split/duplicate/mute/remove), `timeline-ops.ts` (drag engines), `player.ts` (playback). Keep the lazy-store pattern in `utils.ts` (`getS()`) — module-load `useStore()` crashes the app, learned the hard way.

## 10. Testing & QA plan

- **Unit (Vitest, exists — 34 tests):** keep green; add tests per new util/op path (timeline geometry, snap, zoom-fit).
- **Component interaction:** each inspector control asserts the op it fires (pattern exists in InspectorClip.test).
- **Browser e2e (Playwright, add):** open project → timeline shows clip → click selects → inspector switches → split at playhead → undo → render preview job completes → download link appears. Screenshot each major state for visual review.
- **Visual regression:** screenshot the shell at 1440/1280/1024 widths + projects list; diff on token changes.
- **A11y:** axe pass on editor + projects; manual keyboard-only walkthrough of split/trim/delete flows.
- **Perf:** 5-min/300-item synthetic timeline scroll + drag test; record op round-trip medians.

## 11. Risks & non-goals

- **No backend changes.** API gaps (ripple delete op, range render, A/B compare) are noted as dependencies, not assumed.
- **No framework migration.** Vue 3 + Pinia stays; this is a remodel, not a rewrite. The old vanilla UI is already replaced — do not resurrect it.
- **Glass on bright video** can hurt caption legibility: caption layer renders on solid scrim, never bare glass.
- **Timeline DOM at very long timelines** (hour-long, thousands of clips) may need canvas later — measured trigger, not speculative.

## 12. Definition of done (whole remodel)

1. Tester completes a full edit tune-up (ingest → draft → trim/caption/color/mix → QA → export) from the UI alone, no chat, no prompt() dialogs.
2. Glass system consistent across every panel; no ad-hoc hex, radii, or shadows outside tokens.
3. All Phase items in `roadmap.md` exit-gated; Vitest + Playwright green; axe AA clean; perf budgets measured and recorded in `docs/STATUS.md`.

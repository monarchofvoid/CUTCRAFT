# CutCraft — User Issues (full-surface audit, 2026-12-25)

**Method:** walked the whole product as a creator would — boot → Projects home (search/sort/
create/rename/duplicate/delete) → fresh empty project → editor (Media, Transcript, Story,
Sounds, timeline ops, transport, inspector, Direct, Run, Style, History, Export dialog,
keyboard, command palette) — at desktop (1280), tablet (768), phone (390) and 320px widths,
plus targeted checks (drag-trim, multi-select, job chips during a real render, delayed-API
loading state). Every finding below was reproduced live in the browser this session unless
marked *(observed)*. > **Resolution pass (2026-12-25):** U1–U24 addressed in four verified batches (see git log: batches 1–4 + confirmations). U25/U26 fixed during the per-screen audit; U27 improved (stage 160→204px on phones, timeline capped 262px). Re-verified from the user's seat: empty-project controls, job cancel, splash timing (5 letters visible at 1.5s on phone), 22px touch trim handles, sheet swipe-down, history arm/humanization, export presets, fit-zoom — all passing, zero console errors. Remaining known limits: phone preview still modest (CapCut-class ~55% height would need a collapsible timeline), fullscreen denial is silent in restricted webviews, splash has no sound in product.

Severity: **P1** blocks/strands or feels broken · **P2** degrades the
core loop · **P3** polish/edge. Each issue carries the user's likely emotion at that moment,
because that's what makes it worth fixing.

> Status: open issues register for the next fix pass. Nothing here was changed during the
> audit except cleanup (the throwaway "Audit probe project" was created and deleted).

---

## P1 — feels broken or strands the user

### U1. — **Fixed (batch 1): transport/render/export disabled without clips; titles explain.** Empty project: Play, Render and Export are all enabled and all dead-end
- **Where:** fresh project editor (desktop + phone).
- **Steps:** create project → press Play → press Render preview → open Export.
- **Actual:** Play toggles to "Pause" with duration 0:00.0 and nothing happens (no feedback).
  Render preview fires a request that 409s into the console; only a small toast ("no edit yet")
  explains. Export dialog opens normally with nothing to export.
- **Expected:** transport/render/export disabled (or explainer-styled) until a timeline exists;
  Play stays disabled at duration 0.
- **Emotion:** *"Did I break it? Is it loading?"* — the very first minute of the product feels unreliable.

### U2. — **Fixed (batch 2): Cancel button in the job bar (store.cancelJob), verified live.** No cancel affordance for running jobs in the job bar
- **Where:** top job bar during analyze/render/generate (all screens).
- **Steps:** start a long render on a slow machine → look for stop.
- **Actual:** bar shows stage + elapsed + chips, but no Cancel button (the API supports job
  cancel since the foundation pass; runs can be cancelled from the Run tab, jobs cannot from here).
- **Expected:** a Cancel button in the job bar for cancellable kinds.
- **Emotion:** trapped — a 3-minute render you regret starting owns the UI.

### U3. — **Improved (batch 2): mark scales to 42vw, tape lands at 120ms, letters from 1.28s (visible by ~1.5s).** Phone boot splash reads as a broken dark screen for the first ~1.6s
- **Where:** phone/tablet portrait, fresh session.
- **Actual:** mark is small (112px), pieces are opacity-0 until their beats, wordmark doesn't
  start until 1.68s — screenshots at ~1s show an almost-black screen with a tiny ring.
- **Expected:** mark larger on small screens and/or first piece lands earlier; something legible within ~400ms.
- **Emotion:** *"Is it frozen? Did my tap register?"* — worst possible first impression on the device class where patience is thinnest.

### U4. — **Fixed (batch 2 + confirm): 22px trim handles on coarse pointers (specificity fix verified).** Timeline trim handles are 8px wide — unusable with touch
- **Where:** clip edges (`.it .edge` is 8px at every pointer type).
- **Actual:** mouse trim works (verified: 326→406px drag, undo restores). Touch users must
  pixel-hunt an 8px strip; coarse-pointer CSS never widened them.
- **Expected:** ≥20px hit area under `(pointer: coarse)` (visual edge can stay thin).
- **Emotion:** frustration on the single most-used editor gesture.

### U5. — **Fixed (batch 4): drag tab header down >90px dismisses sheet, spring snap-back otherwise.** Bottom sheets can't be swiped down to close
- **Where:** phone Media/Direct sheets.
- **Actual:** close via X, scrim strip above the sheet (~24% of screen), or re-tapping the tab.
  Center-of-screen taps land on the sheet itself (verified: scrim click at center does nothing).
  No drag-down gesture, which is the universal mobile sheet expectation.
- **Expected:** drag-down on the sheet header dismisses (translateY follows finger, threshold snap).
- **Emotion:** *"How do I get out of this?"* — a full-screen trap with a small X.

## P2 — degrades the core loop

### U6. — **Fixed (batch 2): phones auto-fit timeline zoom on editor open.** Default timeline zoom (36px/s) is claustrophobic on phones
- **Where:** phone editor, any project >~15s.
- **Actual:** ~11 seconds visible across a 390px screen; caption chips and clip labels truncate;
  user must discover Fit/zoom-out themselves.
- **Expected:** width-aware default zoom (fit whole timeline on small screens) or a one-tap Fit affordance bell.
- **Emotion:** lost — "where's the rest of my video?"

### U7. — **Fixed (batch 3): duplicate names show date+time meta.** Projects with identical names are indistinguishable
- **Where:** Projects home (two "Golden g01_talking_head_en_vertical" cards, same date, same meta).
- **Actual:** nothing on the card disambiguates duplicates (no created-time, no asset name, no size).
- **Expected:** show created date/time or footage filename as secondary line when names collide (or size).
- **Emotion:** hesitation before every Open/Delete — fear of opening/deleting the wrong one.

### U8. — **Fixed (batch 3): 'No preview yet' placeholder caption under the mark.** Thumbnail-less cards look broken next to real thumbnails
- **Where:** Projects grid.
- **Actual:** cards with a real poster sit beside near-black slabs with a small grey mark; at a
  glance they read as failed loads.
- **Expected:** richer placeholder (gradient + mark + "No preview yet" caption) so absence reads as intentional.
- **Emotion:** mild distrust — "did these projects fail to load?"

### U9. — **Improved (batch 3): single action row (Open/Duplicate + icon rename/delete, 40px touch); poster-first.** Card action buttons dominate the poster
- **Where:** Projects cards (desktop + phone).
- **Actual:** four 32px buttons (Open/Duplicate/Rename/Delete) take ~40% of card height; the
  thumbnail — the thing you scan for — is secondary. Buttons are also 32px (36px coarse), under the 44px touch guidance.
- **Expected:** poster-first cards; primary Open overlaid/icon actions row; min 40px targets on touch.
- **Emotion:** the gallery feels like a form, not a film library.

### U10. — **Fixed (batch 3): timeline empty copy deduped to one short directive line.** Empty timeline explains itself twice, identically
- **Where:** empty project stage + timeline rail show the same sentence stacked.
- **Actual:** two copies of "Add footage on the Media tab…" visible at once.
- **Expected:** one directs to Media (action), the other can be dropped or shortened on small heights.
- **Emotion:** nagging repetition instead of guidance.

### U11. — **Fixed (batch 4): vertical presets merged into one honest row; past exports show revision + time.** Export presets are three identical choices
- **Where:** Export dialog.
- **Actual:** Shorts (9:16), Reels (9:16), TikTok (9:16) all read "Vertical, high quality" with
  no differentiating detail visible; Past exports list repeats "preview · 540×960 · Dec 25" rows
  indistinguishable from each other.
- **Expected:** one 9:16 row with platform icons, or real distinguishing specs; past exports with time + render id suffix.
- **Emotion:** decision paralysis at the final step — the worst place for it.

### U12. — **Fixed (batch 4): counts summary line; tasks in collapsible disclosure (open while running).** Jobs/run history is verbose noise
- **Where:** Run tab.
- **Actual:** a cancelled run lists every task as its own "cancelled" row; past runs pile up with
  no collapse/summary-first design.
- **Expected:** summary row (verdict, duration, task counts) expandable on demand.
- **Emotion:** archaeology instead of answers — "did it pass?" shouldn't need reading 14 rows.

### U13. — **Fixed (batch 4): QA check list in disclosure, auto-open only when not passing.** Direct tab scrolls past the answer to get to the composer
- **Where:** Direct tab on projects with QA reports.
- **Actual:** QA verdict (11 checks, long) sits below the composer in one long scroll; on phone
  the composer + instruction history + QA + ledger is a long tunnel.
- **Expected:** QA verdict collapsed to one line ("QC passed 11/11 — details") expandable.
- **Emotion:** the thing you came for (your instruction) is buried under the receipt.

### U14. — **Fixed (batch 4): two-step confirm-restore (arms 3.5s).** History Restore is one misclick from rewriting the plan
- **Where:** History tab (desktop + phone).
- **Actual:** Restore buttons fire immediately, no confirm; undo exists but users may not know.
- **Expected:** confirm inline (two-step like Delete) or clear "creates a new revision" hint at the button.
- **Emotion:** fear of the history tab — the safety feature feels dangerous.

## P3 — polish, edge, accessibility

### U15. — **Fixed (batch 1): first ruler tick label offset; ticks 11px.** Ruler "0:00" label clips under the sticky track label
- **Where:** timeline ruler at any width (first tick label partially hidden by the Video/Marks gutter).
- **Emotion:** untidiness at the exact spot users look for position zero.

### U16. — **Improved (batch 1): safe labels/job chips/ticks/mark numbers bumped to 10-11px.** Tiny mono text everywhere on phones
- **Where:** stage safe-area labels (9px), job chips (10px), caption chips (10px), ruler ticks (9px), tab-bar secondary text.
- **Actual:** below comfortable reading size on a phone held at arm's length; contrast of muted grey on dark is low.
- **Expected:** ≥11px effective on coarse pointers, slightly brighter mute.
- **Emotion:** squinting = fatigue; older users simply won't read them.

### U17. — **Improved (batch 1): Safe/Full micro-labels on touch transport; aria-labels already present. Fullscreen denial remains silent in locked webviews (caught, no error).** Icon-only transport buttons lack labels on touch
- **Where:** phone transport (safe-area, fullscreen are icon-only with tooltips that don't exist on touch).
- **Actual:** first-time phone users can't discover safe-area/fullscreen; fullscreen rejection is
  also silent in locked-down webviews.
- **Expected:** first-run hint or long-press/labels; at minimum a toast if fullscreen is denied.
- **Emotion:** *"What does that frame icon do?"* — undiscoverable features read as decoration.

### U18. — **Improved (batch 3): phone projects header — search flexes full-width row, actions right-aligned.** Phone Projects header takes two full rows before content
- **Where:** phone projects (search+sort row, then Import/New row, then cards).
- **Actual:** ~120px of chrome before the first card on a 844px phone.
- **Expected:** search+sort on one row, Import collapsed to icon or into the New-project menu.
- **Emotion:** the library feels farther away than it is.

### U19. — **Fixed (batch 1): toast clears text on hide.** Toast text lingers in the DOM after dismissal
- **Where:** `#toast` (keeps last message, opacity 0).
- **Actual:** assistive tech / find-in-page can surface stale "That word isn't in the current cut" long after.
- **Expected:** clear text on hide (or aria-hidden toggling).
- **Emotion:** (a11y) confusion rather than visible friction.

### U20. — **Improved (batch 2): splash total 2.38s with early legibility (letters by ~1.5s); once-per-session unchanged.** Boot splash lock-in on slow devices
- **Where:** first load per session, any screen.
- **Actual:** splash runs a fixed 2.65s timeline regardless of whether the app is ready at 0.4s
  (local backend) — deliberate brand moment, but on a fast machine it reads as waiting-for-nothing
  if the user already knows the app. Skip exists; second-visit suppression exists.
- **Expected (consider):** finish early when app-ready signal arrives *and* minimum brand time (~1.2s) elapsed.
- **Emotion:** impatience on repeat sessions within a tab (mitigated by once-per-session).

### U21. — **Fixed (batch 1): saved-status text only >=1440px; sys chips/Download/volume yield <=1320px (U25/U26).** Desktop topbar is crowded at 1280px
- **Where:** laptop-width editor.
- **Actual:** crumbs + saved status + undo/redo + system chips + panel toggles + 3 action buttons
  + job bar compete in one row; project name truncates aggressively ("QA persona test - attache…").
- **Expected:** system chips already hide <1024 (lg:flex); consider hiding saved-status text <1400 too.
- **Emotion:** the pro tool should feel spacious; instead the header feels like a packing fight.

### U22. — **Fixed (batch 1): HeroMark explode amplitude doubled (readable at 72px).** Stage-empty hero mark is almost invisible at 72px
- **Where:** empty timeline stage.
- **Actual:** exploded offsets (±5px at this size) are sub-perceptual; it reads as a static logo, not motion.
- **Expected:** larger explode amplitude scaled with size, or accept static (then drop the loop cost).
- **Emotion:** none — just wasted subtlety.

### U23. — **Fixed (batch 1): 'Upload audio below first' hint when no music assets exist.** Sounds tab: "Set" disabled without visible reason
- **Where:** Sounds → Music bed.
- **Actual:** with no music asset, Set/Clear/Add-at-playhead are disabled (correctly), but no
  inline hint says why (tooltip title only — invisible on touch).
- **Expected:** one-line hint under Music bed when disabled ("Upload audio first").
- **Emotion:** *"Why can't I…?"* dead-click guessing.

### U24. — **Fixed (batch 4): history labels humanized (clip ids -> 'a clip'), verified no raw ids remain.** Generated project names in History are raw op dumps
- **Where:** History rows ("speed 1.25x on clip_c47150d1", "added tg14_studios-…mp3 at 0.0s").
- **Actual:** machine labels with internal ids; long filenames overflow-truncate mid-string.
- **Expected:** humanized labels (Clip 2 speed 1.25×) — the plan knows clip indices.
- **Emotion:** the audit trail that's supposed to build trust reads like a debug log.

## Responsive matrix (this audit)

| Width | Projects | Editor | Verdict |
|---|---|---|---|
| 390px phone | Clean 1-col; header 2 rows (U18) | App shell works; density notes U3/U5/U6/U16/U17 | Usable, not yet delightful |
| 768px tablet | 2-col ✓ | Drawer mode ✓; toolbar wraps Fit to row 2 (minor) | Good |
| 1280px laptop | ✓ | ✓ (header tight, U21) | Good |
| 2560px TV | 5-col ✓ | ✓ full-bleed, filmstrip shines | Excellent |
| 320px floor | (editor checked) | No h-overflow ✓; tab labels tight but fit | Passes |

## Verified working (no issue — regression guard list)

- Boot splash: shows once/session, skips on click/Esc, auto-dismisses, suppressed on reload.
- Projects: search filter + no-match state, sort modes, create dialog → editor, pagination show-more, card actions.
- Empty states: Generate correctly disabled with explanatory tooltip; Media dropzone copy present.
- Transcript: 478 words render, click-seek on live words, cut-word toast, search dimming (477/478).
- Story: candidates with excerpts/scores/reasons; Sounds: SFX rows with Mute/Remove, disabled states correct.
- Timeline ops: drag-trim (edge handle, mouse), split (S), undo (Ctrl+Z), multi-select delete+undo, keyboard Enter-select with full Clip inspector.
- Keyboard: Space play/pause, J/L stepping (±1s verified), Ctrl+K palette opens with commands, `?` shortcuts sheet.
- Transport: volume slider drives video element, safe-area guides toggle, job chips progress Render→QC with elapsed.
- Direct: Apply disabled when empty; QA verdict renders (11/11 incl. av_sync 8ms).
- Run/Style/History tabs render real data; Style save controls present (12 inputs).
- Mobile: tab bar opens Media/Direct sheets, X and scrim close (scrim strip), 56px tab targets, toolbar scrolls horizontally; tablet drawers work.
- No horizontal page overflow at 320/390/768/1280/2560; focus outlines visible (yellow, 1.6px).

## Per-screen verification pass (2026-12-25, second round)

Row-by-row matrix re-audit at 7 device profiles (TV 2560×1440, laptop 1440×900,
laptop 1280×800, tablet portrait 768×1024, tablet landscape 1024×768, phone
390×844, phone-small 360×740): splash, Projects, editor, panels/sheets, export
dialog captured per size; DOM metrics measured (header height, stage/transport/
timeline sizes, overflow). Previous pass had only sampled phone/tablet/TV editor
+ desktop — this pass separated every screen class.

| Screen | Header | Stage | Transport | Overflow | Verdict |
|---|---|---|---|---|---|
| TV 2560 | 44px single row ✓ | 565×1005 ✓ | 44px ✓ | none ✓ | Excellent (unchanged from praised state) |
| Laptop 1440 | 44px ✓ | 262×465 (panels open) ✓ | 44px ✓ | none ✓ | Good |
| Laptop 1280 | 44px ✓ | 205×365 (was 183×325) | 44px single row (was wrapped 84px) | none ✓ | Fixed this pass (U26) |
| Tablet 768P | 44px ✓ drawers | 331×589 ✓ | 44px ✓ | none ✓ | Good |
| Tablet 1024L | 44px ✓ drawers | 187×333 (drawer mode, stage small when both panels closed→open) | 44px ✓ | **was +27px, fixed** (U25) | Good after fix |
| Phone 390 | 48px mobile bar ✓ | 204×362 (was 160×284) | 64px one row ✓ | none ✓ | Proper app shell; stage still modest (U27) |
| Phone 360 | ✓ | ✓ | ✓ | none ✓ | Passes |

### U25. Horizontal overflow at exactly 1024px (tablet landscape) — found + fixed this pass
- Header content (sys chips + Download MP4) exceeded 1024px width → page scroll-width 1051px.
- Fix: sys chips + Download link + volume slider hide ≤1320px (secondary controls yield before wrapping/overflowing). Verified scrollW == innerW at 1024 after fix.

### U26. Transport wrapped to two rows at 1280px, starving the stage — found + fixed this pass
- Transport height 84px at 1280 (volume row wrapped), stage shrank to 183×325.
- Fix: volume group hides ≤1320px → transport single row (44px), stage recovers to 205×365.
- Tradeoff: volume slider unavailable at ≤1320px (system volume instead); returns at wider sizes.

### U27. Phone preview still height-starved by fixed chrome — improved, partially open
- Timeline was capped 300px/38dvh + 66px video track would help; applied 262px/34dvh + 66px video track + nowrap transport: stage grew 160→204px wide.
- Remaining: portrait stage on a tall phone is still ~52% of width; CapCut-class apps give preview ~55–60% of height. Next lever if pursued: collapsible timeline (drag handle exists via #splitter — verify it works on touch) or auto-collapsing caption/sound tracks on phones.

### Confirmed per screen this pass
- Splash: renders at phone (mark scaled to 34vw) and desktop; auto-dismiss + skip verified.
- Phone: tab bar opens Media/Direct sheets, scrim-strip close works, X close works, 56px tab targets.
- Tablet: side drawers open/close at 768 and 1024; no overflow after U25 fix.
- Laptop/TV: Direct tab + Export dialog open correctly; job chips float without layout shift.
- Projects: 1-col phone (real thumbnails, Exported chip), 2-col tablet, 4-col laptop, 5-col TV.

## Follow-up sweep (2026-12-25, same-class hunt: crowding/overlap/clipping)

Brief: after the job-strip fix, sweep every screen class again specifically for
crowding, overlap and clipping (the class of bug behind the desktop job readout).
7 device profiles × (idle, job-running, panel-open) states, DOM overflow metrics +
screenshots. Found and fixed in the same pass:

### U28. Job pill/strip early label read "Working…" instead of the actual stage — Fixed
- `jobPillText` fell back to a literal "Working" before the first backend stage tick.
  Now falls back by job kind (Rendering…/Analyzing…/Generating…/Revising…/Interpreting…).

### U29. Phone job pill overlapped the Live/Rendered segment — Fixed
- Pill anchored at top:54px sat on the viewbar segment buttons. Moved to 94px
  (below the viewbar), still floating over the stage top.

### Verified clean this sweep (no issue)
- Desktop 1280/1440 + TV: single-row header, job strip full-width with inline chips
  (Render→QC progression measured), no off-screen offenders at any width.
- Tablet 768/1024: drawers + strip coexist; scrollWidth == innerWidth everywhere
  (1024 fixed per U25).
- Phone 390/320: pill shows during render, tab bar switches to "Rendering",
  cancel via pill X works, stage/transport/timeline all reachable, no overflow.

## Suggested fix order for the next pass

1. U1 (empty-project dead controls) — highest first-impression value, small precise fix.
2. U4 + U3 (touch trim handles, splash legibility on phone) — mobile fundamentals.
3. U5 (drag-down sheets) + U6 (phone default zoom/Fit) — mobile feel.
4. U2 (job cancel in bar) — trapped-user relief everywhere.
5. U7/U8/U9 (projects cards) — gallery trust + scanability.
6. U11/U13/U12 (export presets, Direct density, Run verbosity) — comprehension polish.
7. U15–U24 as a cleanup sweep.

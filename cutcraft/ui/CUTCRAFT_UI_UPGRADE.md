# CutCraft UI upgrade specification

This file is a complete instruction set for an AI coding assistant working on the CutCraft frontend. Put it in the repository root next to `src/`.

## 0. Instructions for the AI

Paste this to start:

> Read `CUTCRAFT_UI_UPGRADE.md` fully. Do Phase 0 and report what you find in the backend before changing any code. Then do one phase at a time. After each phase run the type check and tests, list what changed, and stop for my review.

Rules that apply to every phase:

1. **Stack stays:** Vue 3 `<script setup>`, TypeScript, Pinia, Vue Router, Tailwind (v3 directive style), Vitest. No framework migration.
2. **Never invent an endpoint, a tool name, a parameter or a response field.** Read it in the backend (`cutcraft/api/app.py` and its models). If it does not exist, say so and either add it to the backend with my approval or hide the control.
3. **No fake features.** No "coming soon", no button without behaviour, no mock data in production code.
4. **Server is the source of truth.** Every edit goes through `POST /projects/{pid}/ops`. The UI may preview optimistically but must roll back on error.
5. **Every async surface has four states:** loading (skeleton), empty, error (with retry), content.
6. **No `alert`, `confirm`, `prompt`, `innerHTML` of user text, or new `window.*` globals.**
7. **Components use design tokens only.** No hex values or Tailwind palette colours (`red-600`, `green-50`) in `.vue` files.
8. Small commits, one concern each.

## 1. Scope of the analysis behind this file

Analysed: the uploaded `src/` folder (views, components, store, API client, CSS, tests). Findings come from reading the code, not from running it.

**Not available:** the backend, `package.json`, `index.html`, Vite config and Tailwind config. Every endpoint below is taken from what the frontend calls. Treat response shapes as unconfirmed until Phase 0.

## 2. Current state

The foundation is good: a single API client, server-authoritative edit operations, a token file, a working drag/trim timeline and some tests. The problem is that much of the product looks present but does not work, and the multi-agent pipeline is almost invisible.

### 2.1 P0 bugs (fix before any visual work)

| # | Where | What happens | Fix |
|---|---|---|---|
| 1 | `InspectorClip` `inMs`/`outMs` setters | Typing a new In or Out calls `set_speed` with the old speed. The edit is silently lost. | Call `trim_clip` (see 2.4). |
| 2 | `InspectorClip.splitAtPlayhead` | Sends timeline time as `at_src_ms`. Cuts in the wrong place. | Convert with `tlToSrc(placedItem, Player.t)`. |
| 3 | `commands.ts` `Cmd.split` | Compares timeline time with source time, and calls `tlToSrc` without `start` (result `NaN`). The whole file is also never imported. | Rewrite on `layoutPlan`, then wire it to buttons and keys. |
| 4 | `InspectorSound` fade fields | Labelled ms, value is seconds, setter multiplies by 1000. Entering 200 saves 200,000 ms. | Read and write ms directly. |
| 5 | `InspectorOverlay` `durMs` | Shows `end_ms` as duration. | `(end_ms - start_ms) / 1000`. |
| 6 | `ProjectsView.createProject` | Creates the project but never navigates to it or refreshes the list. | `router.push` to the new project. |
| 7 | `StoryPanel`, `DirectView` | Generate and revise return a job that nobody polls. The UI never updates. | Central job tracker (7.3). |
| 8 | `EditorView.pollJob` | After a render, the project is not reloaded, so "Rendered preview" stays stale. It also sets `Player.setView`, while the UI reads `S.view`. | Reload project, set `S.view`. |
| 9 | `EditorView.initKeys` | Removes the wrong function reference. Listeners stack on each visit, so Space can toggle twice and appear dead. | Named handler, remove in `onUnmounted`. Same for `bus.on`. |
| 10 | `EditorView.initSplitter` | Runs on mount and again on every `mousedown`, stacking listeners. Saved height `cc_tlh` is never restored. | One `@pointerdown` handler; restore on mount. |
| 11 | Right panel tabs (`v-show`) | Children mount before the parent sets `S.pid`. On refresh or deep link, Versions, Treatment, QA and ledger can stay empty. | `watch(() => S.pid, load, { immediate: true })`. |
| 12 | Monitor `#stage` | Always `aspect-video` with `object-cover`. A 9:16 project is cropped in preview. | Set `aspect-ratio` from `project.profile`. |
| 13 | `AssistantView` | Shows "Instructions apply to: clip X" but always sends `tags: []`. | Send real tags (6.1). |
| 14 | `AssistantView.reRoll` | Text is cleared after applying, so Re-roll does nothing. | Keep `lastInstruction`. |
| 15 | `api.ts` run routes | `API_BASE` is `/api` and the paths start with `/api/runs`, giving `/api/api/runs/...`. | Confirm the route, then use `/runs/...`. |
| 16 | `TranscriptPanel.seekTo` | Seeks the timeline using source-file time. | Map through the placed clips. |

### 2.2 P1: controls that do nothing, and hidden backend features

- **Dead controls:** project search, sort, Import, Duplicate, Rename, "Save project settings", overlay "Save". Asset click only logs to console. "Drag a video file here" has no drop handler. "Run analysis to enable preview" has no button and no client function.
- **Backend functions with no UI:** brand get/set, project jobs list, renders list and detail, waveform, locks, task skip/retry/approve/reject/revert, run event stream.
- **Unreachable:** the captions inspector (nothing ever selects `captions`; there is no captions lane). No controls for timeline zoom, snap, undo or redo.
- **Missing playback:** sounds and music are silent in live preview; `#vB` is never used, so cuts can flash black.
- **Data flow:** `api.ts` never sends an auth token although `/system` reports `token_required`. `timeout` is accepted but not implemented. `apiExportProject` expects JSON from what looks like a zip download. `apiExportTimeline` posts a different body to the same `/render` route.
- **Input flooding:** range and text inputs send one operation per movement or keystroke, which also fills undo history. Speed is sent as a string.

### 2.3 Design problems

- Green-tinted greys can bias colour judgement of footage.
- Red is primary button, focus ring, selection, playhead and hover at once, so it means nothing.
- Fixed 300 px and 340 px side panels; the header hides overflow, so Export can be clipped.
- Five right tabs in 340 px. Instructing the AI is split across "Assistant" and "Direct & QA".
- Intent and QA are printed as raw JSON. Errors and success boxes use light-theme colours.
- Tab switching destroys panel state (typed brief, proposals).

### 2.4 Reference fixes

```ts
// InspectorClip.vue: commit on @change, not on every input
function setIn(sec: number) {
  if (!clip.value) return;
  op('trim_clip', { clip_id: clip.value.id, src_in_ms: Math.round(sec * 1000) });
}
function setOut(sec: number) {
  if (!clip.value) return;
  op('trim_clip', { clip_id: clip.value.id, src_out_ms: Math.round(sec * 1000) });
}
function splitAtPlayhead() {
  const it = layoutPlan(S.pd?.plan).find((x) => x.clip.id === clip.value?.id);
  if (!it || Player.t <= it.start || Player.t >= it.end) {
    return toast('Move the playhead inside this clip to split it', true);
  }
  op('split_clip', { clip_id: it.clip.id, at_src_ms: Math.round(tlToSrc(it, Player.t)) });
}
```

`InspectorClip.test.ts` currently expects `speed: '1.5'`. Change it to the number `1.5`.

## 3. Experience direction

**Who and how they arrive:** a creator with raw footage, a goal and limited patience. Hopeful, and worried the AI will wreck the edit or hide what it did.

**What they should feel:** in charge. "I direct, the crew works, I can see and reverse everything."

**Arc:** drop footage → state intent → watch the crew work → mark what is wrong → get a fix → export with confidence.

**Atmosphere:** a film cutting room at night. Neutral grey walls so the picture is the only colour in the room, a lit screen, and a yellow grease pencil that editors used to mark film. Quiet, precise, unhurried.

**It must never feel like:** a SaaS dashboard, a neon "AI" demo, or a toy.

**The memorable moment:** you draw a yellow mark over a bad section, type "tighten this", and watch agents pick up exactly that section.

## 4. Brand and logo

### 4.1 Mark: "the splice"

A chamfered **C** cut at 45° and rejoined with a yellow strip of splicing tape. Source files are in `logo/`.

```svg
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-label="CutCraft">
  <path fill="#EDEDED" d="M56 8H20L8 20V44L22 30V26L26 22H56Z"/>
  <path fill="#F5C542" d="M8 44L22 30V36L11 47Z"/>
  <path fill="#EDEDED" d="M11 47L20 56H56V42H26L22 38V36Z"/>
</svg>
```

- Build `components/brand/CutCraftMark.vue` with props `size` and `mono`. In mono, fill both C parts with `currentColor` and omit the tape, leaving a gap.
- Wordmark: "CutCraft" in Archivo, weight 700, width 112%, letter-spacing -0.01em. Outline it to paths for any asset used outside the app.
- Lockup: mark height equals 1.4 × cap height; gap 0.4 × mark width. Clear space: 0.25 × mark width. Minimum size 16 px.
- Favicon: `logo/favicon.svg`.
- Do not rotate, add glow or gradient, or recolour the tape.
- `EditorView.test.ts` expects the text `CUTCRAFT`; update it to `CutCraft`.

### 4.2 Voice

Plain, calm, specific. Say what happened and what to do next. Sentence case. No exclamation marks, no "magic", no apologising. A button and its result use the same verb ("Export" → "Exported").

## 5. Design system

### 5.1 Colour means who

| Colour | Meaning |
|---|---|
| Yellow | **You**: primary action, selection, tags, marks |
| Cyan | **The agents**: running work, AI provenance, proposals |
| Coral | **Time and danger**: playhead, destructive actions, failures |
| Neutral grey | Everything else |

Never rely on colour alone: pair it with an icon, label or shape.

### 5.2 `design/tokens.css` (replace)

```css
:root {
  --bg-0: #0d0d0d;      /* monitor surround */
  --bg-1: #141414;      /* app bench */
  --bg-2: #1c1c1c;      /* panels */
  --bg-3: #242424;      /* cards, inputs */
  --bg-4: #2e2e2e;      /* hover, popovers */

  --line: rgba(255,255,255,.09);
  --line-strong: rgba(255,255,255,.18);
  --control-border: #7a7a7a;   /* 3:1 or better on all surfaces */

  --text: #ededed;
  --text-mute: #b8b8b8;
  --text-faint: #9a9a9a;       /* 4.8:1 or better on all surfaces */

  --you: #f5c542;    --on-you: #1a1400;
  --agent: #62c7d9;
  --danger: #ff6459; --danger-solid: #c4372d;
  --ok: #72d391;
  --warn: #ff9b4a;

  --clip-video: #2f5e4c;
  --clip-sound: #6a5320;
  --clip-title: #35496b;

  --font-ui: "Archivo Variable", "Noto Sans Devanagari Variable", system-ui, sans-serif;
  --font-time: "Spline Sans Mono Variable", ui-monospace, monospace;

  --t-11: .6875rem; --t-12: .75rem; --t-13: .8125rem;
  --t-15: .9375rem; --t-20: 1.25rem; --t-28: 1.75rem;

  --s-1: 4px; --s-2: 8px; --s-3: 12px; --s-4: 16px; --s-5: 24px; --s-6: 32px;

  --r-clip: 3px; --r-control: 6px; --r-panel: 10px; --r-dialog: 14px;
  --shadow-pop: 0 12px 32px rgba(0,0,0,.5);

  --dur-1: 120ms; --dur-2: 200ms; --dur-3: 320ms;
  --ease: cubic-bezier(.2,.8,.2,1);
  --tlh: 280px;
}
@media (prefers-reduced-motion: reduce) {
  :root { --dur-1: 0ms; --dur-2: 0ms; --dur-3: 0ms; }
}
```

Map these in `tailwind.config` under `theme.extend.colors`, `fontFamily`, `borderRadius` and `spacing`, including the class names already in use (`ink`, `mute`, `line`, `panel`, `dark-0…3`) until every template is migrated. Replace the glass blur with solid surfaces; blur over video costs GPU time and tints the picture.

### 5.3 Type

Self-host with `@fontsource-variable/archivo` (import `wdth.css`), `@fontsource-variable/spline-sans-mono` and `@fontsource-variable/noto-sans-devanagari`, so Hindi transcripts and captions render and the app works offline. Archivo for all UI; narrow width (85%) for timeline labels. Mono only for timecode and numeric fields, with `tabular-nums`. Remove uppercase from `summary`. No serif.

### 5.4 Icons and primitives

Use `@lucide/vue` (`lucide-vue-next` is deprecated), 16 px, 1.5 stroke. Use `reka-ui` for Dialog, Tabs, Select, Slider, Tooltip, Popover, Context Menu and Toast. Pin exact versions released at least two weeks ago.

### 5.5 Components (`src/components/ui/`)

| Component | Variants | Required states and behaviour |
|---|---|---|
| `Button` | primary, secondary, ghost, danger; sm/md | default, hover, active, focus, disabled with reason tooltip, loading (keeps width) |
| `IconButton` | ghost, toggle | `aria-label` required, tooltip with shortcut |
| `TextField`, `TextArea` | — | label bound by `for`/`id`, hint, error text |
| `NumberField` | unit suffix (s, ms, dB, ×) | drag to scrub, arrows, commit on Enter or blur, Esc reverts |
| `Slider` | with value readout | local preview while dragging, one op on release, double-click resets |
| `Select`, `Segmented`, `Switch`, `ColorField` | — | keyboard operable, commit once |
| `Tabs` | panel | arrow keys, `KeepAlive` content |
| `Dialog`, `ConfirmDialog` | default, destructive | focus trap, Esc, focus returns to trigger |
| `Toast` | info, success, error | one queue; replaces all three current toast methods; errors stay until closed |
| `Chip`, `Badge` | neutral, ok, warn, danger, agent | icon plus text |
| `ProgressBar` | determinate, indeterminate | `role="progressbar"` with values |
| `Skeleton`, `EmptyState`, `ErrorState` | — | see section 8 |

## 6. Signature UI

### 6.1 Grease pencil (tagging for re-edit)

The product's identity. Build it well.

- Toggle with **G** or the pencil button. The cursor becomes a pencil.
- Drag across the ruler to mark a time range, click a clip, sound or title to mark it, or choose "Whole video".
- A mark is a yellow hand-drawn bracket (SVG path with slight fixed jitter) above the timeline, numbered 1, 2, 3 in the order made. Numbers are meaningful because instructions can refer to them.
- Each mark appears as a removable chip in the Direct composer: `1 · 0:12–0:19`, `2 · Clip 4`.
- Send them as `tags` in `POST /projects/{pid}/instruct`. **Read the backend tag model first** and match it exactly.
- Keyboard route: **I** and **O** set a range, **Enter** adds the mark.
- While a run works on a mark, its bracket turns cyan and draws on; when done it gets a check and fades after a few seconds.

### 6.2 Relay (live agent run)

Replaces "Queue". Shows the queue of specialist agents working one after another.

```
Plan approved ─ Selects ✓ ─ Cut ✓ ─ Audio ● ─ Captions ○ ─ Colour ○ ─ QA ○
                                    "Lowering music under speech"  42%
```

- A horizontal compact strip sits above the timeline while a run is active. The **Run** tab shows the vertical detail.
- Each task shows name, state (queued, running, done, failed, needs approval, skipped), current message, duration and actions.
- Actions map to the task endpoints: Skip, Retry, Approve, Reject, Revert. Run level: Pause, Resume, Cancel.
- Show only the agents and states the backend reports. Do not hardcode the pipeline above.
- `review_before` and `review_after` autonomy: the run stops visibly at the gate, with Approve and Reject as the only primary actions.

### 6.3 Provenance

AI-made clips carry a thin cyan top edge and a small icon (replaces the "AI" pill). Hover or focus shows agent and rationale from `clip.provenance`. User-touched items drop the edge. A project toggle highlights all AI edits.

### 6.4 One brand animation

The splice: two halves slide together and the tape lands (320 ms). Use it only on app boot and on a successful export. Nothing else gets decorative motion.

## 7. Backend features and API contract

Full URL = `API_BASE` + path, where `API_BASE = import.meta.env.VITE_API_BASE || '/api'`. Media files are served from `/media/{pid}/{path}`, outside `/api`.

### 7.1 Every endpoint

Status: **W** wired, **P** partly working, **U** unused in UI.

| Feature | Method and URL | Request | Response used | Status | UI home |
|---|---|---|---|---|---|
| System health | `GET /api/system` | — | version, runtime, ffmpeg, gpu, asr, llm, llm_is_mock, token_required, home, import_dirs | P | Status popover |
| List projects | `GET /api/projects` | — | id, name, assets, renders, jobs | P | Projects |
| Create project | `POST /api/projects` | `{name}` | id, name | P | Projects |
| Get project | `GET /api/projects/{pid}` | — | project, profile | W | Editor |
| Analysis | `GET /api/projects/{pid}/analysis` | — | transcripts | P | Transcript, captions |
| Plan | `GET /api/projects/{pid}/plan` | — | plan, history, checkpoints, tools, markers | P | Editor |
| Apply edit | `POST /api/projects/{pid}/ops` | `{tool, params}` | message, warnings, plan | P | All editing |
| Undo | `POST /api/projects/{pid}/undo` | — | plan, history | P (keys only) | Top bar |
| Redo | `POST /api/projects/{pid}/redo` | — | plan, history | P (keys only) | Top bar |
| Upload asset | `POST /api/projects/{pid}/assets?role=footage\|music\|sfx` | multipart `file` | asset | P (footage only) | Media, Sounds |
| Add built-in SFX | `POST /api/projects/{pid}/sfx` | `{name}` | asset_id | W | Sounds |
| Waveform | `GET /api/projects/{pid}/waveform/{aid}` | — | step_ms, peaks | U | Timeline |
| Generate draft | `POST /api/projects/{pid}/generate` | `{brief, target_duration_s?, aspect?}` | job | P | Story |
| Revise | `POST /api/projects/{pid}/revise` | `{feedback}` | job | P | Direct |
| Instruct | `POST /api/projects/{pid}/instruct` | `{text, tags, autonomy?, intent_id?, answers?, render_kind?}` | status, intent, proposals or diff | P | Direct |
| Intent and ledger | `GET /api/projects/{pid}/intent` | — | intent, ledger | P | Direct |
| Drop requirement | `DELETE /api/projects/{pid}/ledger/{req_id}` | — | removed | W | Direct |
| Lock | `POST /api/projects/{pid}/locks` | `{scope, reason}` | lock | U | Timeline menu |
| Unlock | `DELETE /api/projects/{pid}/locks/{lid}` | — | — | U | Timeline menu |
| Job status | `GET /api/jobs/{jid}` | — | status, kind, stage, progress, message, result | P | Job tracker |
| Project jobs | `GET /api/projects/{pid}/jobs` | — | list | U | Run |
| Run control | `POST /api/runs/{rid}/{pause\|resume\|cancel}` (verify path) | — | ok, result | P (broken path) | Relay |
| Task control | `POST /api/runs/{rid}/tasks/{tid}/{skip\|retry\|approve\|reject\|revert}` (verify path) | — | ok, result | U | Relay |
| Run events (SSE) | `GET /api/runs/{rid}/events?after={n}` (verify path) | — | event stream | U | Relay |
| QA report | `GET /api/projects/{pid}/qa` | — | status, checks_passed, checks_total, details | P | Direct, Export |
| Versions | `GET /api/projects/{pid}/versions` | — | id, rev, label, actor, agent, duration_ms, clips, qa, current | P | History |
| Restore | `POST /api/projects/{pid}/versions/{rev}/restore` | — | revision, restored_from | P | History |
| Treatment | `GET`, `PUT /api/projects/{pid}/treatment` | style object | treatment | P | Style |
| Brand kit | `GET`, `PUT /api/projects/{pid}/brand` | name, font, primary, secondary, title_size, lower_third_size, logo/sticker/end_card asset ids | brand | U | Style |
| Render | `POST /api/projects/{pid}/render` | `{kind, platform, start_ms?, end_ms?}` | job | P | Monitor, Export |
| Renders list | `GET /api/projects/{pid}/renders` | — | list | U | Export history |
| Render manifest | `GET /api/projects/{pid}/renders/{rid}` | — | segments, formats, sha256, report_path | U | Export history |
| Project bundle | `GET /api/projects/{pid}/bundle` | — | file (verify) | P | Export |

**Not in the client.** Check whether the backend has these; if not, propose them and wait: trigger analysis, import bundle, rename, duplicate, delete project, update project profile, thumbnails or proxy frames, add clip from asset (check the `tools` array from the plan response first).

### 7.2 Ops observed in the frontend

`trim_clip`, `split_clip`, `move_clip`, `duplicate_clip`, `delete_clip`, `lock_clip`, `set_speed`, `set_crop`, `set_color`, `set_clip_audio`, `add_sound`, `update_sound`, `remove_sound`, `set_audio_mix`, `update_overlay`, `remove_overlay`, `set_caption_style`, `apply_proposal` (verify this last one).

Store the plan response's `tools` in Pinia and compare against this list. Expose any other useful tool (likely candidates to look for: transitions, adding a title, reframing).

### 7.3 Client infrastructure

**`api.ts`**
- Attach the auth token exactly as `app.py` expects it, on every call including upload and stream. Check how `<video>` and download links authenticate. Show a token screen on 401.
- Real timeout with `AbortController` (30 s default, none for uploads or streams).
- Turn FastAPI validation arrays into a sentence; never show raw JSON.
- Upload with `XMLHttpRequest` to get progress and cancel.
- Build media and bundle URLs in one helper; remove hardcoded `/api/...` from templates.
- Move the raw analysis `fetch` out of the store into `apiGetAnalysis`.
- Replace `any` with types generated from `/openapi.json` (`openapi-typescript`), if the backend declares response models.

**Job tracker** (store, not a view):

```ts
const TERMINAL = ['done', 'completed', 'failed', 'interrupted', 'cancelled']; // verify

async trackJob(job: { id: string }) {
  const pid = this.pid;
  this.job = job;
  let failures = 0;
  while (this.pid === pid) {
    try {
      const j = await apiGetJob(job.id);
      failures = 0;
      this.job = j;
      if (TERMINAL.includes(j.status)) {
        this.job = null;
        await this.loadProject();
        return j;
      }
    } catch (e) {
      if (++failures >= 5) { this.job = null; throw e; }
    }
    await new Promise((r) => setTimeout(r, 800 * Math.max(1, failures)));
  }
}
```

Use it for render, analyse, generate, revise and instruct. On project load, read `/jobs` and resume any unfinished job.

**Run stream:** `EventSource` cannot send headers, so read the body with `fetch`.

```ts
export async function streamRun(rid: string, after: number,
  onEvent: (data: unknown, id?: string) => void, signal: AbortSignal) {
  const res = await fetch(`${API_BASE}/runs/${rid}/events?after=${after}`, {
    headers: { Accept: 'text/event-stream', ...authHeaders() }, signal,
  });
  if (!res.ok || !res.body) throw new Error(`Could not follow the run (${res.status})`);
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buf += value;
    const blocks = buf.split(/\r?\n\r?\n/);
    buf = blocks.pop() ?? '';
    for (const block of blocks) {
      const lines = block.split(/\r?\n/);
      const data = lines.filter((l) => l.startsWith('data:')).map((l) => l.slice(5).trim()).join('\n');
      const id = lines.find((l) => l.startsWith('id:'))?.slice(3).trim();
      if (!data) continue;
      try { onEvent(JSON.parse(data), id); } catch { /* ignore malformed event */ }
    }
  }
}
```

Reconnect with backoff from the last seen id. Fall back to polling if streaming fails. Find out in the backend which response field carries the run id and what each event looks like.

## 8. Loading system

### 8.1 Rules

- Show a skeleton only if loading lasts more than 150 ms; once shown, keep it at least 300 ms.
- A skeleton copies the real layout, so nothing jumps.
- Refetching keeps old content visible with a thin top progress line.
- Known progress uses a percentage and stage name. Unknown uses an indeterminate bar. Never fake a percentage.
- Spinners only inside buttons.

### 8.2 Code

```vue
<!-- components/ui/Skeleton.vue -->
<script setup lang="ts">
withDefaults(defineProps<{ w?: string; h?: string; r?: string }>(),
  { w: '100%', h: '12px', r: 'var(--r-control)' });
</script>
<template>
  <span class="sk" aria-hidden="true" :style="{ width: w, height: h, borderRadius: r }" />
</template>
<style scoped>
.sk { display: block; position: relative; overflow: hidden; background: var(--bg-3); }
.sk::after {
  content: ""; position: absolute; inset: 0; transform: translateX(-100%);
  background: linear-gradient(90deg, transparent, rgba(255,255,255,.07), transparent);
  animation: sweep 1.4s var(--ease) infinite;
}
@keyframes sweep { to { transform: translateX(100%); } }
@media (prefers-reduced-motion: reduce) { .sk::after { display: none; } }
</style>
```

```ts
// composables/useDelayedLoading.ts
import { ref, watch, onScopeDispose, type Ref } from 'vue';
export function useDelayedLoading(busy: Ref<boolean>, delay = 150, min = 300) {
  const show = ref(false);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let since = 0;
  watch(busy, (b) => {
    clearTimeout(timer);
    if (b) timer = setTimeout(() => { show.value = true; since = Date.now(); }, delay);
    else if (show.value) timer = setTimeout(() => { show.value = false; }, Math.max(0, min - (Date.now() - since)));
  }, { immediate: true });
  onScopeDispose(() => clearTimeout(timer));
  return show;
}
```

Wrap each skeleton region in `aria-busy="true"` with one visually hidden "Loading …" label.

### 8.3 Skeleton per surface

| Surface | Shape |
|---|---|
| App boot | Splice animation, then the shell |
| Projects | 6 cards: 16:9 block, title line, meta line |
| Editor | Top bar, both panels, monitor at project ratio, 3 timeline lanes |
| Media | 4 rows: thumbnail and two lines; uploading files show name and real progress |
| Transcript | 3 paragraphs of uneven lines |
| Timeline | Ruler plus clip blocks of uneven width; waveforms fill in later |
| Monitor | Ratio-correct frame with a determinate bar while a proxy or render builds |
| Inspector | 4 section headings with field rows |
| Direct / QA | Verdict row plus 3 requirement rows |
| Relay | 5 station dots joined by a line |
| Style | Field grid and 2 colour swatches |
| History | 5 version rows |
| Export history | 3 rows |

## 9. Layout

```
┌ mark CutCraft / Project name · saved    ↶ ↷      status   Preview  [Export] ┐
├──────────────┬──────────────────────────────────────┬───────────────────────┤
│ Media        │                                      │ Inspect Direct Run    │
│ Transcript   │            monitor                   │ Style History         │
│ Story        │                                      │                       │
│ Sounds       │      |◀  ◀  ▶  ▶  ▶|   00:12.4      │                       │
├──────────────┴──────────────────────────────────────┴───────────────────────┤
│ relay strip (only while a run is active)                                    │
│ pencil  snap  zoom                                                          │
│ ruler and marks / video / sounds / titles / captions                        │
└─────────────────────────────────────────────────────────────────────────────┘
```

- Panels are resizable (240–420 px) and collapsible; sizes persist in `localStorage` inside try/catch.
- ≥1280 px: three columns. 900–1279 px: right panel is an overlay drawer. <900 px: monitor on top, panels as tabs below, timeline scrolls; editing by form fields still works.
- Primary actions never clip; secondary ones move into an overflow menu.
- Alignment: left-aligned panel content, one 12 px gutter, 8 px rhythm.
- "Assistant" merges into **Direct**. **Treatment** and **Brand** become **Style**. "Queue" becomes **Run**. "Versions" becomes **History**.

## 10. Screen specifications

### Projects
Grid of cards with thumbnail (placeholder if no endpoint), name, duration, clip count, last job state. Working search and sort on the client. Card menu: Open, Rename, Duplicate, Delete, Export bundle — only those the backend supports. Create uses a dialog with name and aspect ratio (send aspect only where accepted). Empty state: "No projects yet. Create one and add your footage." The whole card is one keyboard-focusable link; the menu is a separate button.

### Top bar
Mark, project name, save state ("Saving…", "Saved 4:32 PM", "Not saved. Retry"), undo, redo, status popover (FFmpeg, runtime, GPU, speech model, language model), Render preview, Export. Warn plainly if `llm_is_mock`: "No language model connected. Edits use the rule planner." Times use a 12-hour clock.

### Media
Drop zone over the whole panel, multi-file, per-file progress, cancel and retry; one failure does not stop the rest. Sections for footage, music and SFX. Rows show thumbnail, name, duration, size, analysis state. Click previews in the monitor. "Add to timeline" only if a tool exists.

### Transcript
Flowing paragraphs, not one word per row. Click a word to seek (mapped to timeline time). Highlight the current word. Words cut from the timeline are struck through. Selecting words creates a pencil mark. Search box. Virtualise above 2,000 words.

### Story
Brief, target length presets (15, 30, 60, 90 s, custom), aspect, "Generate draft". Disabled with reason when there is no footage. Shows job progress, then candidates as readable cards. Persist the draft brief in the existing `briefDraft`.

### Sounds
Upload music or SFX, search built-in SFX by name, preview, add at playhead. List placed sounds with mute and remove. Errors inline.

### Monitor and playback
Ratio-correct stage. Two-video buffering: preload the next clip in the hidden element and swap at the cut. Play timeline sounds with Web Audio, applying gain, fade and mute. Captions and all active overlays respect position, size and colour. Safe-area guides toggle. Badge "Live preview (approximate)" or "Rendered" or "Out of date — render again". Latest render = highest `plan_revision` of kind preview, not the first in the list. Volume and fullscreen.

### Timeline
Lanes: video, sounds, titles, captions. Header buttons: pencil, split, delete, snap, zoom slider (`setPps`), fit. Ctrl+wheel zooms around the pointer. Waveforms drawn on canvas from the waveform endpoint, cached. Ruler scrubbing by drag. Auto-scroll during playback and drag. Yellow outline for selection, coral playhead, dashed yellow drop line. Context menu: split, duplicate, mute, lock, mark, delete. Items are focusable with accessible names ("Clip 3, dialogue, 4.2 seconds"). Keep drag behaviour: one op on release, Esc cancels. Also cancel on `pointercancel`.

### Inspect
Sections: Timing (in, out, speed), Framing (focus pad plus sliders, zoom, fill/fit mode, transition in if supported), Audio (gain, fade in, fade out, effect, mute), Colour (LUT intensity, exposure), Lock. Same quality for sound, title and caption inspectors. Caption inspector opens from the caption lane and shows a live sample. Delete needs no confirm; show an "Undo" toast.

### Project settings (nothing selected)
Name, dimensions, aspect, reactive to the loaded project. Editable only if the backend supports updates; otherwise read-only.

### Direct
One composer: text, mark chips, autonomy (Auto, Review after, Review before), "Apply instruction". Below: clarifying questions as forms (send `intent_id` and `answers`), proposals with summary, rationale, confidence, Accept and Reject, then the requirements list and a readable QA report. Never print JSON; put raw data behind "Developer details". "Apply all" reports which items failed and keeps them.

### Run
Relay detail (6.2), then past jobs with status, duration, verdict and revision change.

### Style
Treatment form and brand kit (fonts, two colours, sizes, logo, sticker, end card picked from assets). Save bar appears only when changed. Warn before leaving with unsaved changes.

### History
Timeline of revisions: who (you or agent name), label, length formatted `m:ss`, clip count, QA badge, current marker. Restore asks for confirmation and says it creates a new revision only if the backend does.

### Export
Dialog: preset cards with a shape icon (project spec, Shorts, Reels, TikTok, Long form), QA status before starting, progress with stage, then result: resolution, loudness in LUFS, QA result, Download MP4, Download project bundle. Closing the dialog does not cancel the job; progress stays in the top bar. Past exports below. Never label the preview render as the final file.

## 11. Motion

| Element | Motion | Duration |
|---|---|---|
| Buttons, hover | colour change | 120 ms |
| Popover, menu | fade and 4 px rise | 120 ms |
| Dialog, drawer | fade and scale from .98 / slide | 200 ms |
| Clip reorder, split | items move to new place (FLIP) | 200 ms |
| Pencil mark | stroke draws on | 320 ms |
| Relay station complete | line fills to next station | 320 ms |
| Splice (boot, export done) | halves join | 320 ms |

Add the missing CSS for `<transition name="fade">` in `App.vue`. No entrance animation on lists or panels.

## 12. Keyboard shortcuts

| Keys | Action |
|---|---|
| Space, K | Play / pause |
| ← → / Shift+← → | One frame / one second |
| J, L | Back / forward 1 s |
| Home, End | Start / end |
| I, O, Enter | Range in, out, add mark |
| G | Grease pencil |
| S, D, M, Delete | Split, duplicate, mute, delete |
| Ctrl/⌘+Z, +Shift | Undo, redo |
| +, −, N | Zoom in, zoom out, snap |
| Ctrl/⌘+K | Command palette |
| ? | Shortcut sheet |
| Esc | Cancel drag, close, deselect |

Ignore single-key shortcuts while typing, in any form control, or with a dialog open.

## 13. Copy

| Situation | Text |
|---|---|
| Empty timeline | "Nothing on the timeline yet. Add footage, then generate a first draft." |
| No proxy | "Preview isn't ready for this clip." with an Analyse button (needs endpoint) |
| Upload failed | "{file} didn't upload. {reason} Try again." |
| Server unreachable | "Can't reach CutCraft. Check that the server is running, then retry." |
| Edit rejected | "That edit wasn't applied. {reason}" |
| Job failed | "{Job} stopped at {stage}. {message}" |
| QA warning | "Ready, with {n} things to check." |
| Deleted | "Clip deleted. Undo" |

## 14. Accessibility (WCAG 2.1 AA)

- Everything works by keyboard; drag actions have a form or key equivalent.
- Visible 2 px yellow focus ring with 2 px offset.
- Targets at least 32 px on desktop and 44 px on touch.
- Text contrast 4.5:1; control boundaries and icons 3:1.
- `header`, `nav`, `main`, `aside` landmarks and a skip link.
- Announce job start, finish and failure through one `aria-live` region; do not announce every percentage.
- Usable at 200% zoom; respect reduced motion.

## 15. Code structure and performance

```
src/
  api/            client.ts, auth.ts, projects.ts, edit.ts, ai.ts, runs.ts, render.ts, types.ts
  stores/         project.ts, ui.ts, player.ts, jobs.ts, run.ts
  composables/    useShortcuts, usePlayback, useTimelineDrag, useDelayedLoading, useRunStream
  components/     ui/, brand/, shell/, media/, monitor/, timeline/, inspector/, direct/, run/, export/
```

- Split `EditorView.vue` (557 lines) into shell, top bar, monitor, transport and export dialog.
- Delete `window.store`, `window.bus`, `window.Player`, `window.router` and the event bus; use imports and Pinia.
- Lazy-load Style, History and Export. Run the playback loop only while playing or after a change. Update caption DOM only when the active word changes.
- Migrate the store gradually: keep `useStore` as a façade until all callers move, so tests keep passing.

## 16. Tests

Existing tests depend on: `#left`, `#center`, `#right`, `#timeline`, `#tPlay`, `#tBack`, `#tFwd`, `#file`, `.glass-card`, and the Add video button being the first button in `MediaPanel`. Keep these hooks or update the test in the same commit.

Add tests for every P0 bug, the job tracker, the stream parser (split chunks, CRLF), mark-to-tag conversion, timeline-to-source mapping with speed and transitions, and unit conversions in all inspectors. Add one end-to-end path (Playwright): create → upload → generate → mark → instruct → export.

## 17. Phases

| Phase | Work | Done when |
|---|---|---|
| 0. Contract | Read backend; fetch `/openapi.json`; record real shapes, auth, run events, tags, tools; update section 7 | I have a written list of mismatches |
| 1. Repair | All P0 bugs, auth, job tracker, dead controls wired or removed | Each bug has a passing test |
| 2. Foundations | Tokens, fonts, logo, UI components, toast, dialogs, skeletons | No hex or palette classes in `.vue` files |
| 3. Shell | New layout, Projects, top bar, monitor | Works at 900, 1280 and 1920 px; 9:16 is not cropped |
| 4. Editing | Media, transcript, timeline, inspectors, playback with sound | Every observed op is reachable |
| 5. Agents | Direct, pencil, relay, run controls, QA, Style, History, Export | Every endpoint in 7.1 has a working UI or a written reason |
| 6. Polish | Motion, shortcuts, command palette, accessibility, performance | Keyboard-only run of the full path succeeds |

## 18. Definition of done

- [ ] No control without behaviour.
- [ ] No raw JSON, native dialogs or unexplained errors.
- [ ] Every async surface has loading, empty, error and content states.
- [ ] Every AI change is visible, attributed and undoable.
- [ ] A new user can go from upload to export without instructions.
- [ ] Type check, unit tests and the end-to-end path pass.
- [ ] No console errors or warnings.

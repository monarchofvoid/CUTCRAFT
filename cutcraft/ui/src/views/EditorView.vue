<template>
  <div class="editor-shell h-full flex flex-col">
    <header class="h-10 flex items-center gap-3 px-3 bg-panel border-b border-line flex-shrink-0 z-10">
      <button class="brandbtn flex items-center gap-2" @click="goHome" title="All projects">
        <span class="mark" aria-hidden="true"></span>
        <h1 class="text-lg font-serif font-bold tracking-wider">CUTCRAFT</h1>
      </button>
      <div class="proj flex items-center gap-2">
        <button class="ghost sm" title="Projects" @click="goHome">Projects</button>
        <span class="crumb text-mute text-sm">/</span>
        <button id="projName" class="pname-btn text-sm font-medium" :disabled="!project" @click="openRename">
          {{ project?.name || 'No project open' }}
        </button>
        <span id="saved" class="small muted" aria-live="polite">{{ savedStatus }}</span>
      </div>
      <div class="grow"></div>
      <div id="sys" class="sys text-xs flex items-center gap-1">
        <template v-if="system">
          <span class="chip" :class="system.ffmpeg ? 'ok' : 'warn'" :title="system.ffmpeg || 'FFmpeg not found'">{{ system.ffmpeg ? 'FFmpeg' : 'FFmpeg missing' }}</span>
          <span class="chip">{{ system.runtime }} / {{ system.gpu ? system.gpu[0] : 'CPU' }}</span>
          <span class="chip" :class="system.asrProvider ? 'ok' : 'warn'" :title="`speech recognition: ${system.asr}`">{{ system.asrProvider || 'no speech model' }}</span>
          <span class="chip" :class="system.llmProvider ? 'ok' : 'warn'" :title="`editor brain: ${system.llm}`">{{ system.llmProvider || 'rule planner' }}</span>
        </span>
      </div>
      <button id="rPrev" class="ghost sm" :disabled="!project || busy" @click="startRender('preview')">Render preview</button>
      <button id="rFinal" class="mark sm" :disabled="!project || busy" @click="startRender('final')">Export final MP4</button>
      <a id="dl" class="ghostbtn" :href="renderUrl" download hidden>Download MP4</a>
      <div id="topjob" class="topjob" :hidden="!jobActive">
        <span id="topjobTxt">{{ jobStage }}</span>
        <div class="bar"><i id="topjobBar" :style="{ width: jobProgress + '%' }"></i></div>
      </div>
    </header>

    <div id="shell" class="flex-1 flex overflow-hidden">
      <!-- Left sidebar -->
      <aside id="left" aria-label="Library" class="w-76 bg-panel border-r border-line flex flex-col min-w-0">
        <div id="tabs" role="tablist" class="flex border-b border-line flex-shrink-0">
          <button v-for="[k, n] of tabs" :key="k" role="tab" :aria-selected="S.tab === k"
            class="flex-1 py-2.5 text-sm font-medium border-b-2 border-transparent transition-colors"
            :class="{ 'on': S.tab === k, 'text-ink': S.tab === k, 'text-mute': S.tab !== k }"
            @click="S.tab = k">{{ n }}</button>
        </div>
        <div id="tabBody" class="flex-1 overflow-y-auto p-3">
          <component :is="currentTabComponent" />
        </div>
      </aside>

      <!-- Center: program monitor -->
      <section id="center" aria-label="Monitor" class="flex flex-col min-w-0 bg-dark-0 text-dktx">
        <div id="viewbar" class="flex items-center gap-2 px-2 py-1.5 bg-dark-1 border-b border-dark-3 flex-shrink-0">
          <div class="seg flex" role="group" aria-label="Preview type">
            <button id="vLive" class="ghost sm px-3" :class="{ 'on': S.view === 'live' }" @click="S.view = 'live'">Live preview</button>
            <button id="vRend" class="ghost sm px-3" :class="{ 'on': S.view === 'rendered' }" :disabled="!latestRender" @click="S.view = 'rendered'">Rendered preview</button>
          </div>
          <span id="viewNote" class="small muted ml-2">{{ viewNote }}</span>
        </div>
        <div id="stageWrap" class="flex-1 flex items-center justify-center bg-black p-2">
          <div id="stage" class="relative w-full h-full aspect-video bg-black overflow-hidden" :class="{ wide: aspect > 1.2 }">
            <video id="vA" class="on absolute inset-0 w-full h-full object-cover" playsinline preload="auto"></video>
            <video id="vB" class="absolute inset-0 w-full h-full object-cover" playsinline preload="auto"></video>
            <video id="vR" class="absolute inset-0 w-full h-full object-cover" playsinline preload="auto"></video>
            <div id="capLayer" class="cap absolute inset-0 z-10" aria-hidden="true"></div>
            <div id="ovLayer" class="absolute inset-0 z-10" aria-hidden="true"></div>
            <div id="stageEmpty" class="absolute inset-0 flex flex-col items-center justify-center text-mute">
              <span class="text-lg font-medium">The timeline is empty</span>
              <span class="small mt-2">Add footage on the Media tab, then generate a first draft on the Story tab.</span>
            </div>
          </div>
        </div>
        <div id="transport" class="flex items-center gap-2 px-2 py-1.5 bg-dark-1 flex-shrink-0">
          <button id="tStart" class="ghost sm px-2" title="Go to start (Home)" @click="Player.seek(0)">|&lt;</button>
          <button id="tBack" class="ghost sm px-2" title="Back one frame" @click="Player.seek(Player.t - 1000 / 30)">&lt;</button>
          <button id="tPlay" class="play px-4" title="Play / pause (Space)" aria-label="Play" @click="Player.toggle()">{{ Player.playing ? 'Pause' : 'Play' }}</button>
          <button id="tFwd" class="ghost sm px-2" title="Forward one frame" @click="Player.seek(Player.t + 1000 / 30)">&gt;</button>
          <button id="tEnd" class="ghost sm px-2" title="Go to end" @click="Player.seek(Player.total)">&gt;|</button>
          <span class="tc mono text-xs"><b id="tcNow" class="text-ink">{{ formatTime(Player.t) }}</b> / <span id="tcTotal">{{ formatTime(Player.total) }}</span></span>
        </div>
      </section>

      <!-- Right sidebar -->
      <aside id="right" aria-label="Inspector and agents" class="w-96 bg-panel border-l border-line flex flex-col min-w-0">
        <div id="rtabs" role="tablist" class="flex border-b border-line flex-shrink-0">
          <button v-for="[k, n] of rightTabs" :key="k" role="tab" :aria-selected="S.inspectorTab === k"
            class="flex-1 py-2 text-sm font-medium border-b-2 border-transparent transition-colors"
            :class="{ 'on': S.inspectorTab === k, 'text-ink': S.inspectorTab === k, 'text-mute': S.inspectorTab !== k }"
            @click="S.inspectorTab = k">{{ n }}</button>
        </div>
        <div id="inspBody" class="flex-1 overflow-y-auto p-3" v-show="S.inspectorTab === 'inspector'">
          <component :is="currentInspector" />
        </div>
        <div id="directBody" class="flex-1 overflow-y-auto p-3" v-show="S.inspectorTab === 'direct'" hidden>
          <direct-tab />
        </div>
        <div id="queueBody" class="flex-1 overflow-y-auto p-3" v-show="S.inspectorTab === 'queue'" hidden>
          <queue-tab />
        </div>
      </aside>

      <!-- Timeline -->
      <div id="splitter" class="h-px bg-dark-3 cursor-row-resize hover:bg-red-500" @mousedown="initSplitter"></div>
      <section id="timeline" aria-label="Timeline" class="flex flex-col min-w-0 bg-dark-1 text-dktx">
        <TimelineCanvas />
      </section>
    </div>

    <div id="dragTip"></div>
    <div id="toast" role="status" aria-live="polite" class="fixed top-16 left-1/2 -translate-x-1/2 px-4 py-2 rounded bg-ink text-white text-sm z-50 hidden"></div>
  </div>
</template>

<script setup>
import { computed, onMounted } from 'vue';
import { useStore } from '../store';
import { Player } from '../player';
import { bus } from '../bus';
import MediaPanel from '../components/MediaPanel.vue';
import StoryPanel from '../components/StoryPanel.vue';
import SoundsPanel from '../components/SoundsPanel.vue';
import TranscriptPanel from '../components/TranscriptPanel.vue';
import AssistantPanel from './AssistantView.vue';
import InspectorClip from '../components/InspectorClip.vue';
import InspectorSound from '../components/InspectorSound.vue';
import InspectorOverlay from '../components/InspectorOverlay.vue';
import InspectorCaptions from '../components/InspectorCaptions.vue';
import InspectorProject from '../components/InspectorProject.vue';
import TimelineCanvas from '../components/TimelineCanvas.vue';
import DirectView from './DirectView.vue';
import QueueView from './QueueView.vue';

const store = useStore();
const S = store;

const panels = {
  media: MediaPanel,
  transcript: TranscriptPanel,
  story: StoryPanel,
  sounds: SoundsPanel,
  ai: AssistantPanel,
};
const inspectors = {
  clip: InspectorClip,
  sound: InspectorSound,
  overlay: InspectorOverlay,
  captions: InspectorCaptions,
  project: InspectorProject,
};

const currentTabComponent = computed(() => panels[S.tab] || MediaPanel);
const currentInspector = computed(() => {
  const sel = S.sel;
  if (!sel) return InspectorProject;
  switch (sel.type) {
    case 'clip': return InspectorClip;
    case 'sound': return InspectorSound;
    case 'overlay': return InspectorOverlay;
    case 'captions': return InspectorCaptions;
    default: return InspectorProject;
  }
});

const rightTabs = [
  ['inspector', 'Inspector'],
  ['direct', 'Direct & QA'],
  ['queue', 'Queue & agents'],
];

// Expose globals
window.Player = Player;
window.store = store;
window.bus = bus;

// Computed
const latestRender = computed(() => {
  const renders = S.project?.renders || [];
  return renders.find((r) => r.kind === 'preview') || null;
});

const renderUrl = computed(() => {
  const r = latestRender.value;
  return r ? `/media/${S.pid}/${r.path}` : '';
});

const jobActive = computed(() => !!S.job && ['render', 'analyze', 'generate', 'revise'].includes(S.job.kind));
const jobStage = computed(() => S.job ? `${S.job.kind}: ${S.job.stage || 'queued'}` : '');
const jobProgress = computed(() => S.job ? Math.round((S.job.progress || 0) * 100) : 0);

const aspect = computed(() => S.project?.profile?.width / S.project?.profile?.height || 9 / 16);

const viewNote = computed(() => {
  const p = S.pd?.plan || null;
  const r = latestRender.value;
  if (S.view === 'live') return 'Instant, approximate: no transitions, voice effects or blurred backdrop.';
  if (!r) return '';
  if (p && r.plan_revision !== p.revision) return 'Out of date - render the preview again to see your latest changes.';
  return 'Exact render (same engine as the final file).';
});

const savedStatus = computed(() => {
  const ent = S.pd?.history?.entries?.[S.pd?.history?.cursor];
  if (ent) return `All changes saved ${new Date(ent.ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
  if (S.project) return 'Saved automatically';
  return '';
});

// Actions
function goHome() {
  if (window.router) window.router.push('/');
}

function openRename() {
  const name = prompt('Project name', S.project?.name || '');
  if (name && name.trim()) toast('Rename coming soon', true);
}

async function startRender(kind) {
  if (!S.pid) return;
  try {
    const r = await apiRender(S.pid, { kind });
    pollJob(r.job);
  } catch (e) {
    toast(e.message, true);
  }
}

async function pollJob(id) {
  S.job = { id, status: 'queued', progress: 0, stage: '', message: '' };
  const tick = async () => {
    try {
      const j = await apiGetJob(id);
      S.job = j;
      if (['completed', 'failed', 'interrupted'].includes(j.status)) {
        S.job = null;
        if (j.status !== 'done') toast(j.message || 'Job stopped', true);
        else if (j.kind === 'render') {
          const q = j.result?.qc;
          const kindR = j.result?.render?.kind;
          if (kindR === 'preview') { Player.setView('rendered'); }
          toast(`${kindR === 'final' ? 'Final file ready' : 'Preview ready'} - quality check: ${(q?.status || '').replace(/_/g, ' ')}`);
        }
        return;
      }
      setTimeout(tick, 800);
    } catch (e) {
      S.job = null;
      toast(e.message, true);
    }
  };
  tick();
}

function setZoom(v) {
  S.pps = Math.max(6, Math.min(260, v));
}

function fitZoom() {
  const sc = $('tlScroll');
  const tot = Player.total || 1;
  setZoom(((sc.clientWidth - 98 - 40) * 1000) / (tot + 1500));
  sc.scrollLeft = 0;
}

function initSplitter() {
  const sp = $('splitter');
  try { const v = localStorage.getItem('cc_tlh'); if (v) document.documentElement.style.setProperty('--tlh', v + 'px'); } catch {}
  sp.addEventListener('pointerdown', (e) => {
    const y0 = e.clientY, h0 = $('timeline').getBoundingClientRect().height;
    drag(e, (ev) => { const h = clamp(h0 - (ev.clientY - y0), 190, window.innerHeight * 0.7); document.documentElement.style.setProperty('--tlh', h + 'px'); }, () => { try { localStorage.setItem('cc_tlh', Math.round($('timeline').getBoundingClientRect().height)); } catch {} });
  });
}

function initKeys() {
  window.addEventListener('keydown', (e) => {
    const t = e.target, typing = ['TEXTAREA', 'SELECT'].includes(t.tagName) || (t.tagName === 'INPUT' && !['range', 'checkbox'].includes(t.type));
    if (typing || $('dlg').open) return;
    const k = e.key.toLowerCase(), ctrl = e.ctrlKey || e.metaKey;
    const run = (f) => { e.preventDefault(); guard(f)(); };
    if (k === ' ') run(() => Player.toggle());
    else if (ctrl && k === 'z' && !e.shiftKey) run(() => store.undo());
    else if (ctrl && (k === 'y' || (k === 'z' && e.shiftKey))) run(() => store.redo());
    else if (ctrl && k === 'd') run(() => Cmd.duplicate());
    else if (k === 's' && !ctrl) run(() => Cmd.split());
    else if (k === 'm' && !ctrl) run(() => Cmd.toggleMute());
    else if (k === 'delete' || k === 'backspace') run(() => Cmd.remove());
    else if (k === 'arrowleft') run(() => Player.seek(Player.t - (e.shiftKey ? 1000 : 1000 / (plan()?.profile.fps || 30))));
    else if (k === 'arrowright') run(() => Player.seek(Player.t + (e.shiftKey ? 1000 : 1000 / (plan()?.profile.fps || 30))));
    else if (k === 'home') run(() => Player.seek(0));
    else if (k === 'end') run(() => Player.seek(Player.total));
    else if (k === '=' || k === '+') run(() => setZoom(S.pps * 1.25));
    else if (k === '-') run(() => setZoom(S.pps / 1.25));
    else if (k === 'escape') run(() => select(null));
  });
}

onMounted(() => {
  initSplitter();
  initKeys();
  updateToolbar();
  document.querySelectorAll('#rtabs button').forEach((b) => (b.onclick = () => { S.inspectorTab = b.dataset.rt; }));
});

onUnmounted(() => {
  window.removeEventListener('keydown', initKeys);
});

function renderTop() {
  S.project;
}

function renderTransport() {
  // Player handles its own transport UI
}

function updateToolbar() {
  const s = S.sel, p = plan();
  $('bSplit').disabled = !p?.clips.length;
  $('bDup').disabled = s?.type !== 'clip';
  $('bMute').disabled = !(s?.type === 'clip' || s?.type === 'sound');
  $('bDel').disabled = !s || s.type === 'captions';
}

// Timeline functions
const TL = { LABEL: 98, H: { ruler: 28, conf: 24, titles: 28, video: 60, dialog: 46, caps: 26, lane: 30 }, lanes: 1 };
const xOf = (ms) => (ms * S.pps) / 1000;
const msOf = (px) => (px * 1000) / S.pps;

function plan() { return S.pd?.plan || null; }
function assetMap() { return Object.fromEntries((S.project?.assets || []).map((a) => [a.asset_id, a])); }
function clipLen(c) { return Math.max(1, Math.round((c.src_out_ms - c.src_in_ms) / c.speed)); }
function layoutPlan(p) {
  const out = []; let cursor = 0, prevLen = 0;
  (p?.clips || []).forEach((c, i) => {
    const len = clipLen(c);
    let ov = 0;
    if (i > 0 && c.transition_in.kind !== 'cut' && c.transition_in.duration_ms > 0) ov = Math.max(0, Math.min(c.transition_in.duration_ms, Math.floor(Math.min(prevLen, len) / 2)));
    const start = Math.max(0, cursor - ov);
    out.push({ clip: c, i, start, end: start + len, ov });
    cursor = start + len; prevLen = len;
  });
  return out;
}
function placedAt(placed, t) { for (let i = placed.length - 1; i >= 0; i--) if (t >= placed[i].start) return placed[i]; return placed[0]; }
const tlToSrc = (it, t) => it.clip.src_in_ms + (t - it.start) * it.clip.speed;

window.TL = TL;
window.xOf = xOf;
window.msOf = msOf;
window.tlPlaced = [];
window.layoutPlan = layoutPlan;
window.placePlayhead = () => {
  const ph = $('playhead'); if (!ph) return;
  ph.style.left = `${TL.LABEL + xOf(Player.t)}px`;
};
window.drawWaves = () => {
  document.querySelectorAll('#tlInner canvas[data-aid]').forEach((cv) => {
    const aid = cv.dataset.aid;
    const w = S.wave[aid];
    const par = cv.parentElement;
    const W = Math.max(2, Math.min(16000, Math.round(par.clientWidth)));
    const H = Math.max(8, par.clientHeight);
    cv.width = W; cv.height = H;
    if (w === undefined) { store.getWaveform(aid); return; }
    if (!w) return;
    const g = cv.getContext('2d');
    const pk = w.peaks;
    const spp = w.step_ms;
    const sIn = +cv.dataset.in, sOut = +cv.dataset.out;
    const span = (sOut - sIn), dur = pk.length * spp;
    const cl = par.classList.contains('dlg'), clipId = par.dataset.id;
    const speed = cl ? (plan()?.clips.find((c) => c.id === clipId)?.speed || 1) : 1;
    g.fillStyle = par.classList.contains('snd') ? 'rgba(255,255,255,.5)' : 'rgba(210,232,220,.9)';
    for (let x = 0; x < W; x++) {
      let a = sIn + (x / W) * span, b = sIn + ((x + 1) / W) * span;
      const i0 = Math.floor(a / spp), i1 = Math.max(i0, Math.floor(b / spp));
      let m = 0;
      for (let i = i0; i <= i1 && i < pk.length; i++) if (pk[i] > m) m = pk[i];
      const h = Math.max(1, (m / 255) * (H - 6));
      g.fillRect(x, (H - h) / 2, 1, h);
    }
  });
  bus.on('wave', drawWaves);
};

function renderTimeline() {
  const root = $('tlInner');
  const p = plan();
  if (!p || !p.clips.length) {
    root.style.width = 'auto';
    root.innerHTML = `<div class="tl-empty"><b>${p ? 'The timeline is empty' : 'No edit yet'}</b><span>${S.project?.assets?.some((a) => a.role === 'footage') ? 'Analyse your footage, then generate a first draft on the Story tab - or drag a moment here.' : 'Add footage on the Media tab to begin.'}</span></div>`;
    return;
  }
  tlPlaced = layoutPlan(p);
  const total = tlPlaced[tlPlaced.length - 1].end;
  const W = Math.max($('tlScroll').clientWidth - TL.LABEL - 12, xOf(total + 2500));
  const A = assetMap();

  const step = [0.5, 1, 2, 5, 10, 15, 30, 60, 120].find((s) => xOf(s * 1000) >= 74) || 120;
  let ticks = '';
  for (let s = 0; s * 1000 <= total + 2500; s += step) ticks += `<i class="tick" style="left:${xOf(s * 1000)}px"><b>${fmtT(s * 1000, 0)}</b></i>`;

  const laneEnd = [];
  const sounds = [...p.sounds].sort((a, b) => a.start_ms - b.start_ms).map((s) => {
    let l = laneEnd.findIndex((e) => e <= s.start_ms + 1);
    if (l < 0) { l = laneEnd.length; laneEnd.push(0); }
    laneEnd[l] = s.start_ms + s.duration_ms;
    return { s, l };
  });
  TL.lanes = Math.max(1, laneEnd.length);

  const keys = new Set();
  const NAME = { titles: 'titles', video: 'video', dialogue: 'dialog', captions: 'caps', music: 'bed', sfx: 'sfx' };
  for (const l of p.locks || []) {
    if (l.scope.kind === 'whole') Object.values(NAME).forEach((n) => keys.add(n));
    else if (l.scope.kind === 'track') keys.add(NAME[l.scope.track]);
  }

  const row = (cls, label, h, content, extra = '') => `<div class="track ${cls}" style="height:${h}px" ${extra}><div class="tlabel">${label}${keys.has(cls) ? ` <span class="lk" title="Locked: agents cannot change this track">locked</span>` : ''}</div><div class="lane" style="width:${W}px" data-lane="${cls}">${content}</div></div>`;
  const sel = (type, id) => (S.sel && S.sel.type === type && S.sel.id === id ? 'sel' : '');

  const video = tlPlaced.map((it) => {
    const c = it.clip;
    const prov = c.provenance;
    const provBadge = prov && prov.actor === 'ai' ? `<span class="prov ai" title="AI: ${prov.agent || 'agent'}${prov.rationale ? ': ' + prov.rationale : ''}">${prov.agent ? prov.agent.slice(0, 3) : 'AI'}</span>` : prov && prov.user_touched ? `<span class="prov user" title="Human edit">user</span>` : '';
    return `<div class="it clip r-${c.role} ${sel('clip', c.id)} ${c.locked ? 'locked' : ''}" data-type="clip" data-id="${c.id}" style="left:${xOf(it.start)}px;width:${xOf(it.end - it.start)}px">
      <i class="edge l" data-side="l"></i><i class="edge r" data-side="r"></i>
      <span class="n">${it.i + 1} <em>${esc(c.role)}</em>${c.speed !== 1 ? ` <em>${c.speed}x</em>` : ""}${it.ov ? `<span class="trn">${esc(c.transition_in.kind)}</span>` : ""}${provBadge}<span class="tx">${esc(clipText(c))}</span></div>`;
  }).join('');

  const dlg = tlPlaced.map((it) => {
    const c = it.clip;
    const a = A[c.asset_id];
    const prov = c.provenance;
    const provBadge = prov && prov.actor === 'ai' ? `<span class="prov ai" title="AI: ${prov.agent || 'agent'}${prov.rationale ? ': ' + prov.rationale : ''}">${prov.agent ? prov.agent.slice(0, 3) : 'AI'}</span>` : prov && prov.user_touched ? `<span class="prov user" title="Human edit">user</span>` : '';
    return `<div class="it dlg ${c.muted ? 'muted' : ''} ${sel('clip', c.id)}" data-type="clip" data-id="${c.id}" style="left:${xOf(it.start)}px;width:${xOf(it.end - it.start)}px"><canvas data-aid="${c.asset_id}" data-in="${c.src_in_ms}" data-out="${c.src_out_ms}"></canvas>
      ${c.fx !== 'none' ? `<span class="fxb">${esc(c.fx.replace('_', ' '))}</span>` : ''}${c.muted ? `<span class="fxb">muted</span>` : ''}${a?.has_audio ? '' : `<span class="fxb">no audio</span>`}${provBadge}</div>`;
  }).join('');

  const caps = Player.groups.map((g) => `<div class="it cp ${sel('captions', 'cap')}" data-type="captions" data-id="cap" style="left:${xOf(g.s)}px;width:${Math.max(6, xOf(g.e - g.s) - 2)}px" title="${esc(g.words.map((w) => w.text).join(' '))}">${esc(g.words.map((w) => w.text).join(' '))}</div>`).join('');

  const titles = p.overlays.map((o) => `<div class="it ov ${sel('overlay', o.id)}" data-type="overlay" data-id="${o.id}" style="left:${xOf(o.start_ms)}px;width:${xOf(o.end_ms - o.start_ms)}px"><i class="edge l" data-side="l"></i><i class="edge r" data-side="r"></i><span class="tx">${esc(o.text)}</span></div>`).join('');

  const A_ = A[p.audio.music_asset_id];
  const bed = A_ ? `<div class="it snd bed ${sel('bed', 'bed')}" data-type="bed" data-id="bed" style="left:0;width:${xOf(total)}px"><canvas data-aid="${A_.asset_id}" data-in="0" data-out="${total}" data-loop="1"></canvas><span class="tx">${esc(A_.original_filename)}  ${p.audio.music_gain_db} dB${p.audio.ducking ? '  ducked' : ''}</span></div>` : `<div class="hint">Drop a music file here or pick one on the Sounds tab</div>`;

  const sndHtml = sounds.map(({ s, l }) => {
    const a = A[s.asset_id];
    return `<div class="it snd ${s.kind} ${s.muted ? 'muted' : ''} ${sel('sound', s.id)}" data-type="sound" data-id="${s.id}" style="left:${xOf(s.start_ms)}px;width:${Math.max(18, xOf(s.duration_ms))}px;top:${l * TL.H.lane + 2}px;height:${TL.H.lane - 4}px">
      <i class="edge l" data-side="l"></i><i class="edge r" data-side="r"></i><canvas data-aid="${s.asset_id}" data-in="${s.src_in_ms}" data-out="${s.src_in_ms + s.duration_ms}"></canvas><span class="tx">${esc((a?.original_filename || '').replace(/^sfx_|\.wav$/g, ''))}</span></div>`;
  }).join('');

  root.style.width = `${W + TL.LABEL}px`;
  root.innerHTML =
    row('ruler', '', TL.H.ruler, ticks) +
    row('conf', 'Confidence', TL.H.conf, '') +
    row('titles', 'Titles', TL.H.titles, titles) +
    row('video', 'Video', TL.H.video, video) +
    row('dialog', 'Dialogue', TL.H.dialog, dlg) +
    row('caps', 'Captions', TL.H.caps, caps) +
    row('bed', 'Music', TL.H.lane + 6, bed) +
    row('sfx', 'Sounds', TL.H.lane * TL.lanes + 4, sndHtml) +
    `<div id="playhead"></div><div id="dropline"></div>`;
  placePlayhead();
  drawWaves();
  S.fitW = W;
}

function clipText(c) {
  const t = S.analysis?.transcripts?.[c.asset_id];
  if (!t) return '';
  return t.words.filter((w) => { const m = (w.start_ms + w.end_ms) / 2; return m >= c.src_in_ms && m < c.src_out_ms; }).slice(0, 14).map((w) => w.text).join(' ');
}

function placePlayhead() {
  const ph = $('playhead'); if (!ph) return;
  ph.style.left = `${TL.LABEL + xOf(Player.t)}px`;
}

window.xOf = xOf;
window.msOf = msOf;
window.tlPlaced = tlPlaced;
window.layoutPlan = layoutPlan;
window.placePlayhead = placePlayhead;
window.drawWaves = drawWaves;
window.bus = bus;
window.Player = Player;
window.plan = plan;
window.assetMap = assetMap;
window.clipLen = clipLen;
window.bus = bus;

initSplitter();
initKeys();
updateToolbar();

// Import commands
import { Cmd } from './commands';
window.Cmd = Cmd;

// Import timeline ops
import { startMoveClip, startMoveTimed, startTrimClip, startSeek, select, snapMs, timeAtPointer, ensureSfx } from './timeline-ops';
window.Cmd = Cmd;
window.startMoveClip = startMoveClip;
window.startMoveTimed = startMoveTimed;
window.startTrimClip = startTrimClip;
window.startSeek = startSeek;
window.select = select;
window.snapMs = snapMs;
window.timeAtPointer = timeAtPointer;
window.ensureSfx = ensureSfx;

// Timeline interaction init
const root = document.getElementById('tlInner');
if (root) {
  root.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    const it = e.target.closest('.it');
    const edge = e.target.closest('.edge');
    const lab = e.target.closest('.tlabel');
    if (lab) {
      const tr = lab.parentElement;
      if (tr.classList.contains('caps')) select({ type: 'captions', id: 'cap' });
      else if (tr.classList.contains('bed')) select({ type: 'bed', id: 'bed' });
      else select(null);
      return;
    }
    if (e.target.closest('.ruler') || e.target.closest('#playhead')) { startSeek(e); return; }
    if (!it) { select(null); startSeek(e); return; }
    e.preventDefault();
    const type = it.dataset.type;
    const id = it.dataset.id;
    if (type === 'clip') {
      select({ type, id });
      if (it.classList.contains('dlg')) { Player.seek(clamp(timeAtPointer(e), 0, Player.total)); return; }
      edge ? startTrimClip(it, id, edge.dataset.side, e) : startMoveClip(it, id, e);
    } else if (type === 'sound' || type === 'overlay') startMoveTimed(it, type, id, edge ? edge.dataset.side : null, e);
    else { select({ type, id }); Player.seek(clamp(timeAtPointer(e), 0, Player.total)); }
  });
  root.addEventListener('dblclick', (e) => {
    const it = e.target.closest('.it[data-type="overlay"]');
    if (it) { const o = plan().overlays.find((x) => x.id === it.dataset.id); const t = prompt('Title text', o.text); if (t) op('update_overlay', { overlay_id: o.id, text: t }); }
  });
  root.addEventListener('dragover', (e) => {
    if ([...e.dataTransfer.types].includes('text/cc')) { e.preventDefault(); const l = $('dropline'); l.style.display = 'block'; l.style.left = `${TL.LABEL + xOf(Math.max(0, timeAtPointer(e)))}px`; });
  });
  root.addEventListener('dragleave', (e) => { if (!root.contains(e.relatedTarget)) $('dropline').style.display = 'none'; });
  root.addEventListener('drop', guard(async (e) => {
    $('dropline').style.display = 'none';
    const raw = e.dataTransfer.getData('text/cc'); if (!raw) return;
    e.preventDefault();
    const d = JSON.parse(raw), t = Math.max(0, Math.round(snapMs(timeAtPointer(e))));
    if (d.kind === 'sfx') { const a = await ensureSfx(d.name); await op('add_sound', { asset_id: a.asset_id, start_ms: t }); }
    else if (d.kind === 'asset') await op('add_sound', { asset_id: d.id, start_ms: t });
    else if (d.kind === 'moment') {
      const c = S.analysis.candidates.find((x) => x.candidate_id === d.id);
      await op('add_clip', { clip_id: c.id, asset_id: c.asset_id, src_in_ms: c.source_start_ms, src_out_ms: c.source_end_ms });
    }
  }));
  sc.addEventListener('wheel', (e) => {
    if (!e.ctrlKey) return;
    e.preventDefault();
    const t = timeAtPointer(e), off = e.clientX - sc.getBoundingClientRect().left;
    setZoom(S.pps * (e.deltaY < 0 ? 1.15 : 1 / 1.15));
    sc.scrollLeft = TL.LABEL + xOf(t) - off;
  }, { passive: false });
  new ResizeObserver(() => drawWaves()).observe(sc);
  bus.on('plan', renderTimeline);
}

async function startMoveClip(el, id, e) {
  const i = tlPlaced.findIndex((it) => it.clip.id === id);
  const it0 = tlPlaced[i];
  const x0 = e.clientX;
  let moved = false;
  let slot = i;
  const others = tlPlaced.filter((it) => it.i !== i);
  const twins = [...document.querySelectorAll(`#tlInner .it[data-type="clip"][data-id="${id}"]`)];
  const line = $('dropline');
  drag(e, (ev) => {
    const dx = ev.clientX - x0;
    if (!moved && Math.abs(dx) < 5) return;
    moved = true;
    twins.forEach((t) => { t.classList.add('lift'); t.style.transform = `translateX(${dx}px)`; });
    const center = xOf((it0.start + it0.end) / 2) + dx;
    slot = others.filter((o) => xOf((o.start + o.end) / 2) < center).length;
    const bx = slot === 0 ? 0 : xOf(others[slot - 1].end);
    line.style.display = 'block';
    line.style.left = `${TL.LABEL + bx}px`;
    tip(`move to position ${slot + 1}`, ev);
  }, async (ev) => {
    line.style.display = 'none';
    twins.forEach((t) => { t.classList.remove('lift'); t.style.transform = ''; });
    if (!moved) { select({ type: 'clip', id }); Player.seek(clamp(timeAtPointer(ev), 0, Player.total)); return; }
    if (slot !== i) await op('move_clip', { clip_id: id, to_index: slot }).catch(() => {});
  });
}

async function startMoveTimed(el, type, id, side, e) {
  const p = plan(), isS = type === 'sound';
  const o = isS ? p.sounds.find((x) => x.id === id) : p.overlays.find((x) => x.id === id);
  const st0 = o.start_ms, du0 = isS ? o.duration_ms : o.end_ms - o.start_ms, in0 = isS ? o.src_in_ms : 0;
  const a = isS ? assetMap()[o.asset_id] : null;
  const x0 = e.clientX; let st = st0, du = du0, si = in0, moved = false;
  select({ type, id });
  drag(e, (ev) => {
    const d = msOf(ev.clientX - x0);
    if (!moved && Math.abs(ev.clientX - x0) < 4) return;
    moved = true;
    if (!side) {
      st = Math.max(0, Math.round(st0 + d));
      const sn = snapMs(st, id), sn2 = snapMs(st + du, id) - du;
      st = Math.abs(sn - st) <= Math.abs(sn2 - st) && sn !== st ? sn : sn2 !== st ? sn2 : st;
      st = Math.max(0, Math.round(st));
    } else if (side === 'r') {
      let end = snapMs(st0 + du0 + d, id);
      du = Math.max(100, Math.round(end - st0));
      if (isS && !o.loop && a) du = Math.min(du, a.duration_ms - in0);
    } else {
      let ns = clamp(snapMs(st0 + d, id), 0, st0 + du0 - 100);
      if (isS && ns - st0 + in0 < 0) ns = st0 - in0;
      st = Math.round(ns); du = Math.round(st0 + du0 - st); si = Math.max(0, Math.round(in0 + (st - st0)));
    }
    el.style.left = `${xOf(st)}px`;
    el.style.width = `${Math.max(18, xOf(du))}px`;
    tip(`${fmtT(st)}  to  ${fmtT(st + du)}`, ev);
  }, async () => {
    if (!moved) { Player.seek(clamp(timeAtPointer(e), 0, Player.total)); return; }
    if (st === st0 && du === du0) return renderTimeline();
    if (isS) await op('update_sound', { sound_id: id, start_ms: st, duration_ms: du, src_in_ms: si }).catch(() => {});
    else await op('update_overlay', { overlay_id: id, start_ms: st, end_ms: st + du }).catch(() => {});
  });
}

async function ensureSfx(name) {
  const a = await apiUploadSfx(S.pid, name);
  if (!S.project.assets.find((x) => x.asset_id === a.asset_id)) S.project.assets.push(a);
  return a;
}
</script>
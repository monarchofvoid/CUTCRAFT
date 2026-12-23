<template>
  <div class="editor-shell h-full flex flex-col">
    <!-- Top bar -->
    <header class="glass-bar h-11 flex flex-nowrap items-center gap-3 px-3 border-b border-line flex-shrink-0 z-10 overflow-hidden">
      <button class="brandbtn flex items-center gap-2 flex-shrink-0 text-ink" @click="goHome" title="All projects">
        <span class="mark" aria-hidden="true"></span>
        <h1 class="text-base font-serif font-bold tracking-wider whitespace-nowrap leading-none">CUTCRAFT</h1>
      </button>
      <div class="proj flex items-center gap-2 min-w-0">
        <button class="ghost sm flex-shrink-0" title="Projects" @click="goHome">Projects</button>
        <span class="crumb text-mute text-sm">/</span>
        <button id="projName" class="pname-btn text-sm font-medium truncate text-ink" :disabled="!S.project" @click="openRename">
          {{ S.project?.name || 'No project open' }}
        </button>
        <span id="saved" class="small muted whitespace-nowrap hidden xl:block" aria-live="polite">{{ savedStatus }}</span>
      </div>
      <div class="grow"></div>
      <div id="sys" class="sys text-xs hidden lg:flex items-center gap-1 flex-shrink-0">
        <template v-if="S.system">
          <span class="chip" :class="S.system.ffmpeg ? 'ok' : 'warn'" :title="S.system.ffmpeg || 'FFmpeg not found'">
            {{ S.system.ffmpeg ? 'FFmpeg' : 'FFmpeg missing' }}
          </span>
          <span class="chip">{{ S.system.runtime }} / {{ S.system.gpu ? S.system.gpu[0] : 'CPU' }}</span>
          <span class="chip" :class="S.system.asr ? 'ok' : 'warn'">{{ S.system.asr || 'no speech model' }}</span>
          <span class="chip" :class="S.system.llm ? 'ok' : 'warn'">{{ S.system.llm || 'rule planner' }}</span>
        </template>
      </div>
      <button id="rPrev" class="ghost sm whitespace-nowrap flex-shrink-0" :disabled="!S.project || S.isBusy" @click="startRender('preview')">Render preview</button>
      <button id="rFinal" class="mark sm whitespace-nowrap flex-shrink-0" :disabled="!S.project || S.isBusy" @click="startRender('final')">Export final MP4</button>
      <a v-if="renderUrl" id="dl" class="ghostbtn" :href="renderUrl" download>Download MP4</a>
      <div id="topjob" class="topjob" :hidden="!jobActive">
        <span id="topjobTxt">{{ jobStage }}</span>
        <div class="bar"><i id="topjobBar" :style="{ width: jobProgress + '%' }"></i></div>
      </div>
    </header>

    <div id="shell" class="flex-1 flex flex-col min-h-0 overflow-hidden">
     <div class="flex flex-1 min-h-0 overflow-hidden">
      <!-- Left sidebar -->
      <aside id="left" aria-label="Library" class="glass w-[300px] flex-shrink-0 border-r border-line flex flex-col min-w-0">
        <div id="tabs" role="tablist" class="flex border-b border-line flex-shrink-0">
          <button v-for="[k, n] of tabs" :key="k" role="tab" :aria-selected="S.tab === k"
            class="flex-1 py-2.5 px-1 text-xs font-medium border-b-2 border-transparent transition-colors whitespace-nowrap"
            :class="{ 'on': S.tab === k, 'text-ink': S.tab === k, 'text-mute': S.tab !== k }"
            @click="S.tab = k">{{ n }}</button>
        </div>
        <div id="tabBody" class="flex-1 overflow-y-auto p-3">
          <component :is="currentTabComponent" />
        </div>
      </aside>

      <!-- Center: program monitor -->
      <section id="center" aria-label="Monitor" class="flex-1 flex flex-col min-w-0 bg-dark-0 text-dktx">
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
            <div v-if="!S.pd?.plan?.clips?.length" id="stageEmpty" class="absolute inset-0 flex flex-col items-center justify-center text-mute">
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
      <aside id="right" aria-label="Inspector and agents" class="glass w-[340px] flex-shrink-0 border-l border-line flex flex-col min-w-0">
        <div id="rtabs" role="tablist" class="flex border-b border-line flex-shrink-0 overflow-x-auto">
          <button v-for="[k, n] of rightTabs" :key="k" role="tab" :aria-selected="S.ui.inspectorTab === k"
            class="flex-1 py-2 px-1 text-xs font-medium border-b-2 border-transparent transition-colors whitespace-nowrap"
            :class="{ 'on': S.ui.inspectorTab === k, 'text-ink': S.ui.inspectorTab === k, 'text-mute': S.ui.inspectorTab !== k }"
            @click="S.ui.inspectorTab = k">{{ n }}</button>
        </div>
        <div id="inspBody" class="flex-1 overflow-y-auto p-3" v-show="S.ui.inspectorTab === 'inspector'">
          <component :is="currentInspector" />
        </div>
        <div id="directBody" class="flex-1 overflow-y-auto p-3" v-show="S.ui.inspectorTab === 'direct'" hidden>
          <DirectView />
        </div>
        <div id="queueBody" class="flex-1 overflow-y-auto p-3" v-show="S.ui.inspectorTab === 'queue'" hidden>
          <QueueView />
        </div>
        <div id="treatmentBody" class="flex-1 overflow-y-auto p-3" v-show="S.ui.inspectorTab === 'treatment'" hidden>
          <TreatmentPanel />
        </div>
        <div id="versionsBody" class="flex-1 overflow-y-auto p-3" v-show="S.ui.inspectorTab === 'versions'" hidden>
          <VersionsPanel />
        </div>
      </aside>
     </div>

      <!-- Timeline -->
      <div id="splitter" class="h-1.5 bg-dark-3 cursor-row-resize hover:bg-red-500 flex-shrink-0" @mousedown="initSplitter"></div>
      <section id="timeline" aria-label="Timeline" class="flex flex-col flex-shrink-0 min-w-0 bg-dark-1 text-dktx" style="height: var(--tlh, 260px)">
        <TimelineCanvas :playing="Player.playing" />
      </section>
    </div>

    <div id="dragTip"></div>
    <div id="toast" role="status" aria-live="polite" class="fixed top-16 left-1/2 -translate-x-1/2 px-4 py-2 rounded bg-ink text-white text-sm z-50 hidden"></div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted } from 'vue';
import { useRoute } from 'vue-router';
import { useStore } from '../store';
import { apiSystem } from '../api';
import { Player } from '../player';
import { bus } from '../bus';
import { fmtT as formatTime } from '../utils';
import { toast } from '../utils';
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
import TreatmentPanel from '../components/TreatmentPanel.vue';
import VersionsPanel from '../components/VersionsPanel.vue';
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
const tabs: [('media' | 'transcript' | 'story' | 'sounds' | 'ai'), string][] = [
  ['media', 'Media'],
  ['transcript', 'Transcript'],
  ['story', 'Story'],
  ['sounds', 'Sounds'],
  ['ai', 'Assistant'],
];
const inspectors = {
  clip: InspectorClip,
  sound: InspectorSound,
  overlay: InspectorOverlay,
  captions: InspectorCaptions,
  project: InspectorProject,
  treatment: TreatmentPanel,
  versions: VersionsPanel,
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

const rightTabs: [('inspector' | 'direct' | 'queue' | 'treatment' | 'versions'), string][] = [
  ['inspector', 'Inspector'],
  ['direct', 'Direct & QA'],
  ['queue', 'Queue'],
  ['treatment', 'Treatment'],
  ['versions', 'Versions'],
];

// Expose globals
window.Player = Player;
window.store = store;
window.bus = bus;

// Computed
const latestRender = computed(() => {
  const renders = S.project?.renders || [];
  return renders.find((r: any) => r.kind === 'preview') || null;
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
  const h = S.pd?.history;
  if (!h || !(h as any).entries) return S.project ? 'Saved automatically' : '';
  const ent = (h as any).entries[(h as any).cursor];
  if (ent) return `All changes saved ${new Date(ent.ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
  return 'Saved automatically';
});

// Actions
function goHome() {
  if (window.router) window.router.push('/');
}

function openRename() {
  const name = prompt('Project name', S.project?.name || '');
  if (name && name.trim()) toast('Rename coming soon', true);
}

async function startRender(kind: 'preview' | 'final') {
  if (!S.pid) return;
  try {
    const r = (await store.startRender(kind)) as any;
    if (!r?.job) return;
    pollJob(r.job);
  } catch (e: any) {
    toast(e.message, true);
  }
}

async function pollJob(id: string) {
  S.job = { id, status: 'queued', progress: 0, stage: '', message: '' };
  const tick = async () => {
    try {
      const j = await store.getJob(id);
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
    } catch (e: any) {
      S.job = null;
      toast(e.message, true);
    }
  };
  tick();
}

function initSplitter() {
  const sp = document.getElementById('splitter');
  if (!sp) return;
  sp.addEventListener('pointerdown', (e) => {
    const y0 = e.clientY;
    const tl = document.getElementById('timeline');
    const h0 = tl ? tl.getBoundingClientRect().height : 200;
    const onMove = (ev: PointerEvent) => {
      const h = Math.max(190, Math.min(h0 - (ev.clientY - y0), window.innerHeight * 0.7));
      document.documentElement.style.setProperty('--tlh', h + 'px');
    };
    const onUp = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      if (tl) { try { localStorage.setItem('cc_tlh', String(Math.round(tl.getBoundingClientRect().height))); } catch {} }
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
  });
}

function initKeys() {
  window.addEventListener('keydown', (e: KeyboardEvent) => {
    const target = e.target as HTMLElement;
    const typing = ['TEXTAREA', 'SELECT'].includes(target.tagName) || (target.tagName === 'INPUT' && !['range', 'checkbox'].includes((target as HTMLInputElement).type));
    if (typing) return;
    const k = e.key.toLowerCase();
    const ctrl = e.ctrlKey || e.metaKey;
    if (k === ' ') { e.preventDefault(); Player.toggle(); }
    else if (ctrl && k === 'z' && !e.shiftKey) { e.preventDefault(); store.undo(); }
    else if (ctrl && (k === 'y' || (k === 'z' && e.shiftKey))) { e.preventDefault(); store.redo(); }
    else if (k === 'escape') { e.preventDefault(); S.setSel(null); }
  });
}

const route = useRoute();

onMounted(async () => {
  initSplitter();
  initKeys();
  bus.on('open:treatment', () => { S.ui.inspectorTab = 'treatment'; });
  const pid = route?.params?.pid as string | undefined;
  if (pid && pid !== S.pid) S.pid = pid;
  if (pid) {
    try {
      await S.loadProject(pid);
    } catch (e: any) {
      toast(e?.message || 'Failed to load project', true);
    }
  }
  if (!S.system) {
    try {
      S.system = await apiSystem();
    } catch {
      // system chips stay hidden if the endpoint is unavailable
    }
  }
});

onUnmounted(() => {
  window.removeEventListener('keydown', initKeys);
});

// Format helper exposed globally
window.formatTime = formatTime;
</script>
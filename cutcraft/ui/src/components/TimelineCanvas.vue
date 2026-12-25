<template>
  <div id="tlScroll" class="flex-1 overflow-auto relative">
    <div id="tlInner" class="relative" ref="tlInner" :style="{ width: innerWidth + 'px' }">
      <div v-if="marks.length || pencilMode || draft" class="track marks" style="height: 26px">
        <div class="tlabel" :style="{ width: labelW + 'px' }">Marks</div>
        <div class="lane relative" :style="{ width: laneWidth + 'px' }">
          <div v-for="(m, i) in marks" :key="m.id" class="markbracket" :class="{ stale: !markRange(m) }" :style="{ left: xOf(markRange(m)?.s || 0) + 'px', width: Math.max(14, xOf(Math.max(0, (markRange(m)?.e || 0) - (markRange(m)?.s || 0)))) + 'px' }" :title="!markRange(m) ? m.label + ' — no longer on the timeline (the cut changed). It will be ignored; remove it to clean up.' : m.label">
            <span>{{ markRange(m) ? i + 1 : '!' }}</span>
          </div>
          <div v-if="draft" class="markbracket draft" :style="{ left: xOf(draft.s) + 'px', width: xOf(Math.max(0, draft.e - draft.s)) + 'px' }">
            <span>{{ marks.length + 1 }}</span>
          </div>
        </div>
      </div>
      <div class="track ruler" :style="{ height: TL.H.ruler + 'px' }">
        <div class="tlabel" :style="{ width: labelW + 'px' }"></div>
        <div class="lane relative" :style="{ width: laneWidth + 'px' }" @click="onRulerClick" @pointerdown="onRulerDown">
          <i v-for="t in ticks" :key="t" class="tick" :style="{ left: xOf(t) + 'px' }"><b>{{ fmtT(t, 0) }}</b></i>
        </div>
      </div>
      <div v-if="!placed.length" class="tl-empty">
        <b>The timeline is empty</b>
        <span v-if="hasFootage">Your footage is ready. Generate a first draft on the Story tab, drag a moment here, or drop footage onto the timeline.</span>
        <span v-else>Add footage on the Media tab, then generate a first draft on the Story tab.</span>
      </div>
      <template v-else>
        <div class="track video" :style="{ height: TL.H.video + 'px' }">
          <div class="tlabel" :style="{ width: labelW + 'px' }">Video</div>
          <div class="lane relative" :style="{ width: laneWidth + 'px' }">
            <div v-for="it in placed" :key="it.clip.id" class="it clip"
              :data-type="'clip'" :data-id="it.clip.id"
              tabindex="0" role="button" :aria-label="`Clip ${it.i + 1}, ${it.clip.role}${it.clip.muted ? ', muted' : ''}`"
              @keydown.enter.stop.prevent="selectItem('clip', it.clip.id)" @keydown.space.stop.prevent="selectItem('clip', it.clip.id)"
              :class="{ sel: S.sel?.type === 'clip' && S.sel?.id === it.clip.id, multi: isMulti('clip', it.clip.id), ai: it.clip.provenance?.actor === 'ai' }"
              :style="{ left: xOf(it.start) + 'px', width: xOf(it.end - it.start) + 'px' }"
              :title="it.clip.role + (it.clip.provenance?.actor === 'ai' ? ' · AI: ' + (it.clip.provenance.agent || 'agent') + (it.clip.provenance.rationale ? ' — ' + it.clip.provenance.rationale : '') : '')">
              <i class="edge l" data-side="l"></i><i class="edge r" data-side="r"></i>
              <div class="filmstrip" aria-hidden="true">
                <img v-for="(ft, fi) in tilesFor(it.clip)" :key="fi" :src="frameUrl(it.clip.asset_id, ft)" :style="{ width: tileW(it.clip) + 'px' }" loading="lazy" decoding="async" alt="">
              </div>
              <canvas class="wave" :data-aid="it.clip.asset_id" :data-in="it.clip.src_in_ms" :data-out="it.clip.src_out_ms"></canvas>
              <span class="txt">{{ it.i + 1 }} · {{ it.clip.role }}</span>
            </div>
          </div>
        </div>
        <div v-if="sounds.length" class="track sounds" :style="{ height: TL.H.lane + 'px' }">
          <div class="tlabel" :style="{ width: labelW + 'px' }">Sounds</div>
          <div class="lane relative" :style="{ width: laneWidth + 'px' }">
            <div v-for="s in sounds" :key="s.id" class="it snd"
              :data-type="'sound'" :data-id="s.id"
              tabindex="0" role="button" :aria-label="`${s.kind} sound${s.muted ? ', muted' : ''}`"
              @keydown.enter.stop.prevent="selectItem('sound', s.id)" @keydown.space.stop.prevent="selectItem('sound', s.id)"
              :class="{ sel: S.sel?.type === 'sound' && S.sel?.id === s.id, multi: isMulti('sound', s.id) }"
              :style="{ left: xOf(s.start_ms) + 'px', width: Math.max(18, xOf(s.duration_ms)) + 'px' }">
              <i class="edge l" data-side="l"></i><i class="edge r" data-side="r"></i>
              <span class="txt">{{ s.kind }}</span>
            </div>
          </div>
        </div>
        <div v-if="overlays.length" class="track titles" :style="{ height: TL.H.titles + 'px' }">
          <div class="tlabel" :style="{ width: labelW + 'px' }">Titles</div>
          <div class="lane relative" :style="{ width: laneWidth + 'px' }">
            <div v-for="o in overlays" :key="o.id" class="it ov"
              :data-type="'overlay'" :data-id="o.id"
              tabindex="0" role="button" :aria-label="`Title: ${o.text}`"
              @keydown.enter.stop.prevent="selectItem('overlay', o.id)" @keydown.space.stop.prevent="selectItem('overlay', o.id)"
              :class="{ sel: S.sel?.type === 'overlay' && S.sel?.id === o.id, multi: isMulti('overlay', o.id) }"
              :style="{ left: xOf(o.start_ms) + 'px', width: Math.max(18, xOf(o.end_ms - o.start_ms)) + 'px' }">
              <i class="edge l" data-side="l"></i><i class="edge r" data-side="r"></i>
              <span class="txt">{{ o.text }}</span>
            </div>
          </div>
        </div>
        <div v-if="captions.length" class="track caps" :style="{ height: TL.H.caps + 'px' }">
          <div class="tlabel" :style="{ width: labelW + 'px' }">Captions</div>
          <div class="lane relative" :style="{ width: laneWidth + 'px' }">
            <div v-for="(g, gi) in captions" :key="gi" class="it cp"
              data-type="captions" data-id="cap"
              :class="{ sel: S.sel?.type === 'captions' }"
              :style="{ left: xOf(g.s) + 'px', width: Math.max(6, xOf(g.e - g.s) - 2) + 'px' }"
              :title="g.words.map((w: any) => w.text).join(' ')">
              <span class="txt">{{ g.words.map((w: any) => w.text).join(' ') }}</span>
            </div>
          </div>
        </div>
      </template>
      <div id="playhead" class="absolute top-0 bottom-0 w-[2px] z-10 pointer-events-none" :style="{ left: playheadLeft + 'px', background: 'var(--danger)' }"></div>
      <div id="dropline" class="absolute top-0 bottom-0 w-[1px] z-5 pointer-events-none hidden" style="background: var(--you)"></div>
    </div>
  </div>

  <!-- Item context menu (#19): the timeline actions, where the click happens -->
  <div v-if="ctxMenu" class="glass-2 fixed z-50 rounded-[10px] border border-line p-1 flex flex-col min-w-[170px]" role="menu" :style="{ left: ctxMenu.x + 'px', top: ctxMenu.y + 'px' }" @pointerdown.stop>
    <button v-if="ctxMenu.type === 'clip'" class="ctxitem" role="menuitem" @click="ctxAction('split')">Split at playhead</button>
    <button v-if="ctxMenu.type === 'clip'" class="ctxitem" role="menuitem" @click="ctxAction('duplicate')">Duplicate clip (Ctrl+D)</button>
    <button v-if="ctxMenu.type === 'clip' || ctxMenu.type === 'sound'" class="ctxitem" role="menuitem" @click="ctxAction('mute')">{{ ctxMuted ? 'Unmute' : 'Mute' }} (M)</button>
    <button class="ctxitem" role="menuitem" @click="ctxAction('mark')">Mark for instruction (G)</button>
    <button class="ctxitem danger" role="menuitem" @click="ctxAction('delete')">Delete (Del)</button>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, computed, watch, nextTick } from 'vue';
import { useStore } from '../store';
import { layoutPlan, xOf, msOf, fmtT, TL, op, toast, snapMs, setTlPlaced, captionGroupsFor, timeAtPointer, placedAt, tlToSrc, frameTiles } from '../utils';
import { apiFrameUrl } from '../api';
import { Player } from '../player';
import { bus } from '../bus';

const store = useStore();
const S = store;
const tlInner = ref<HTMLElement | null>(null);

const props = defineProps({
  playing: { type: Boolean, default: false },
  pencilMode: { type: Boolean, default: false },
});

const placed = computed(() => {
  const p = S.pd?.plan;
  if (!p || !p.clips) return [];
  return layoutPlan(p);
});

watch(placed, (v) => setTlPlaced(v), { immediate: true });

/* Filmstrip tiles (Motion Lab 05): cached per clip source range; tile width follows zoom/speed. */
const tileCache = new Map<string, { stepSec: number; timesMs: number[] }>();
function tilesFor(clip: any) {
  const key = `${clip.id}:${clip.src_in_ms}:${clip.src_out_ms}`;
  let hit = tileCache.get(key);
  if (!hit) {
    hit = frameTiles(clip);
    tileCache.set(key, hit);
  }
  return hit.timesMs;
}
function tileW(clip: any) {
  const hit = tileCache.get(`${clip.id}:${clip.src_in_ms}:${clip.src_out_ms}`) || frameTiles(clip);
  return Math.max(10, (hit.stepSec * S.pps) / (clip.speed || 1));
}
function frameUrl(aid: string, tMs: number) {
  return S.pid ? apiFrameUrl(S.pid, aid, tMs) : "";
}

const assetById = computed(() => Object.fromEntries((S.project?.assets || []).map((a: any) => [a.asset_id, a])));
const hasFootage = computed(() => (S.project?.assets || []).some((a: any) => a.role === 'footage'));

const sounds = computed(() => S.pd?.plan?.sounds || []);
const overlays = computed(() => S.pd?.plan?.overlays || []);

const captions = computed(() =>
  captionGroupsFor(placed.value, S.analysis?.transcripts, S.pd?.plan?.captions?.max_words || 4),
);

// Waveforms: fetch peaks lazily per asset, draw into each clip's canvas strip.
const waveFetched = new Set<string>();
function drawWaves() {
  document.querySelectorAll<HTMLCanvasElement>('canvas.wave[data-aid]').forEach((cv) => {
    const aid = cv.dataset.aid || '';
    const w = S.wave[aid];
    if (!w) {
      if (aid && !waveFetched.has(aid)) {
        waveFetched.add(aid);
        store.getWaveform(aid).catch(() => { /* waveform is decorative; retry next render */ waveFetched.delete(aid); });
      }
      return;
    }
    const W = Math.max(2, Math.min(4000, Math.round(cv.clientWidth)));
    const H = Math.max(8, Math.round(cv.clientHeight));
    if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
    const g = cv.getContext('2d');
    if (!g) return;
    const pk: number[] = w.peaks || [];
    const spp: number = w.step_ms || 50;
    if (!pk.length) return;
    const sIn = Number(cv.dataset.in || 0);
    const sOut = Number(cv.dataset.out || 0);
    const span = Math.max(1, sOut - sIn);
    g.clearRect(0, 0, W, H);
    g.fillStyle = 'rgba(255,255,255,0.55)';
    for (let x = 0; x < W; x++) {
      const a = sIn + (x / W) * span;
      const b = sIn + ((x + 1) / W) * span;
      const i0 = Math.floor(a / spp);
      const i1 = Math.max(i0, Math.floor(b / spp));
      let m = 0;
      for (let i = i0; i <= i1 && i < pk.length; i++) if (pk[i] > m) m = pk[i];
      const h = Math.max(1, (m / 255) * (H - 4));
      g.fillRect(x, (H - h) / 2, 1, h);
    }
  });
}
watch([placed, () => Object.keys(S.wave).length], () => nextTick(drawWaves));

const total = computed(() => (placed.value.length ? placed.value[placed.value.length - 1].end : 0));

watch(total, (v) => {
  Player.setDuration(v);
}, { immediate: true });

const laneWidth = computed(() => Math.max(600, xOf(total.value + 2500)));
/* Responsive label gutter: narrower on phones so clips get the width. */
const resizeTick = ref(0);
const labelW = computed(() => {
  void resizeTick.value;
  return window.innerWidth < 720 ? 60 : TL.LABEL;
});
addEventListener('resize', () => { resizeTick.value++; });

const innerWidth = computed(() => labelW.value + laneWidth.value);

const ticks = computed(() => {
  const step = [0.5, 1, 2, 5, 10, 15, 30, 60, 120].find((s) => xOf(s * 1000) >= 74) || 120;
  const out: number[] = [];
  for (let t = 0; t <= total.value + 2500; t += step * 1000) out.push(t);
  return out;
});

const playheadLeft = computed(() => labelW.value + xOf(Player.t));

const marks = computed(() => S.marks || []);
const draft = ref<any>(null);

function markRange(m: any) {
  if (m.kind === 'time_range') return { s: m.start_ms, e: m.end_ms };
  if (m.kind === 'clip') {
    const it = placed.value.find((x: any) => x.clip.id === m.clip_id);
    return it ? { s: it.start, e: it.end } : null;
  }
  if (m.kind === 'element' && m.element_type === 'sound') {
    const s = sounds.value.find((x: any) => x.id === m.element_id);
    return s ? { s: s.start_ms, e: s.start_ms + s.duration_ms } : null;
  }
  if (m.kind === 'element' && m.element_type === 'overlay') {
    const o = overlays.value.find((x: any) => x.id === m.element_id);
    return o ? { s: o.start_ms, e: o.end_ms } : null;
  }
  if (m.kind === 'track') return { s: 0, e: total.value || 0 };
  return null;
}

// --- multi-select (#19): Shift+click toggles items; Delete removes all ---
const multiSel = ref<Set<string>>(new Set());
const multiKey = (type: string, id: string) => `${type}:${id}`;
function isMulti(type: string, id: string) { return multiSel.value.has(multiKey(type, id)); }
function toggleMulti(type: string, id: string) {
  const next = new Set(multiSel.value);
  const k = multiKey(type, id);
  if (next.has(k)) next.delete(k); else next.add(k);
  multiSel.value = next;
}
function selectItem(type: string, id: string) {
  S.setSel({ type: type as any, id });
}
// Prune stale keys when the agent/user rewrites the plan.
watch(() => S.pd?.plan?.revision, () => {
  if (!multiSel.value.size) return;
  const plan = S.pd?.plan;
  const alive = new Set([
    ...(plan?.clips || []).map((c: any) => multiKey('clip', c.id)),
    ...(plan?.sounds || []).map((s: any) => multiKey('sound', s.id)),
    ...(plan?.overlays || []).map((o: any) => multiKey('overlay', o.id)),
  ]);
  multiSel.value = new Set([...multiSel.value].filter((k) => alive.has(k)));
});

async function deleteMulti() {
  const keys = [...multiSel.value];
  multiSel.value = new Set();
  S.setSel(null);
  for (const k of keys) {
    const [type, id] = [k.slice(0, k.indexOf(':')), k.slice(k.indexOf(':') + 1)];
    try {
      if (type === 'clip') await op('delete_clip', { clip_id: id });
      else if (type === 'sound') await op('remove_sound', { sound_id: id });
      else if (type === 'overlay') await op('remove_overlay', { overlay_id: id });
    } catch (err: any) {
      toast(err?.message || 'Delete failed', true);
    }
  }
}

// --- context menu (#19) ---
const ctxMenu = ref<{ x: number; y: number; type: string; id: string } | null>(null);
const ctxMuted = computed(() => {
  const m = ctxMenu.value;
  if (!m) return false;
  if (m.type === 'clip') return !!placed.value.find((x: any) => x.clip.id === m.id)?.clip.muted;
  if (m.type === 'sound') return !!sounds.value.find((s: any) => s.id === m.id)?.muted;
  return false;
});
async function ctxAction(action: string) {
  const m = ctxMenu.value;
  const wasMuted = ctxMuted.value;
  ctxMenu.value = null;
  if (!m) return;
  try {
    if (action === 'split' && m.type === 'clip') {
      const it = placedAt(placed.value, Player.t);
      if (!it || it.clip.id !== m.id || Player.t <= it.start || Player.t >= it.end) {
        toast('Move the playhead inside this clip to split it', true);
        return;
      }
      await op('split_clip', { clip_id: m.id, at_src_ms: Math.round(tlToSrc(it, Player.t)) });
    } else if (action === 'duplicate' && m.type === 'clip') {
      await op('duplicate_clip', { clip_id: m.id });
    } else if (action === 'mute') {
      if (m.type === 'clip') await op('set_clip_audio', { clip_id: m.id, muted: !wasMuted });
      else if (m.type === 'sound') await op('update_sound', { sound_id: m.id, muted: !wasMuted });
    } else if (action === 'mark') {
      addMarkFromItem(m.type, m.id);
    } else if (action === 'delete') {
      S.setSel(null);
      if (m.type === 'clip') await op('delete_clip', { clip_id: m.id });
      else if (m.type === 'sound') await op('remove_sound', { sound_id: m.id });
      else if (m.type === 'overlay') await op('remove_overlay', { overlay_id: m.id });
    }
  } catch (err: any) {
    toast(err?.message || 'Action failed', true);
  }
}

function addMarkFromItem(type: string, id: string) {
  const n = S.marks.length + 1;
  if (type === 'clip') {
    const it = placed.value.find((x: any) => x.clip.id === id);
    if (it) S.addMark({ kind: 'clip', clip_id: id, label: `${n} · Clip ${it.i + 1} ${it.clip.role}` });
  } else if (type === 'sound') {
    S.addMark({ kind: 'element', element_type: 'sound', element_id: id, label: `${n} · Sound` });
  } else if (type === 'overlay') {
    S.addMark({ kind: 'element', element_type: 'overlay', element_id: id, label: `${n} · Title` });
  }
}

function onRulerDown(e: PointerEvent) {
  if (!props.pencilMode) return;
  const t0 = Math.max(0, timeAtPointer(e));
  draft.value = { s: t0, e: t0 };
  const onMove = (ev: PointerEvent) => {
    if (!draft.value) return;
    const t = Math.max(0, timeAtPointer(ev));
    draft.value = { s: Math.min(draft.value.s, t), e: Math.max(draft.value.s, t) };
  };
  const onUp = () => {
    window.removeEventListener('pointermove', onMove);
    window.removeEventListener('pointerup', onUp);
    if (draft.value && draft.value.e - draft.value.s >= 100) {
      const d = draft.value;
      S.addMark({ kind: 'time_range', start_ms: Math.round(d.s), end_ms: Math.round(d.e), label: `${S.marks.length + 1} · ${fmtT(d.s)}–${fmtT(d.e)}` });
    }
    draft.value = null;
  };
  window.addEventListener('pointermove', onMove);
  window.addEventListener('pointerup', onUp);
}

function onRulerClick(e: MouseEvent) {
  if (props.pencilMode) return;
  const lane = (e.currentTarget as HTMLElement).getBoundingClientRect();
  const ms = msOf(e.clientX - lane.left);
  Player.seek(Math.max(0, Math.min(ms, total.value)));
}

onMounted(() => {
  const root = tlInner.value;
  if (!root) return;

  root.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    const target = e.target as HTMLElement | null;
    const it = target?.closest('.it') as HTMLElement | null;
    if (!it) { S.setSel(null); return; }
    e.preventDefault();
    const type = it.dataset.type;
    const id = it.dataset.id;
    if (props.pencilMode && type && id && (type === 'clip' || type === 'sound' || type === 'overlay')) {
      addMarkFromItem(type, id);
      return;
    }
    if (e.shiftKey && type && id) {
      toggleMulti(type, id);
      S.setSel({ type: type as any, id });
      return;
    }
    multiSel.value = new Set();
    if (type && id) S.setSel({ type: type as any, id });
    const edge = target?.closest('.edge') as HTMLElement | null;
    startDrag(it, type || '', id || '', edge?.dataset.side || null, e);
  });

  // Drop from Media / Story / Sounds: one op on release, at the drop time.
  const dropLine = () => document.getElementById('dropline');
  root.addEventListener('dragover', (e) => {
    if (!e.dataTransfer?.types.includes('text/cc')) return;
    e.preventDefault();
    const line = dropLine();
    if (line) {
      line.style.display = 'block';
      line.style.left = `${labelW.value + xOf(Math.max(0, timeAtPointer(e)))}px`;
    }
  });
  root.addEventListener('dragleave', (e) => {
    if (!root.contains(e.relatedTarget as Node)) {
      const line = dropLine();
      if (line) line.style.display = 'none';
    }
  });
  root.addEventListener('drop', async (e) => {
    const line = dropLine();
    if (line) line.style.display = 'none';
    const raw = e.dataTransfer?.getData('text/cc');
    if (!raw) return;
    e.preventDefault();
    let d: any;
    try { d = JSON.parse(raw); } catch { return; }
    const t = Math.max(0, Math.round(snapMs(timeAtPointer(e))));
    try {
      if (d.kind === 'asset') {
        const a: any = assetById.value[d.id];
        if (!a) return;
        if (a.role === 'footage') {
          const index = placed.value.filter((x: any) => x.end <= t).length;
          await op('add_clip', { asset_id: a.asset_id, src_in_ms: 0, src_out_ms: a.duration_ms, index });
        } else {
          await op('add_sound', { asset_id: a.asset_id, start_ms: t });
        }
      } else if (d.kind === 'moment') {
        const c = (S.analysis?.candidates || []).find((x: any) => x.candidate_id === d.id);
        if (!c) return;
        const index = placed.value.filter((x: any) => x.end <= t).length;
        await op('add_clip', { asset_id: c.asset_id, src_in_ms: c.source_start_ms, src_out_ms: c.source_end_ms, index, candidate_id: c.candidate_id });
      } else if (d.kind === 'sfx') {
        const a: any = await store.uploadSfx(d.name);
        await op('add_sound', { asset_id: a.asset_id, start_ms: t });
      }
    } catch (err: any) {
      toast(err?.message || 'Drop failed', true);
    }
  });

  root.addEventListener('dblclick', (e) => {
    const it = (e.target as HTMLElement).closest('.it[data-type="overlay"]') as HTMLElement | null;
    if (!it?.dataset.id) return;
    const o = overlays.value.find((x: any) => x.id === it.dataset.id);
    if (!o) return;
    // No native prompt(): select the title and open its inspector instead.
    S.setSel({ type: 'overlay' as any, id: o.id });
    S.ui.inspectorTab = 'inspector' as any;
  });

  root.addEventListener('contextmenu', (e) => {
    const it = (e.target as HTMLElement).closest('.it') as HTMLElement | null;
    if (!it?.dataset.type || !it.dataset.id) return;
    e.preventDefault();
    S.setSel({ type: it.dataset.type as any, id: it.dataset.id });
    ctxMenu.value = {
      x: Math.min(e.clientX, window.innerWidth - 190),
      y: Math.min(e.clientY, window.innerHeight - 190),
      type: it.dataset.type,
      id: it.dataset.id,
    };
  });

  const closeCtxOnPointerDown = (e: PointerEvent) => {
    if (ctxMenu.value && !(e.target as HTMLElement).closest('[role="menu"]')) ctxMenu.value = null;
  };
  const onWindowKey = (e: KeyboardEvent) => {
    if (e.key === 'Escape' && ctxMenu.value) ctxMenu.value = null;
    if ((e.key === 'Delete' || e.key === 'Backspace') && multiSel.value.size) {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      void deleteMulti();
    }
  };
  window.addEventListener('pointerdown', closeCtxOnPointerDown, true);
  window.addEventListener('keydown', onWindowKey, true);
  onUnmounted(() => {
    window.removeEventListener('pointerdown', closeCtxOnPointerDown, true);
    window.removeEventListener('keydown', onWindowKey, true);
  });

  // Follow playhead (#19): while playing, keep it in view (toolbar toggle).
  const scroller = document.getElementById('tlScroll');
  watch(() => Player.t, () => {
    if (!Player.follow || !Player.playing || !scroller || !scroller.isConnected) return;
    const x = labelW.value + xOf(Player.t);
    const viewL = scroller.scrollLeft;
    const viewR = viewL + scroller.clientWidth;
    if (x > viewR - labelW.value - 60 || x < viewL + labelW.value) {
      scroller.scrollLeft = Math.max(0, x - labelW.value - scroller.clientWidth * 0.25);
    }
  });
});

// Drag engine: optimistic visuals during the drag, exactly one registry op on
// release (server-authoritative). Esc cancels and restores styles.
function startDrag(el: HTMLElement, type: string, id: string, side: string | null, downEv: PointerEvent) {
  const plan = S.pd?.plan;
  const origLeft = el.style.left;
  const origWidth = el.style.width;
  const origTransform = el.style.transform;
  const x0 = downEv.clientX;
  let started = false;
  let cancelled = false;
  let slot = -1;
  let newStart = 0;
  let newEnd = 0;
  let newSrcIn = 0;
  let newSrcOut = 0;
  let newSrcInSnd = 0;

  const clipIt = type === 'clip' ? placed.value.find((x: any) => x.clip.id === id) : null;
  const snd = type === 'sound' ? plan?.sounds?.find((x: any) => x.id === id) : null;
  const ov = type === 'overlay' ? plan?.overlays?.find((x: any) => x.id === id) : null;
  if (!clipIt && !snd && !ov) return;

  const line = document.getElementById('dropline');
  const restore = () => {
    el.style.left = origLeft;
    el.style.width = origWidth;
    el.style.transform = origTransform;
    if (line) line.style.display = 'none';
  };
  const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') cancelled = true; };
  const cleanup = () => {
    window.removeEventListener('pointermove', onMove);
    window.removeEventListener('pointerup', onUp);
    window.removeEventListener('keydown', onKey);
  };

  function onMove(ev: PointerEvent) {
    if (cancelled) return;
    const dx = ev.clientX - x0;
    if (!started && Math.abs(dx) < 4) return;
    started = true;
    const dMs = msOf(dx);
    if (clipIt) {
      const c = clipIt.clip;
      if (side === 'l' || side === 'r') {
        if (side === 'l') {
          const tlNew = snapMs(clipIt.start + dMs, c.id);
          newSrcIn = Math.max(0, Math.min(Math.round(c.src_in_ms + (tlNew - clipIt.start) * c.speed), c.src_out_ms - 100));
          newSrcOut = c.src_out_ms;
          const tlStart = clipIt.start + (newSrcIn - c.src_in_ms) / c.speed;
          el.style.left = `${xOf(tlStart)}px`;
          el.style.width = `${xOf(clipIt.end - tlStart)}px`;
        } else {
          const tlNew = snapMs(clipIt.end + dMs, c.id);
          newSrcOut = Math.max(c.src_in_ms + 100, Math.round(c.src_in_ms + (tlNew - clipIt.start) * c.speed));
          newSrcIn = c.src_in_ms;
          const a = assetById.value[c.asset_id];
          if (a?.duration_ms) newSrcOut = Math.min(newSrcOut, a.duration_ms);
          el.style.width = `${xOf((newSrcOut - c.src_in_ms) / c.speed)}px`;
        }
      } else {
        el.style.transform = `translateX(${dx}px)`;
        const others = placed.value.filter((x: any) => x.clip.id !== c.id);
        const center = xOf((clipIt.start + clipIt.end) / 2) + dx;
        slot = others.filter((o: any) => xOf((o.start + o.end) / 2) < center).length;
        const bx = slot === 0 ? 0 : xOf(others[slot - 1].end);
        if (line) { line.style.display = 'block'; line.style.left = `${labelW.value + bx}px`; }
      }
    } else if (snd) {
      const st0 = snd.start_ms;
      const du0 = snd.duration_ms;
      if (!side) {
        newStart = Math.max(0, Math.round(snapMs(st0 + dMs, snd.id)));
        el.style.left = `${xOf(newStart)}px`;
      } else if (side === 'r') {
        newEnd = Math.max(st0 + 100, Math.round(snapMs(st0 + du0 + dMs, snd.id)));
        el.style.width = `${Math.max(18, xOf(newEnd - st0))}px`;
      } else {
        newStart = Math.max(0, Math.min(Math.round(snapMs(st0 + dMs, snd.id)), st0 + du0 - 100));
        newSrcInSnd = Math.max(0, snd.src_in_ms + (newStart - st0));
        el.style.left = `${xOf(newStart)}px`;
        el.style.width = `${Math.max(18, xOf(st0 + du0 - newStart))}px`;
      }
    } else if (ov) {
      const st0 = ov.start_ms;
      const en0 = ov.end_ms;
      if (!side) {
        newStart = Math.max(0, Math.round(snapMs(st0 + dMs, ov.id)));
        newEnd = newStart + (en0 - st0);
        el.style.left = `${xOf(newStart)}px`;
      } else if (side === 'r') {
        newEnd = Math.max(st0 + 100, Math.round(snapMs(en0 + dMs, ov.id)));
        el.style.width = `${Math.max(18, xOf(newEnd - st0))}px`;
      } else {
        newStart = Math.max(0, Math.min(Math.round(snapMs(st0 + dMs, ov.id)), en0 - 100));
        newEnd = en0;
        el.style.left = `${xOf(newStart)}px`;
        el.style.width = `${Math.max(18, xOf(en0 - newStart))}px`;
      }
    }
  }

  async function onUp() {
    cleanup();
    if (line) line.style.display = 'none';
    if (!started || cancelled) { restore(); return; }
    el.style.transform = origTransform;
    try {
      if (clipIt) {
        const c = clipIt.clip;
        if (side === 'l' && newSrcIn !== c.src_in_ms) await op('trim_clip', { clip_id: c.id, src_in_ms: newSrcIn });
        else if (side === 'r' && newSrcOut !== c.src_out_ms) await op('trim_clip', { clip_id: c.id, src_out_ms: newSrcOut });
        else if (!side && slot >= 0 && slot !== clipIt.i) await op('move_clip', { clip_id: c.id, to_index: slot });
        else restore();
      } else if (snd) {
        if (!side && newStart !== snd.start_ms) await op('update_sound', { sound_id: snd.id, start_ms: newStart });
        else if (side === 'r') await op('update_sound', { sound_id: snd.id, duration_ms: Math.max(100, newEnd - snd.start_ms) });
        else if (side === 'l') await op('update_sound', { sound_id: snd.id, start_ms: newStart, duration_ms: Math.max(100, snd.start_ms + snd.duration_ms - newStart), src_in_ms: newSrcInSnd });
        else restore();
      } else if (ov) {
        if (!side && newStart !== ov.start_ms) await op('update_overlay', { overlay_id: ov.id, start_ms: newStart, end_ms: newEnd });
        else if (side === 'r') await op('update_overlay', { overlay_id: ov.id, end_ms: newEnd });
        else if (side === 'l') await op('update_overlay', { overlay_id: ov.id, start_ms: newStart, end_ms: newEnd });
        else restore();
      }
    } catch (e: any) {
      toast(e?.message || 'Edit failed', true);
      restore();
      S.loadProject().catch(() => { /* plan refresh best-effort */ });
    }
  }

  window.addEventListener('pointermove', onMove);
  window.addEventListener('pointerup', onUp);
  window.addEventListener('keydown', onKey);
}

bus.on('plan', () => {
  // Re-render triggered by store change (computed in template)
});
</script>

<style scoped>
.track { display: flex; align-items: stretch; border-bottom: 1px solid var(--line); }
.tlabel { flex-shrink: 0; display: flex; align-items: center; padding: 0 8px; font-size: 11px; color: var(--text-mute); background: var(--bg-1); border-right: 1px solid var(--line); overflow: hidden; white-space: nowrap; }
.lane { position: relative; flex-shrink: 0; }
.tick { position: absolute; top: 0; bottom: 0; border-left: 1px solid var(--line-strong); font-size: 11px; color: var(--text-mute); padding-left: 4px; font-style: normal; }
.tick:first-child b { margin-left: 3px; }
.it { position: absolute; top: 2px; bottom: 2px; border-radius: var(--r-clip); background: var(--clip-video); color: var(--text); font-size: 11px; overflow: hidden; cursor: pointer; }
.it.sel { outline: 2px solid var(--you); }
.it .txt { display: block; padding: 2px 6px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.it.ai { box-shadow: inset 0 2px 0 var(--agent); }
.wave { position: absolute; left: 0; right: 0; bottom: 0; width: 100%; height: 33%; opacity: 0.55; pointer-events: none; }
.filmstrip { position: absolute; left: 0; right: 0; top: 0; height: 56%; display: flex; overflow: hidden; pointer-events: none; }
.filmstrip img { height: 100%; object-fit: cover; flex: none; }
.it.clip .txt { position: relative; z-index: 2; text-shadow: 0 1px 4px rgba(0,0,0,0.85); }
.it.cp { background: rgba(217, 168, 26, 0.35); color: var(--text); }
.it.snd { background: var(--clip-sound); }
.it.ov { background: var(--clip-title); }
.tl-empty { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; height: 120px; color: var(--text-mute); font-size: 13px; }
.markbracket { position: absolute; bottom: 2px; height: 12px; border: 2px solid var(--you); border-bottom: none; border-radius: 6px 6px 0 0; pointer-events: none; }
.markbracket > span { position: absolute; top: -15px; left: -2px; font-size: 10px; font-weight: 700; color: var(--you); line-height: 1; }
.markbracket.draft { border-style: dashed; opacity: 0.85; }
.markbracket.stale { border-color: var(--danger); border-style: dashed; opacity: 0.75; }
.markbracket.stale > span { color: var(--danger); }
.it.multi { outline: 2px dashed var(--you); outline-offset: -2px; }
.it:focus-visible { outline: 2px solid var(--you); }
.ctxitem { text-align: left; padding: 5px 10px; border-radius: 7px; font-size: 12px; background: transparent; border: none; color: var(--text); cursor: pointer; }
.ctxitem:hover { background: rgba(255, 255, 255, 0.08); }
.ctxitem.danger { color: var(--danger); }
</style>

<template>
  <div id="tlScroll" class="flex-1 overflow-auto relative">
    <div id="tlInner" class="relative" ref="tlInner"></div>
    <div id="playhead" class="absolute top-0 bottom-0 w-[2px] bg-red-600 z-10 pointer-events-none"></div>
    <div id="dropline" class="absolute top-0 bottom-0 w-[1px] bg-yellow-500 z-5 pointer-events-none hidden"></div>
  </div>
</template>

<script setup>
import { ref, onMounted, onUpdated, computed } from 'vue';
import { useStore } from '../store';
import { layoutPlan, clipLen, xOf, msOf, snapMs, timeAtPointer, TL } from '../utils';
import { apiUploadSfx } from '../api';
import { Cmd } from '../commands';
import { startMoveClip, startMoveTimed, startTrimClip, startSeek, select } from '../timeline-ops';
import { bus } from '../bus';

const store = useStore();
const S = store;
const tlInner = ref(null);

const props = defineProps({
  playing: { type: Boolean, default: false },
});

const placed = computed(() => {
  const p = S.pd?.plan;
  if (!p || !p.clips) return [];
  return layoutPlan(p);
});

const assets = computed(() => {
  return Object.fromEntries((S.project?.assets || []).map((a) => [a.asset_id, a]));
});

onMounted(() => {
  // Timeline interaction
  const root = tlInner.value;
  if (!root) return;

  root.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    const cm = e.target.closest('.confmark');
    if (cm) { select({ type: 'clip', id: cm.dataset.cid }); Player.seek(+cm.dataset.t); return; }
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
    } else if (type === 'sound' || type === 'overlay') {
      startMoveTimed(it, type, id, edge ? edge.dataset.side : null, e);
    } else {
      select({ type, id }); Player.seek(clamp(timeAtPointer(e), 0, Player.total));
    }
  });

  root.addEventListener('dblclick', (e) => {
    const it = e.target.closest('.it[data-type="overlay"]');
    if (it) { const o = S.pd?.plan?.overlays.find((x) => x.id === it.dataset.id); const t = prompt('Title text', o.text); if (t) op('update_overlay', { overlay_id: o.id, text: t }); }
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
      const c = S.analysis?.candidates.find((x) => x.candidate_id === d.id);
      await op('add_clip', { asset_id: c.asset_id, src_in_ms: c.source_start_ms, src_out_ms: c.source_end_ms });
    }
  }));
  sc.addEventListener('wheel', (e) => {
    if (!e.ctrlKey) return;
    e.preventDefault();
    const t = timeAtPointer(e), off = e.clientX - sc.getBoundingClientRect().left;
    setZoom(S.pps * (e.deltaY < 0 ? 1.15 : 1 / 1.15));
    sc.scrollLeft = TL.LABEL + xOf(t) - off;
  }, { passive: false });
});

const sc = document.getElementById('tlScroll');

bus.on('plan', renderTimeline);
</script>
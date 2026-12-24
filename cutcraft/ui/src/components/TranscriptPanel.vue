<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-bold mb-3">Transcript</h3>
    <input v-model="query" type="search" placeholder="Search words…" aria-label="Search transcript" class="input text-xs w-full mb-3" />
    <div class="space-y-4">
      <div v-for="(tr, aid) in transcripts" :key="aid">
        <div class="font-medium text-xs mb-1">{{ assetName(aid) }}</div>
        <p class="leading-relaxed text-[13px]">
          <template v-for="(w, wi) in tr.words" :key="wi">
            <span v-if="w.speaker && w.speaker !== (tr.words[wi - 1]?.speaker)" class="chip mr-1 align-middle">{{ w.speaker }}</span>
            <span
              class="tword"
              :class="{ active: isActive(aid, w), cut: isCut(aid, w), dim: query && !w.text.toLowerCase().includes(query.toLowerCase()) }"
              :title="`${formatMs(w.start_ms)}${w.prob != null ? ' · ' + Math.round(w.prob * 100) + '% confident' : ''}`"
              @click="seekTo(aid, w.start_ms)"
            >{{ w.text }} </span>
          </template>
        </p>
      </div>
      <div v-if="Object.keys(transcripts).length === 0" class="text-xs text-center py-4" style="color: var(--text-mute)">No transcript available yet. Run analysis to transcribe.</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { useStore } from '../store';
import { Player } from '../player';
import { layoutPlan, toast, wordTimelineMs, wordTimelineRange } from '../utils';

const store = useStore();
const S = store;

const query = ref('');
const transcripts = computed(() => S.analysis?.transcripts || {});
const placed = computed(() => layoutPlan(S.pd?.plan));

const assetName = (aid: any) => {
  const a = (S.project?.assets || []).find((x: any) => x.asset_id === aid);
  return a ? a.original_filename : aid;
};

const formatMs = (ms: number) => {
  if (!ms) return '0:00';
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
};

const seekTo = (aid: any, srcMs: number) => {
  const tl = wordTimelineMs(placed.value, String(aid), srcMs);
  if (tl != null) Player.seek(tl);
  else toast("That word isn't in the current cut");
};
const isCut = (aid: any, w: any) => wordTimelineMs(placed.value, String(aid), w.start_ms) == null;
const isActive = (aid: any, w: any) => {
  const r = wordTimelineRange(placed.value, String(aid), w.start_ms, w.end_ms);
  return !!r && Player.t >= r.s && Player.t < r.e;
};
</script>

<style scoped>
.tword { cursor: pointer; border-radius: 3px; padding: 0 1px; }
.tword:hover { background: rgba(245, 197, 66, 0.18); }
.tword.active { background: var(--you); color: var(--on-you); font-weight: 600; }
.tword.cut { text-decoration: line-through; color: var(--text-faint); }
.tword.dim { opacity: 0.35; }
</style>

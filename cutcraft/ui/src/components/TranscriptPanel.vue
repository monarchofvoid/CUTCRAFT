<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Transcript</h3>
    <div class="space-y-2">
      <div v-for="(words, aid) in transcripts" :key="aid" class="p-2 border border-line rounded text-xs">
        <div class="font-medium mb-1">{{ assetName(aid) }}</div>
        <div v-for="w in words" :key="w.start_ms" class="flex gap-1 items-center cursor-pointer hover:text-[var(--accent)]" @click="seekTo(aid, w.start_ms)">
          <span class="text-mute">{{ formatMs(w.start_ms) }}</span>
          <span>{{ w.text }}</span>
        </div>
      </div>
      <div v-if="Object.keys(transcripts).length === 0" class="text-mute text-xs text-center py-4">No transcript available yet.</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useStore } from '../store';
import { Player } from '../player';
import { layoutPlan, wordTimelineMs } from '../utils';

const store = useStore();
const S = store;

const transcripts = computed(() => S.analysis?.transcripts || {});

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
  const tl = wordTimelineMs(layoutPlan(S.pd?.plan), String(aid), srcMs);
  if (tl != null) Player.seek(tl);
};
</script>

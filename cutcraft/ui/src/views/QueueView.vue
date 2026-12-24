<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Queue &amp; agents</h3>
    <div class="space-y-2">
      <div v-for="j in jobs" :key="j.id" class="p-2 border border-line rounded text-xs">
        <div class="font-medium">{{ j.kind || j.template || 'Job' }}</div>
        <div class="text-mute">{{ j.status }} · {{ j.created || '' }}</div>
        <div class="mt-1 w-full bg-dark-2 rounded overflow-hidden">
          <div class="h-1" style="background: var(--you)" :style="{ width: Math.round((j.progress || 0) * 100) + '%' }"></div>
        </div>
        <div class="mt-1 flex gap-1">
          <button v-if="j.status === 'queued'" class="ghost sm text-xs" @click="pause(j.id)">Pause</button>
          <button v-if="j.status === 'queued'" class="ghost sm text-xs danger" @click="cancel(j.id)">Cancel</button>
        </div>
      </div>
      <div v-if="jobs.length === 0" class="text-mute text-xs text-center py-4">No jobs in queue.</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useStore } from '../store';

const store = useStore();
const S = store;

const jobs = computed(() => S.job ? [S.job] : []);

const pause = async (id: string) => {
  await store.runControl(id, 'pause');
};

const cancel = async (id: string) => {
  await store.runControl(id, 'cancel');
};
</script>

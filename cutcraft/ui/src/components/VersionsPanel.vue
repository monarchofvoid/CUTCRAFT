<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Versions</h3>
    <p class="text-xs text-mute mb-3">Saved checkpoints. Restore any previous revision.</p>

    <div v-if="loading" class="text-mute text-xs text-center py-4">Loading versions…</div>
    <div v-else-if="versions.length === 0" class="text-mute text-xs text-center py-4">
      No saved versions yet. Edits are versioned automatically.
    </div>
    <div v-else class="space-y-2">
      <div v-for="v in versions" :key="v.rev" class="p-2 border border-line rounded flex items-center justify-between text-xs">
        <div>
          <div class="font-medium">Rev {{ v.rev }}</div>
          <div class="text-mute">{{ v.actor || 'user' }} · {{ v.duration_ms }} ms · {{ v.clips }} clips</div>
          <div v-if="v.label" class="text-xs text-mute mt-0.5">{{ v.label }}</div>
        </div>
        <div class="flex gap-1">
          <button class="ghost sm text-xs flex-1" @click="restore(v.rev)">Restore</button>
          <button v-if="v.current" class="ghost sm text-xs" disabled>Current</button>
        </div>
      </div>
    </div>

    <div v-if="error" class="p-2 border border-red-200 rounded bg-red-50 text-red-700 text-xs mt-2">
      {{ error }}
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue';
import { useStore } from '../store';

const store = useStore();
const S = store;

const loading = ref(false);
const error = ref<string | null>(null);
const versions = ref<any[]>([]);

watch(() => S.pid, () => { if (S.pid) load(); }, { immediate: true });

async function load() {
  loading.value = true;
  error.value = null;
  try {
    const vs = await store.getVersions();
    versions.value = vs || [];
  } catch (e: any) {
    error.value = e?.message || 'Failed to load versions';
  } finally {
    loading.value = false;
  }
}

async function restore(rev: number) {
  if (!S.pid) return;
  loading.value = true;
  error.value = null;
  try {
    await store.restoreVersion(rev);
    await load();
  } catch (e: any) {
    error.value = e?.message || 'Restore failed';
  } finally {
    loading.value = false;
  }
}
</script>

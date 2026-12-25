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
          <div v-if="v.label" class="text-xs text-mute mt-0.5">{{ humanizeLabel(v.label) }}</div>
        </div>
        <div class="flex gap-1">
          <button v-if="armedRev === v.rev" class="ghost sm danger text-xs flex-1" @click="restore(v.rev)">Confirm restore?</button>
          <button v-else class="ghost sm text-xs flex-1" title="Creates a new revision from this checkpoint (undoable)" @click="armRestore(v.rev)">Restore</button>
          <button v-if="v.current" class="ghost sm text-xs" disabled>Current</button>
        </div>
      </div>
    </div>

    <div v-if="error" class="p-2 border errbox text-xs mt-2">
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

const armedRev = ref<number | null>(null);
let armTimer: ReturnType<typeof setTimeout> | undefined;
function armRestore(rev: number) {
  armedRev.value = rev;
  if (armTimer) clearTimeout(armTimer);
  armTimer = setTimeout(() => { armedRev.value = null; }, 3500);
}
function humanizeLabel(label: string): string {
  return label
    .replace(/clip_[0-9a-f]{6,}/g, 'a clip')
    .replace(/(\S{26,})\.\w+/, (m) => m.slice(0, 24) + '…');
}

async function restore(rev: number) {
  if (!S.pid) return;
  armedRev.value = null;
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

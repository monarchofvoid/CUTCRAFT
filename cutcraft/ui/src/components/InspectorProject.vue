<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-bold mb-3">Project</h3>
    <div class="mb-3">
      <label for="projNameField" class="text-xs block mb-1">Name</label>
      <div class="flex gap-2">
        <input id="projNameField" v-model="name" type="text" maxlength="80" class="input text-xs flex-1" />
        <button class="ghost sm flex-shrink-0" :disabled="!name.trim() || name === S.project?.name || saving" @click="saveRename">{{ saving ? 'Saving…' : 'Rename' }}</button>
      </div>
    </div>
    <div class="grid grid-cols-2 gap-2 mb-3">
      <div>
        <label class="text-xs block mb-1">Width</label>
        <input type="number" :value="profile?.width || ''" disabled class="input text-xs" title="Set by the project profile at ingest" />
      </div>
      <div>
        <label class="text-xs block mb-1">Height</label>
        <input type="number" :value="profile?.height || ''" disabled class="input text-xs" title="Set by the project profile at ingest" />
      </div>
    </div>
    <div class="mb-3">
      <label class="text-xs block mb-1">Aspect ratio</label>
      <input type="text" :value="aspectLabel" disabled class="input text-xs w-32" title="Set by the project profile at ingest" />
    </div>
    <div v-if="versionCount" class="mt-4 p-2 rounded text-xs" style="border: 1px solid var(--line); background: var(--glass-inset)">
      <h4 class="text-xs font-medium mb-1" style="color: var(--text-mute)">Checkpoints</h4>
      <div class="text-xs">{{ versionCount }} saved checkpoints</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useStore } from '../store';
import { toast } from '../utils';

const store = useStore();
const S = store;

const name = ref('');
const saving = ref(false);

watch(() => S.project?.name, (n) => { name.value = n || ''; }, { immediate: true });

const profile = computed(() => S.pd?.plan?.profile || S.project?.profile || null);

const aspectLabel = computed(() => {
  const p = profile.value;
  if (!p?.width || !p?.height) return '';
  const exact = (w: number, h: number) => p.width === w && p.height === h;
  if (exact(1080, 1920) || exact(720, 1280)) return '9:16 (Vertical)';
  if (exact(1920, 1080) || exact(1280, 720)) return '16:9 (Horizontal)';
  if (p.width === p.height) return '1:1 (Square)';
  return `${p.width}:${p.height}`;
});

const versionCount = computed(() => S.pd?.checkpoints?.length || 0);

async function saveRename() {
  const trimmed = name.value.trim();
  if (!trimmed || trimmed === S.project?.name || saving.value) return;
  saving.value = true;
  try {
    await store.renameProject(trimmed);
    toast('Project renamed');
  } catch (e: any) {
    toast(e?.message || 'Rename failed', true);
  } finally {
    saving.value = false;
  }
}
</script>

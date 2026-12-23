<template>
  <div class="h-full overflow-y-auto p-3">
    <div class="flex items-center justify-between mb-3">
      <h3 class="text-sm font-serif font-bold">Footage</h3>
      <input type="file" id="file" accept="video/*" class="hidden" @change="onFileChange" />
      <button class="ghost sm" @click="pickFile">Add video</button>
    </div>
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
      <div v-for="a in assets" :key="a.asset_id" class="asset-card flex items-center gap-2 p-2 border border-line rounded cursor-pointer bg-white" @click="selectAsset(a)">
        <div class="w-10 h-6 bg-black rounded flex items-center justify-center text-xs text-white">
          {{ formatMs(a.duration_ms) }}
        </div>
        <div class="flex-1 min-w-0 overflow-hidden">
          <div class="text-xs font-medium truncate">{{ a.original_filename }}</div>
          <div class="text-xs text-mute">{{ a.width }}x{{ a.height }} · {{ a.role }}</div>
        </div>
      </div>
    </div>
    <div v-if="assets.length === 0" class="empty p-8 text-center text-mute">
      No footage yet. Drag a video file here.
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useStore } from '../store';

const store = useStore();
const S = store;

const assets = computed(() => (S.project?.assets || []).filter((a: any) => a.role === 'footage'));

const pickFile = () => {
  const el = document.getElementById('file') as HTMLInputElement | null;
  el?.click();
};

const onFileChange = async (e: Event) => {
  const input = e.target as HTMLInputElement;
  const files = input.files;
  if (!files?.length) return;
  for (const f of files) {
    await store.uploadAsset(f, 'footage');
  }
  input.value = '';
};

const selectAsset = (asset: any) => {
  console.log('Selected asset:', asset);
};

const formatMs = (ms: number) => {
  if (!ms) return '0:00';
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
};
</script>

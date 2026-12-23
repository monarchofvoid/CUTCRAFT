<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Project</h3>
    <div class="mb-3">
      <label class="text-xs block mb-1">Name</label>
      <input v-model="name" type="text" class="input text-xs w-full" />
    </div>
    <div class="grid grid-cols-2 gap-2 mb-3">
      <label class="text-xs">Width</label>
      <input type="number" v-model.number="width" class="input text-xs" />
      <label class="text-xs">Height</label>
      <input type="number" v-model.number="height" class="input text-xs" />
    </div>
    <div class="mb-3">
      <label class="text-xs block mb-1">Aspect ratio</label>
      <select v-model="aspect" class="input text-xs w-32">
        <option value="9:16">9:16 (Vertical)</option>
        <option value="16:9">16:9 (Horizontal)</option>
        <option value="1:1">1:1 (Square)</option>
      </select>
    </div>
    <button class="ghost sm" @click="save">Save project settings</button>
    <div v-if="versionCount" class="mt-4 p-2 border border-line rounded text-xs bg-panel">
      <h4 class="text-xs font-medium text-mute mb-1">Versions</h4>
      <div class="text-xs">{{ versionCount }} saved versions</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { useStore } from '../store';

const store = useStore();
const S = store;

const name = ref(S.project?.name || '');
const width = ref(S.project?.profile?.width || 1080);
const height = ref(S.project?.profile?.height || 1920);
const aspect = ref('9:16');

const versionCount = computed(() => S.pd?.checkpoints?.length || 0);

const save = async () => {
  // Project settings save - coming soon
};
</script>

<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Story</h3>
    <div class="mb-4">
      <label class="text-xs block mb-1">Brief</label>
      <textarea v-model="brief" rows="3" class="input w-full text-xs" placeholder="Describe what you want…"></textarea>
    </div>
    <div class="flex gap-2 mb-4">
      <label class="text-xs">Target duration (s)</label>
      <input type="number" v-model.number="duration" step="5" class="input text-xs w-20" />
    </div>
    <button class="mark sm" @click="generate">Generate first draft</button>
    <div v-if="candidates.length" class="mt-4">
      <h4 class="text-xs font-medium text-mute mb-2">Candidates</h4>
      <div class="space-y-2">
        <div v-for="c in candidates" :key="c.candidate_id" class="p-2 border border-line rounded text-xs">
          <div class="font-medium">{{ c.summary || 'Untitled' }}</div>
          <div class="text-mute">{{ c.rationale || '' }}</div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import { useStore } from '../store';

const store = useStore();
const S = store;

const brief = ref('');
const duration = ref(60);
const candidates = ref<any[]>([]);

const generate = async () => {
  if (!S.pid) return;
  const result = await store.startGenerate(brief.value, duration.value);
  // Candidates will appear in analysis after generation
  toast('Generation started');
};

const toast = (msg: string) => {
  const t = document.getElementById('toast');
  if (t) { t.textContent = msg; t.style.display = 'block'; setTimeout(() => t.style.display = 'none', 2400); }
};
</script>

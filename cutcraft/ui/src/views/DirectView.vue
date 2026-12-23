<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Direct &amp; QA</h3>
    <div class="mb-3">
      <label class="text-xs block mb-1">Feedback</label>
      <textarea v-model="feedback" rows="3" class="input w-full text-xs" placeholder="What should change?"></textarea>
    </div>
    <button class="mark sm" @click="revise">Request revision</button>
    <div v-if="qa" class="mt-4 p-2 border border-line rounded text-xs bg-panel">
      <h4 class="text-xs font-medium text-mute mb-1">QA verdict</h4>
      <pre class="text-xs overflow-auto">{{ JSON.stringify(qa, null, 2) }}</pre>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import { useStore } from '../store';

const store = useStore();
const S = store;

const feedback = ref('');
const qa = ref(null);

const revise = async () => {
  if (!S.pid || !feedback.value.trim()) return;
  await store.startRevise(feedback.value);
  feedback.value = '';
  const result = await store.getQA();
  qa.value = result || null;
};
</script>

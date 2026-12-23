<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Assistant</h3>
    <div class="mb-3">
      <label class="text-xs block mb-1">Instruction</label>
      <textarea v-model="text" rows="3" class="input w-full text-xs" placeholder="e.g. &quot;Cut out the breaths&quot; or &quot;Make it more energetic&quot;"></textarea>
    </div>
    <div class="flex gap-2 mb-3">
      <label class="text-xs">Autonomy</label>
      <select v-model="autonomy" class="input text-xs w-32">
        <option value="auto">Auto</option>
        <option value="review_after">Review after</option>
        <option value="review_before">Review before</option>
      </select>
    </div>
    <button class="mark sm" @click="instruct">Apply instruction</button>
    <div v-if="intent" class="mt-4 p-2 border border-line rounded text-xs bg-panel">
      <h4 class="text-xs font-medium text-mute mb-1">Intent</h4>
      <pre class="text-xs overflow-auto">{{ JSON.stringify(intent, null, 2) }}</pre>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import { useStore } from '../store';

const store = useStore();
const S = store;

const text = ref('');
const autonomy = ref('auto');
const intent = ref(null);

const instruct = async () => {
  if (!S.pid || !text.value.trim()) return;
  const result = await store.instruct(text.value, [], autonomy.value as any);
  intent.value = result.intent || null;
  text.value = '';
};
</script>

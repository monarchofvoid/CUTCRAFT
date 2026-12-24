<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Treatment</h3>
    <p class="text-xs text-mute mb-3">Per-project style guidance the AI uses when generating edits.</p>

    <div v-if="loading" class="text-mute text-xs text-center py-4">Loading treatment…</div>
    <div v-else-if="error" class="p-2 border border-red-200 rounded bg-red-50 text-red-700 text-xs">
      {{ error }}
    </div>
    <div v-else class="space-y-3">
      <div class="grid grid-cols-2 gap-3">
        <label class="text-xs block mb-1">Style</label>
        <input v-model="treatment.style" type="text" class="input text-xs w-full" placeholder="e.g. energetic, cinematic" />

        <label class="text-xs block mb-1">Pace</label>
        <select v-model="treatment.pace" class="input text-xs w-full">
          <option value="normal">Normal</option>
          <option value="fast">Fast</option>
          <option value="slow">Slow</option>
        </select>
      </div>

      <div class="grid grid-cols-2 gap-3">
        <label class="text-xs block mb-1">Music mood</label>
        <input v-model="treatment.music_mood" type="text" class="input text-xs w-full" placeholder="e.g. upbeat" />

        <label class="text-xs block mb-1">Caption preset</label>
        <select v-model="treatment.caption_preset" class="input text-xs w-full">
          <option value="pop">Pop</option>
          <option value="clean">Clean</option>
          <option value="boxed">Boxed</option>
          <option value="minimal">Minimal</option>
        </select>
      </div>

      <label class="text-xs block mb-1">Notes</label>
      <textarea v-model="treatment.notes" rows="3" class="input text-xs w-full" placeholder="Free-form guidance…"></textarea>

      <div class="flex gap-2 mt-3">
        <button class="mark sm" @click="save">Save treatment</button>
        <button class="ghost sm" @click="reset">Reset</button>
      </div>
    </div>

    <div v-if="saved" class="mt-2 p-2 border border-green-200 rounded bg-green-50 text-green-700 text-xs">
      Saved.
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
const saved = ref(false);

const treatment = ref({
  style: '',
  pace: 'normal',
  music_mood: '',
  caption_preset: 'pop',
  notes: '',
});

const original = ref<Record<string, any> | null>(null);

watch(() => S.pid, () => { if (S.pid) load(); }, { immediate: true });

async function load() {
  loading.value = true;
  error.value = null;
  try {
    const t = await store.getTreatments();
    if (t) {
      treatment.value = { ...treatment.value, ...t };
      original.value = t as any;
    }
  } catch (e: any) {
    error.value = e?.message || 'Failed to load treatment';
  } finally {
    loading.value = false;
  }
}

async function save() {
  loading.value = true;
  error.value = null;
  saved.value = false;
  try {
    await store.setTreatment(treatment.value);
    original.value = { ...treatment.value };
    saved.value = true;
    setTimeout(() => (saved.value = false), 2000);
  } catch (e: any) {
    error.value = e?.message || 'Failed to save treatment';
  } finally {
    loading.value = false;
  }
}

function reset() {
  if (original.value) {
    treatment.value = { ...(original.value as any) };
  }
  saved.value = false;
  error.value = null;
}
</script>

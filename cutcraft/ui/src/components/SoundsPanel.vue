<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Sounds</h3>
    <div class="mb-4">
      <label class="text-xs block mb-1">Add SFX</label>
      <input v-model="sfxName" type="text" class="input text-xs w-full" placeholder="e.g. whoosh, ding, ambience" />
      <button class="ghost sm mt-2" @click="addSfx">Add</button>
    </div>
    <div class="space-y-2">
      <div v-for="s in sounds" :key="s.id" class="p-2 border border-line rounded flex items-center justify-between text-xs">
        <div>
          <div class="font-medium">{{ (s.asset?.original_filename || s.name) }}</div>
          <div class="text-mute">{{ formatMs(s.start_ms) }} &rarr; {{ formatMs(s.start_ms + s.duration_ms) }}</div>
        </div>
        <button class="ghost sm text-xs danger" @click="remove(s.id)">Remove</button>
      </div>
      <div v-if="sounds.length === 0" class="text-mute text-xs text-center py-4">No sounds added yet.</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { useStore } from '../store';
import { op } from '../utils';
import { Player } from '../player';

const store = useStore();
const S = store;

const sfxName = ref('');

const sounds = computed(() => S.pd?.plan?.sounds || []);

const addSfx = async () => {
  if (!S.pid || !sfxName.value.trim()) return;
  const asset = await store.uploadSfx(sfxName.value.trim());
  await op('add_sound', { asset_id: asset.asset_id, start_ms: Math.round(Player.t) });
  sfxName.value = '';
};

const remove = async (id: string) => {
  await op('remove_sound', { sound_id: id });
};

const formatMs = (ms: number) => {
  if (!ms) return '0:00';
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
};
</script>

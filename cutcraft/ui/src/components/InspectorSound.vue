<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Sound</h3>
    <div class="grid grid-cols-2 gap-2 mb-3">
      <label class="text-xs">Start (s)</label>
      <input type="number" v-model.number="startMs" step="0.05" class="input text-xs" />
      <label class="text-xs">Duration (s)</label>
      <input type="number" v-model.number="durMs" step="0.05" class="input text-xs" />
    </div>
    <div class="grid grid-cols-2 gap-2 mb-3">
      <label class="text-xs">Gain (dB)</label>
      <input type="number" v-model.number="gain" step="0.5" class="input text-xs" />
      <label class="text-xs">Fade In (ms)</label>
      <input type="number" v-model.number="fadeIn" step="50" class="input text-xs" />
    </div>
    <div class="grid grid-cols-2 gap-2 mb-3">
      <label class="text-xs">Fade Out (ms)</label>
      <input type="number" v-model.number="fadeOut" step="50" class="input text-xs" />
      <label class="text-xs">Loop</label>
      <input type="checkbox" v-model="loop" class="accent-red-600" />
    </div>
    <div class="flex items-center gap-2 mt-3">
      <button class="ghost sm flex-1" @click="toggleMute">{{ muted ? 'Unmute' : 'Mute' }}</button>
      <button class="ghost sm danger flex-1" @click="deleteSound">Delete</button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useStore } from '../store';
import { op } from '../utils';

const store = useStore();
const S = store;

const sel = computed(() => S.sel);
const snd = computed(() => sel.value?.type === 'sound' ? S.pd?.plan?.sounds.find((x: any) => x.id === sel.value?.id) : null);

const startMs = computed({
  get: () => snd.value ? snd.value.start_ms / 1000 : 0,
  set: (v) => op('update_sound', { sound_id: snd.value.id, start_ms: Math.round(v * 1000) }),
});

const durMs = computed({
  get: () => snd.value ? snd.value.duration_ms / 1000 : 0,
  set: (v) => op('update_sound', { sound_id: snd.value.id, duration_ms: Math.round(v * 1000) }),
});

const gain = computed({
  get: () => snd.value ? snd.value.gain_db : 0,
  set: (v) => op('update_sound', { sound_id: snd.value.id, gain_db: v }),
});

const fadeIn = computed({
  get: () => snd.value ? snd.value.fade_in_ms / 1000 : 0,
  set: (v) => op('update_sound', { sound_id: snd.value.id, fade_in_ms: Math.round(v * 1000) }),
});

const fadeOut = computed({
  get: () => snd.value ? snd.value.fade_out_ms / 1000 : 0,
  set: (v) => op('update_sound', { sound_id: snd.value.id, fade_out_ms: Math.round(v * 1000) }),
});

const loop = computed({
  get: () => snd.value ? snd.value.loop : false,
  set: (v) => op('update_sound', { sound_id: snd.value.id, loop: v }),
});

const muted = computed({
  get: () => snd.value ? snd.value.muted : false,
  set: (v) => op('update_sound', { sound_id: snd.value.id, muted: v }),
});

function toggleMute() {
  muted.value = !muted.value;
}

function deleteSound() {
  const s = snd.value;
  if (!s || !confirm('Delete this sound?')) return;
  op('remove_sound', { sound_id: s.id });
}
</script>
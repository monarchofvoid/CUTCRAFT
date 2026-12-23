<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Clip <span class="muted small">{{ clip?.role }}</span></h3>
    <details open class="mb-3">
      <summary class="text-xs font-medium text-mute cursor-pointer">Timing</summary>
      <div class="grid grid-cols-2 gap-2 mb-3">
        <label class="text-xs">In (s)</label>
        <input type="number" v-model.number="inMs" step="0.05" class="input text-xs" />
        <label class="text-xs">Out (s)</label>
        <input type="number" v-model.number="outMs" step="0.05" class="input text-xs" />
      </div>
      <div class="grid grid-cols-2 gap-2 mb-2">
        <label class="text-xs">Speed</label>
        <select v-model="speed" class="input text-xs">
          <option value="0.5">0.5×</option>
          <option value="0.75">0.75×</option>
          <option value="1">1×</option>
          <option value="1.25">1.25×</option>
          <option value="1.5">1.5×</option>
          <option value="2">2×</option>
        </select>
      </div>
    </details>
    <details open class="mb-3">
      <summary class="text-xs font-medium text-mute cursor-pointer">Framing</summary>
      <div class="grid grid-cols-2 gap-2 mb-3">
        <label class="text-xs">Focus X</label>
        <input type="range" v-model="cropFocusX" min="0" max="1" step="0.01" class="w-full accent-red-600" />
        <label class="text-xs">Focus Y</label>
        <input type="range" v-model="fy" min="0" max="1" step="0.01" class="w-full accent-red-600" />
        <label class="text-xs">Zoom</label>
        <input type="number" v-model.number="cropZoom" step="0.05" class="input text-xs" />
      </div>
    </details>
    <details open class="mb-3">
      <summary class="text-xs font-medium text-mute cursor-pointer">Audio</summary>
      <div class="grid grid-cols-2 gap-2 mb-3">
        <label class="text-xs">Gain (dB)</label>
        <input type="number" v-model.number="gain" step="0.5" class="input text-xs" />
        <label class="text-xs">Effect</label>
        <select v-model="fx" class="input text-xs">
          <option value="none">None</option>
          <option value="clean_voice">Clean voice</option>
          <option value="podcast">Podcast</option>
          <option value="radio">Radio</option>
          <option value="warm">Warm</option>
          <option value="deess">De-ess</option>
        </select>
      </div>
      <div class="flex items-center gap-2 mt-2">
        <label class="text-xs flex items-center gap-1">
          <input type="checkbox" v-model="muted" /> Mute
        </label>
        <label class="text-xs flex items-center gap-1">
          <input type="checkbox" v-model="locked" /> Locked
        </label>
      </div>
    </details>
    <details open class="mb-3">
      <summary class="text-xs font-medium text-mute cursor-pointer">Color</summary>
      <div class="grid grid-cols-2 gap-2 mb-3">
        <label class="text-xs">LUT intensity</label>
        <input type="range" v-model="lutIntensity" min="0" max="1" step="0.05" class="w-full accent-red-600" />
        <label class="text-xs">Exposure</label>
        <input type="number" v-model.number="exposure" step="0.1" class="input text-xs" />
      </div>
    </details>
    <div class="mt-3 flex gap-2">
      <button class="ghost sm flex-1" @click="splitAtPlayhead">Split at playhead</button>
      <button class="ghost sm danger flex-1" @click="deleteClip">Delete</button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useStore } from '../store';
import { op } from '../utils';
import { Player } from '../player';

const store = useStore();
const S = store;

const sel = computed(() => S.sel);
const clip = computed(() => sel.value?.type === 'clip' ? S.pd?.plan?.clips.find((c: any) => c.id === sel.value?.id) : null);

const inMs = computed({
  get: () => clip.value ? clip.value.src_in_ms / 1000 : 0,
  set: (v) => op('set_speed', { clip_id: clip.value.id, speed: clip.value.speed }).then(() => {}),
});

const outMs = computed({
  get: () => clip.value ? clip.value.src_out_ms / 1000 : 0,
  set: (v) => op('set_speed', { clip_id: clip.value.id, speed: clip.value.speed }),
});

const speed = computed({
  get: () => clip.value ? clip.value.speed : 1,
  set: (v) => op('set_speed', { clip_id: clip.value.id, speed: v }),
});

const fx = computed({
  get: () => clip.value ? clip.value.fx : 'none',
  set: (v) => op('set_clip_audio', { clip_id: clip.value.id, fx: v }),
});

const gain = computed({
  get: () => clip.value ? clip.value.gain_db : 0,
  set: (v) => op('set_clip_audio', { clip_id: clip.value.id, gain_db: v }),
});

const fxv = computed({
  get: () => clip.value ? clip.value.fx : 'none',
  set: (v) => op('set_clip_audio', { clip_id: clip.value.id, fx: v }),
});

const fi = computed({
  get: () => clip.value ? clip.value.fade_in_ms / 1000 : 0,
  set: (v) => op('set_clip_audio', { clip_id: clip.value.id, fade_in_ms: Math.round(v * 1000) }),
});

const fo = computed({
  get: () => clip.value ? clip.value.fade_out_ms / 1000 : 0,
  set: (v) => op('set_clip_audio', { clip_id: clip.value.id, fade_out_ms: Math.round(v * 1000) }),
});

const muted = computed({
  get: () => clip.value ? clip.value.muted : false,
  set: (v) => op('set_clip_audio', { clip_id: clip.value.id, muted: v }),
});

const locked = computed({
  get: () => clip.value ? clip.value.locked : false,
  set: (v) => op('lock_clip', { clip_id: clip.value.id, locked: v }),
});

const cropFocusX = computed({
  get: () => clip.value ? clip.value.crop.focus_x : 0.5,
  set: (v) => op('set_crop', { clip_id: clip.value.id, focus_x: v }),
});

const cropZoom = computed({
  get: () => clip.value ? clip.value.crop.zoom : 1,
  set: (v) => op('set_crop', { clip_id: clip.value.id, zoom: v }),
});

const cropMode = computed({
  get: () => clip.value ? clip.value.crop.mode : 'fill',
  set: (v) => op('set_crop', { clip_id: clip.value.id, mode: v }),
});

const fy = computed({
  get: () => clip.value ? clip.value.crop.focus_y : 0.5,
  set: (v) => op('set_crop', { clip_id: clip.value.id, focus_y: v }),
});

const lutIntensity = computed({
  get: () => clip.value ? clip.value.lut_intensity : 0,
  set: (v) => op('set_color', { clip_id: clip.value.id, lut_intensity: Math.round(v * 100) / 100 }),
});

const exposure = computed({
  get: () => clip.value ? clip.value.exposure : 0,
  set: (v) => op('set_color', { clip_id: clip.value.id, exposure: v }),
});

function splitAtPlayhead() {
  const c = clip.value;
  if (!c) return;
  const src = Math.round(Player.t);
  op('split_clip', { clip_id: c.id, at_src_ms: src });
}

function deleteClip() {
  const c = clip.value;
  if (!c || !confirm('Delete this clip?')) return;
  op('delete_clip', { clip_id: c.id });
}
</script>
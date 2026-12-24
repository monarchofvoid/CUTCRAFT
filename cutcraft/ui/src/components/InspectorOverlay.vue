<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Caption / Overlay</h3>
    <div class="grid grid-cols-2 gap-2 mb-3">
      <label class="text-xs">Text</label>
      <input type="text" v-model="text" class="input text-xs" />
      <label class="text-xs">Kind</label>
      <select v-model="kind" class="input text-xs">
        <option value="title">Title</option>
        <option value="lower_third">Lower third</option>
        <option value="callout">Callout</option>
        <option value="progress_bar">Progress bar</option>
        <option value="logo">Logo</option>
        <option value="sticker">Sticker</option>
        <option value="end_card">End card</option>
      </select>
    </div>
    <div class="grid grid-cols-2 gap-2 mb-3">
      <label class="text-xs">Start (s)</label>
      <input type="number" v-model.number="startMs" step="0.05" class="input text-xs" />
      <label class="text-xs">Duration (s)</label>
      <input type="number" v-model.number="durMs" step="0.05" class="input text-xs" />
    </div>
    <div class="grid grid-cols-2 gap-2 mb-3">
      <label class="text-xs">Size (px)</label>
      <input type="number" v-model.number="size" step="2" class="input text-xs" />
      <label class="text-xs">Position</label>
      <select v-model="position" class="input text-xs">
        <option value="top">Top</option>
        <option value="center">Center</option>
        <option value="bottom">Bottom</option>
      </select>
    </div>
    <div class="grid grid-cols-2 gap-2 mb-3">
      <label class="text-xs">Color</label>
      <input type="color" v-model="color" class="w-8 h-6" />
      <label class="text-xs">Animation</label>
      <select v-model="animation" class="input text-xs">
        <option value="fade">Fade</option>
        <option value="pop">Pop</option>
        <option value="none">None</option>
      </select>
    </div>
    <div class="flex gap-2 mt-3">
      <button class="ghost sm flex-1" @click="save">Save</button>
      <button class="ghost sm danger flex-1" @click="deleteOverlay">Delete</button>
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
const ov = computed(() => sel.value?.type === 'overlay' ? S.pd?.plan?.overlays.find((x: any) => x.id === sel.value?.id) : null);

const text = computed({
  get: () => ov.value ? ov.value.text : '',
  set: (v) => op('update_overlay', { overlay_id: ov.value.id, text: v }),
});

const kind = computed({
  get: () => ov.value ? ov.value.kind : 'title',
  set: (v) => op('update_overlay', { overlay_id: ov.value.id, kind: v }),
});

const startMs = computed({
  get: () => ov.value ? ov.value.start_ms / 1000 : 0,
  set: (v) => op('update_overlay', { overlay_id: ov.value.id, start_ms: Math.round(v * 1000) }),
});

const durMs = computed({
  get: () => ov.value ? (ov.value.end_ms - ov.value.start_ms) / 1000 : 0,
  set: (v) => op('update_overlay', { overlay_id: ov.value.id, end_ms: ov.value.start_ms + Math.round(v * 1000) }),
});

const size = computed({
  get: () => ov.value ? ov.value.size : 0,
  set: (v) => op('update_overlay', { overlay_id: ov.value.id, size: Math.round(v) }),
});

const position = computed({
  get: () => ov.value ? ov.value.position : 'top',
  set: (v) => op('update_overlay', { overlay_id: ov.value.id, position: v }),
});

const color = computed({
  get: () => ov.value ? ov.value.color : '#FFFFFF',
  set: (v) => op('update_overlay', { overlay_id: ov.value.id, color: v }),
});

const animation = computed({
  get: () => ov.value ? ov.value.animation : 'fade',
  set: (v) => op('update_overlay', { overlay_id: ov.value.id, animation: v }),
});

function save() {
  // Already handled by watchers
}

function deleteOverlay() {
  const o = ov.value;
  if (!o || !confirm('Delete this overlay?')) return;
  op('remove_overlay', { overlay_id: o.id });
}
</script>
<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Captions</h3>
    <div class="grid grid-cols-2 gap-2 mb-3">
      <label class="text-xs">Enabled</label>
      <input type="checkbox" v-model="enabled" class="accent-red-600" />
      <label class="text-xs">Preset</label>
      <select v-model="preset" class="input text-xs">
        <option value="pop">Pop</option>
        <option value="clean">Clean</option>
        <option value="boxed">Boxed</option>
        <option value="minimal">Minimal</option>
      </select>
    </div>
    <div class="grid grid-cols-2 gap-2 mb-3">
      <label class="text-xs">Position</label>
      <select v-model="position" class="input text-xs">
        <option value="bottom">Bottom</option>
        <option value="center">Center</option>
        <option value="top">Top</option>
      </select>
      <label class="text-xs">Size</label>
      <input type="number" v-model.number="size" step="2" class="input text-xs" />
    </div>
    <div class="grid grid-cols-2 gap-2 mb-3">
      <label class="text-xs">Words per caption</label>
      <input type="number" v-model.number="maxWords" step="1" class="input text-xs" />
      <label class="text-xs">Color</label>
      <input type="color" v-model="color" class="w-8 h-6" />
    </div>
    <div class="grid grid-cols-2 gap-2 mb-3">
      <label class="text-xs">Highlight</label>
      <input type="color" v-model="highlight" class="w-8 h-6" />
      <label class="text-xs">Words per line</label>
      <input type="number" v-model.number="maxWordsLine" step="1" class="input text-xs" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useStore } from '../store';
import { op } from '../utils';

const store = useStore();
const S = store;

const cp = computed(() => S.pd?.plan?.captions);

const enabled = computed({
  get: () => cp.value ? cp.value.enabled : false,
  set: (v) => op('set_caption_style', { enabled: v }),
});

const preset = computed({
  get: () => cp.value ? cp.value.preset : 'pop',
  set: (v) => op('set_caption_style', { preset: v }),
});

const position = computed({
  get: () => cp.value ? cp.value.position : 'bottom',
  set: (v) => op('set_caption_style', { position: v }),
});

const size = computed({
  get: () => cp.value ? cp.value.size : 84,
  set: (v) => op('set_caption_style', { size: Math.round(v) }),
});

const color = computed({
  get: () => cp.value ? cp.value.color : '#FFFFFF',
  set: (v) => op('set_caption_style', { color: v }),
});

const highlight = computed({
  get: () => cp.value ? cp.value.highlight : '#FFD400',
  set: (v) => op('set_caption_style', { highlight: v }),
});

const maxWords = computed({
  get: () => cp.value ? cp.value.max_words : 6,
  set: (v) => op('set_caption_style', { max_words: Math.round(v) }),
});

const maxWordsLine = computed({
  get: () => cp.value ? cp.value.max_words_per_line : 4,
  set: (v) => op('set_caption_style', { max_words_per_line: Math.round(v) }),
});
</script>
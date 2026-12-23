<template>
  <div id="tlScroll" class="flex-1 overflow-auto relative">
    <div id="tlInner" class="relative" ref="tlInner"></div>
    <div id="playhead" class="absolute top-0 bottom-0 w-[2px] bg-red-600 z-10 pointer-events-none"></div>
    <div id="dropline" class="absolute top-0 bottom-0 w-[1px] bg-yellow-500 z-5 pointer-events-none hidden"></div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, computed } from 'vue';
import { useStore } from '../store';
import { layoutPlan, TL } from '../utils';
import { bus } from '../bus';

const store = useStore();
const S = store;
const tlInner = ref<HTMLElement | null>(null);

const props = defineProps({
  playing: { type: Boolean, default: false },
});

const placed = computed(() => {
  const p = S.pd?.plan;
  if (!p || !p.clips) return [];
  return layoutPlan(p);
});

onMounted(() => {
  const root = tlInner.value;
  if (!root) return;

  root.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    const target = e.target as HTMLElement | null;
    const it = target?.closest('.it') as HTMLElement | null;
    if (!it) { S.setSel(null); return; }
    e.preventDefault();
    const type = it.dataset.type;
    const id = it.dataset.id;
    if (type && id) S.setSel({ type: type as any, id });
  });
});

bus.on('plan', () => {
  // Re-render triggered by store change
});
</script>

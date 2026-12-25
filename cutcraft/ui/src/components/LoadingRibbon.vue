<template>
  <div class="ribbon-load" role="status" aria-label="Loading">
    <CutCraftMark :size="46" class="ribbon-mark" />
    <div class="ribbon-strip" aria-hidden="true"><div class="ribbon-track"></div></div>
    <div class="ribbon-label">{{ label }}</div>
    <div v-if="stages.length" class="ribbon-stages" aria-hidden="true">
      <span v-for="(s, i) in stages" :key="s" class="ribbon-stage" :class="{ on: i === activeStage }">{{ s }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue';
import CutCraftMark from './brand/CutCraftMark.vue';

const props = withDefaults(defineProps<{ label?: string; stages?: string[] }>(), {
  label: 'Loading studio',
  stages: () => [],
});
const activeStage = ref(0);
let timer: ReturnType<typeof setInterval> | undefined;
onMounted(() => {
  if (!props.stages.length || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  timer = setInterval(() => { activeStage.value = (activeStage.value + 1) % props.stages.length; }, 1100);
});
onUnmounted(() => { if (timer) clearInterval(timer); });
</script>

<style scoped>
.ribbon-load { display: flex; flex-direction: column; align-items: center; gap: 14px; padding: 24px; }
.ribbon-mark { animation: ribbonBob 2.2s ease-in-out infinite; }
.ribbon-mark :deep(.mark-tape) { animation: tapePulse 2.2s ease-in-out infinite; }
@keyframes ribbonBob { 50% { transform: translateY(-4px); } }
@keyframes tapePulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.45; } }
.ribbon-strip {
  width: min(520px, 82vw); height: 46px; border-radius: 8px; overflow: hidden;
  border: 1px solid var(--line); position: relative;
  mask-image: linear-gradient(90deg, transparent, #000 12%, #000 88%, transparent);
  -webkit-mask-image: linear-gradient(90deg, transparent, #000 12%, #000 88%, transparent);
}
.ribbon-track {
  position: absolute; inset: 0; width: calc(100% + 192px);
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='64' height='46'%3E%3Crect width='64' height='46' fill='%23191a1f'/%3E%3Crect y='0' width='64' height='9' fill='%2326272f'/%3E%3Crect y='37' width='64' height='9' fill='%2326272f'/%3E%3Crect x='10' y='1' width='18' height='7' rx='2' fill='%230b0b0e'/%3E%3Crect x='42' y='1' width='18' height='7' rx='2' fill='%230b0b0e'/%3E%3Crect x='10' y='38' width='18' height='7' rx='2' fill='%230b0b0e'/%3E%3Crect x='42' y='38' width='18' height='7' rx='2' fill='%230b0b0e'/%3E%3Crect y='22' width='64' height='2' fill='%23f5c542' fill-opacity='0.45'/%3E%3C/svg%3E");
  background-repeat: repeat-x;
  background-size: 64px 46px;
  animation: ribbonScroll 1.5s linear infinite;
}
@keyframes ribbonScroll { to { background-position-x: -192px; } }
.ribbon-label { font-weight: 700; font-size: 15px; letter-spacing: 0.04em; color: var(--text); }
.ribbon-stages { display: flex; gap: 6px; flex-wrap: wrap; justify-content: center; }
.ribbon-stage {
  font-family: var(--font-mono); font-size: 10.5px; padding: 4px 9px; border-radius: 999px;
  border: 1px solid var(--line); color: var(--text-mute);
  transition: color var(--dur-fast) var(--ease-out), border-color var(--dur-fast) var(--ease-out), background var(--dur-fast) var(--ease-out);
}
.ribbon-stage.on { color: var(--agent); border-color: rgba(98,199,217,0.55); background: rgba(98,199,217,0.1); }
@media (prefers-reduced-motion: reduce) {
  .ribbon-mark, .ribbon-mark :deep(.mark-tape), .ribbon-track { animation: none; }
}
</style>

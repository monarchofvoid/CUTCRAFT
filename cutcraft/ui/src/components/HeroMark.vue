<template>
  <div class="hero-mark" :style="{ width: size + 'px', height: size + 'px' }" aria-hidden="true">
    <svg viewBox="0 0 64 64" :width="size" :height="size">
      <line class="guide g-top" x1="32" y1="18" x2="22" y2="6" />
      <line class="guide g-tape" x1="15" y1="38" x2="4" y2="49" />
      <line class="guide g-bot" x1="32" y1="46" x2="42" y2="58" />
      <path class="blade p-top" d="M56 8H20L8 20V44L22 30V26L26 22H56Z" />
      <path class="tape p-tape" d="M8 44L22 30V36L11 47Z" />
      <path class="blade p-bot" d="M11 47L20 56H56V42H26L22 38V36Z" />
      <circle class="dot" cx="32" cy="18" r="1.1" />
      <circle class="dot tape-dot" cx="15" cy="38" r="1.1" />
      <circle class="dot" cx="32" cy="46" r="1.1" />
    </svg>
    <span class="hero-shadow"></span>
  </div>
</template>

<script setup lang="ts">
withDefaults(defineProps<{ size?: number }>(), { size: 88 });
</script>

<style scoped>
.hero-mark { position: relative; flex: none; }
.hero-mark svg { overflow: visible; display: block; }
.hero-mark .blade { fill: var(--text); }
.hero-mark .tape { fill: var(--you); }
.hero-mark .guide { stroke: var(--text-mute); stroke-width: 0.7; stroke-dasharray: 2.4 2; opacity: var(--guide-o, 0.4); }
.hero-mark .dot { fill: var(--text-mute); }
.hero-mark .dot.tape-dot { fill: var(--you); }
.hero-shadow {
  position: absolute; left: 12%; right: 12%; bottom: -9%; height: 12px; border-radius: 50%;
  background: radial-gradient(closest-side, rgba(0,0,0,0.5), transparent);
  animation: shadowBreathe 7s ease-in-out infinite alternate;
}
@keyframes shadowBreathe { from { transform: scaleX(1); opacity: 0.9; } to { transform: scaleX(1.12); opacity: 0.55; } }
.hero-mark .p-top { animation: explodeTop 7s ease-in-out infinite alternate; }
.hero-mark .p-tape { animation: explodeTape 7s ease-in-out infinite alternate; }
.hero-mark .p-bot { animation: explodeBot 7s ease-in-out infinite alternate; }
.hero-mark .guide { animation: guidePulse 7s ease-in-out infinite alternate; }
@keyframes explodeTop { from { transform: translate(1.2px, -1.2px); } to { transform: translate(-3.4px, -5px); } }
@keyframes explodeTape { from { transform: translate(1.6px, 1.6px); } to { transform: translate(-5px, 5px); } }
@keyframes explodeBot { from { transform: translate(-1.2px, 1.2px); } to { transform: translate(3.4px, 5px); } }
@keyframes guidePulse { from { opacity: 0.12; } to { opacity: 0.55; } }
@media (prefers-reduced-motion: reduce) {
  .hero-mark .p-top, .hero-mark .p-tape, .hero-mark .p-bot, .hero-mark .guide, .hero-shadow { animation: none; }
}
</style>

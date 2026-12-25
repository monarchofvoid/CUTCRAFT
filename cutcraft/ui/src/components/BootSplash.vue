<template>
  <div v-if="visible" class="boot" :class="{ done: leaving, instant: reduced }" role="img" aria-label="CutCraft loading" @click="finish">
    <div class="boot-markwrap">
      <svg class="boot-mark" viewBox="0 0 64 64" width="112" height="112" aria-hidden="true">
        <path class="piece tape" d="M8 44L22 30V36L11 47Z" />
        <path class="piece blade" d="M56 8H20L8 20V44L22 30V26L26 22H56Z" />
        <path class="piece blade" d="M11 47L20 56H56V42H26L22 38V36Z" />
      </svg>
      <span class="ripple r1"></span>
      <span class="ripple r2"></span>
      <span class="ripple r3"></span>
      <span class="sweep"></span>
    </div>
    <div class="boot-word" aria-hidden="true">
      <span v-for="(ch, i) in letters" :key="i" :style="{ animationDelay: `${1680 + i * 42}ms` }">{{ ch }}</span>
    </div>
    <div class="boot-tag">THE AI EDITING STUDIO</div>
    <div class="boot-hint">Click to skip</div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue';

const emit = defineEmits<{ done: [] }>();
const visible = ref(true);
const leaving = ref(false);
const reduced = typeof matchMedia !== 'undefined' && matchMedia('(prefers-reduced-motion: reduce)').matches;
const letters = 'CUTCRAFT'.split('');
let timer: ReturnType<typeof setTimeout> | undefined;
let finished = false;

function finish() {
  if (finished) return;
  finished = true;
  leaving.value = true;
  try { sessionStorage.setItem('cc-booted', '1'); } catch { /* private mode */ }
  setTimeout(() => { visible.value = false; emit('done'); }, reduced ? 30 : 330);
}
function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape' || e.key === 'Enter' || e.key === ' ') finish();
}
onMounted(() => {
  let booted = false;
  try { booted = !!sessionStorage.getItem('cc-booted'); } catch { /* ignore */ }
  if (booted) {
    visible.value = false;
    emit('done');
    return;
  }
  timer = setTimeout(finish, reduced ? 60 : 2650);
  addEventListener('keydown', onKey);
});
onUnmounted(() => {
  if (timer) clearTimeout(timer);
  removeEventListener('keydown', onKey);
});
</script>

<style scoped>
.boot {
  position: fixed; inset: 0; z-index: 100; cursor: pointer;
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 18px;
  background:
    radial-gradient(900px 480px at 12% -10%, rgba(245, 197, 66, 0.07), transparent 62%),
    radial-gradient(900px 520px at 88% 112%, rgba(98, 199, 217, 0.06), transparent 62%),
    #0b0b0e;
  transition: opacity 330ms var(--ease-out);
}
.boot::before {
  content: ""; position: absolute; inset: 0; pointer-events: none;
  background:
    repeating-linear-gradient(0deg, rgba(255,255,255,0.035) 0 1px, transparent 1px 32px),
    repeating-linear-gradient(90deg, rgba(255,255,255,0.035) 0 1px, transparent 1px 32px);
}
.boot.done { opacity: 0; pointer-events: none; }
.boot-markwrap { position: relative; width: min(112px, 34vw); height: min(112px, 34vw); }
.boot-mark { width: 100%; height: 100%; filter: drop-shadow(0.12em 0.16em 0 rgba(0,0,0,0.4)); overflow: visible; }
.boot-mark .blade { fill: var(--text); }
.boot-mark .tape { fill: var(--you); }
.boot.instant .piece, .boot.instant .ripple, .boot.instant .sweep, .boot.instant .boot-word span, .boot.instant .boot-tag { animation: none !important; opacity: 1 !important; transform: none !important; }
.piece.tape { animation: tapeIn 620ms cubic-bezier(0.16, 1, 0.3, 1) 250ms backwards; }
.piece.blade:nth-of-type(2) { animation: topIn 700ms cubic-bezier(0.16, 1, 0.3, 1) 550ms backwards; }
.piece.blade:nth-of-type(3) { animation: botIn 700ms cubic-bezier(0.16, 1, 0.3, 1) 850ms backwards; }
@keyframes tapeIn { from { transform: translate(-46px, 34px) rotate(-14deg); opacity: 0; } }
@keyframes topIn { from { transform: translate(-38px, 36px) rotate(6deg); opacity: 0; } }
@keyframes botIn { from { transform: translate(38px, -36px) rotate(-5deg); opacity: 0; } }
.ripple {
  position: absolute; left: 50%; top: 50%; width: 30px; height: 30px; margin: -15px 0 0 -15px;
  border-radius: 50%; border: 2px solid var(--you); opacity: 0; pointer-events: none;
}
.ripple.r1 { animation: ripple 600ms ease-out 850ms backwards; }
.ripple.r2 { animation: ripple 600ms ease-out 1250ms backwards; }
.ripple.r3 { animation: ripple 600ms ease-out 1550ms backwards; }
@keyframes ripple { 0% { transform: scale(0.4); opacity: 0.8; } 100% { transform: scale(3.2); opacity: 0; } }
.sweep {
  position: absolute; top: -8%; bottom: -8%; width: 2px; left: -6%; opacity: 0; pointer-events: none;
  background: var(--you); box-shadow: 0 0 12px rgba(245,197,66,0.7);
  animation: sweepX 560ms cubic-bezier(0.4, 0, 0.2, 1) 1700ms backwards;
}
@keyframes sweepX { 0% { left: -6%; opacity: 0; } 15% { opacity: 1; } 85% { opacity: 1; } 100% { left: 104%; opacity: 0; } }
.boot-word { display: flex; font-weight: 800; font-size: clamp(30px, 6vw, 52px); letter-spacing: 0.14em; line-height: 1; }
.boot-word span { display: inline-block; opacity: 0; animation: letterIn 420ms cubic-bezier(0.34, 1.4, 0.64, 1) forwards; }
@keyframes letterIn { from { opacity: 0; transform: translateY(22px); } to { opacity: 1; transform: none; } }
.boot-tag { font-size: 12px; letter-spacing: 0.32em; text-transform: uppercase; color: var(--text-mute); opacity: 0; animation: tagIn 500ms var(--ease-out) 2150ms forwards; }
@keyframes tagIn { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }
.boot-hint { position: absolute; bottom: 20px; font-size: 11px; letter-spacing: 0.18em; text-transform: uppercase; color: var(--text-mute); opacity: 0; animation: tagIn 400ms ease-out 900ms forwards; }
</style>

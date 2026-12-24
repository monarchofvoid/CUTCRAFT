<template>
  <svg :width="size" :height="size" viewBox="0 0 64 64" role="img" aria-label="CutCraft" class="cutcraft-mark" :class="{ mono }">
    <path class="mark-main" d="M56 8H20L8 20V44L22 30V26L26 22H56Z" />
    <path v-if="!mono" class="mark-tape" d="M8 44L22 30V36L11 47Z" />
    <path class="mark-main" d="M11 47L20 56H56V42H26L22 38V36Z" />
  </svg>
</template>

<script setup lang="ts">
withDefaults(defineProps<{ size?: number | string; mono?: boolean }>(), { size: 24, mono: false });
</script>

<style scoped>
.cutcraft-mark .mark-main { fill: var(--text); }
.cutcraft-mark .mark-tape { fill: var(--you); }
.cutcraft-mark.mono .mark-main { fill: currentColor; }
</style>

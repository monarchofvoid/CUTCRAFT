<template>
  <div class="editor-shell h-full flex flex-col">
    <BootSplash v-if="showSplash" @done="showSplash = false" />
    <router-view v-slot="{ Component }">
      <transition name="fade" mode="out-in">
        <component :is="Component" class="flex-1" />
      </transition>
    </router-view>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import BootSplash from './components/BootSplash.vue';

const showSplash = ref(true);
</script>

<style>
.fade-enter-active, .fade-leave-active { transition: opacity var(--dur-med) var(--ease-out); }
.fade-enter-from, .fade-leave-to { opacity: 0; }
@media (prefers-reduced-motion: reduce) {
  .fade-enter-active, .fade-leave-active { transition: none; }
}
</style>

<template>
  <div class="editor-shell h-full flex flex-col">
    <router-view v-slot="{ Component }">
      <transition name="fade" mode="out-in">
        <component :is="Component" class="flex-1" />
      </transition>
    </router-view>
  </div>
</template>

<script setup lang="ts">
import { useStore } from './store';
import { bus } from './bus';

window.store = useStore();
window.bus = bus;
</script>
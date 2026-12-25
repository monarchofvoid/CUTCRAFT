<template>
  <article class="glass-card project-card rounded-[10px] border border-line overflow-hidden flex flex-col cursor-pointer" @click="onCardClick">
    <div class="poster relative aspect-video overflow-hidden" style="background: var(--glass-inset)">
      <img v-if="thumbSrc" :src="thumbSrc" :alt="project.name" class="absolute inset-0 w-full h-full object-cover poster-img" loading="lazy" />
      <div v-else class="absolute inset-0 flex flex-col items-center justify-center gap-2 poster-fallback">
        <CutCraftMark :size="36" mono />
        <span class="text-[11px]" style="color: var(--text-mute)">No preview yet</span>
      </div>
      <div class="poster-scrim"></div>
      <span v-if="project.status === 'exported'" class="chip ok absolute top-2 left-2 z-10">Exported</span>
      <span class="chip absolute bottom-2 right-2 z-10">{{ fmtMs(project.footage_ms || project.plan_ms || 0) }}</span>
      <span v-if="project.aspect" class="absolute bottom-2 left-2 text-[11px] z-10" style="color: var(--text-mute)">{{ project.aspect }}</span>
    </div>

    <div class="p-3 flex flex-col gap-2 flex-1">
      <template v-if="renaming">
        <input v-model="renameText" type="text" maxlength="80" class="input text-sm w-full" aria-label="Project name" @click.stop @keydown.enter="saveRename" @keydown.esc="renaming = false" />
        <div class="flex gap-2">
          <button class="mark sm flex-1" @click.stop="saveRename">Save name</button>
          <button class="ghost sm flex-1" @click.stop="renaming = false">Cancel</button>
        </div>
      </template>
      <template v-else-if="armed">
        <div class="text-xs font-medium truncate" :title="project.name">{{ project.name }}</div>
        <div class="text-xs" style="color: var(--text-mute)">Delete this project permanently?</div>
        <div class="flex gap-2">
          <button class="ghost sm danger flex-1" @click.stop="confirmDelete">Confirm delete</button>
          <button class="ghost sm flex-1" @click.stop="armed = false">Keep</button>
        </div>
      </template>
      <template v-else>
        <div class="font-medium text-sm truncate" :title="project.name">{{ project.name }}</div>
        <div class="text-xs flex justify-between gap-2" style="color: var(--text-mute)">
          <span>{{ dupName ? fmtDateTime(project.updated || project.created) : fmtDate(project.updated || project.created) }}</span>
          <span>{{ project.footage || 0 }} footage · {{ project.clips || 0 }} clip{{ project.clips !== 1 ? 's' : '' }}</span>
        </div>
        <div class="flex gap-2 mt-auto pt-1 items-center">
          <button class="mark sm flex-1" @click.stop="emit('open', project)">Open</button>
          <button class="ghost sm flex-1" @click.stop="emit('duplicate', project)">Duplicate</button>
          <button class="ghost sm iconact" title="Rename" aria-label="Rename project" @click.stop="startRename"><Pencil :size="14" /></button>
          <button class="ghost sm danger iconact" title="Delete" aria-label="Delete project" @click.stop="armed = true"><Trash2 :size="14" /></button>
        </div>
      </template>
    </div>
  </article>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { Pencil, Trash2 } from '@lucide/vue';
import CutCraftMark from './brand/CutCraftMark.vue';

const props = withDefaults(defineProps<{ project: any; dupName?: boolean }>(), { dupName: false });
const emit = defineEmits<{
  open: [project: any];
  duplicate: [project: any];
  rename: [name: string, project: any];
  delete: [project: any];
}>();

const renaming = ref(false);
const renameText = ref('');
const armed = ref(false);

const thumbSrc = computed(() => {
  const t = props.project?.thumb;
  return t ? `/media/${props.project.id}/${t}` : null;
});

function onCardClick() {
  if (renaming.value || armed.value) return;
  emit('open', props.project);
}
function startRename() {
  renameText.value = props.project?.name || '';
  renaming.value = true;
  armed.value = false;
}
function saveRename() {
  const name = renameText.value.trim();
  renaming.value = false;
  if (name && name !== props.project?.name) emit('rename', name, props.project);
}
function confirmDelete() {
  armed.value = false;
  emit('delete', props.project);
}

function fmtMs(ms: number) {
  if (!ms) return '0:00';
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}
function fmtDate(ts: number | null | undefined) {
  if (!ts) return '';
  return new Date(ts * 1000).toLocaleDateString([], { month: 'short', day: 'numeric', year: '2-digit' });
}
function fmtDateTime(ts: number | null | undefined) {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  return `${d.toLocaleDateString([], { month: 'short', day: 'numeric' })} ${d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
}
</script>

<style scoped>
.project-card { transition: transform var(--dur-med) var(--ease), border-color var(--dur-med) var(--ease); }
.project-card:hover { transform: translateY(-2px); border-color: var(--line-strong); }
.poster-img { transition: transform var(--dur-slow) var(--ease); }
.project-card:hover .poster-img { transform: scale(1.04); }
.poster-fallback { background: linear-gradient(135deg, var(--bg-3), var(--bg-2)); color: var(--text-faint); opacity: 0.9; }
.poster-scrim { position: absolute; inset: auto 0 0 0; height: 45%; background: linear-gradient(to top, rgba(0, 0, 0, 0.55), transparent); pointer-events: none; }
.iconact { width: 34px; height: 34px; padding: 0; display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; }
@media (pointer: coarse) { .iconact { width: 40px; height: 40px; } }
</style>

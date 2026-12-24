<template>
  <div class="h-full flex flex-col p-4">
    <div class="home-head flex items-center justify-between mb-4">
      <div class="flex items-center gap-3">
        <CutCraftMark :size="30" />
        <div>
          <h2 class="home-title text-lg font-bold tracking-tight">Projects</h2>
          <div id="homeMeta" class="small muted">Create or open a project to begin editing.</div>
        </div>
      </div>
      <div class="home-tools flex items-center gap-2">
        <input
          id="homeSearch"
          type="search"
          placeholder="Search projects"
          aria-label="Search projects"
          class="input w-64"
        />
        <select id="homeSort" aria-label="Sort projects" class="input text-sm">
          <option value="updated">Recently edited</option>
          <option value="created">Newest created</option>
          <option value="name">Name</option>
          <option value="size">Largest</option>
        </select>
      </div>
      <div class="home-actions flex items-center gap-2">
        <input id="homeFile" type="file" accept=".zip,application/zip" class="hidden" />
        <button id="homeImport" class="ghost sm" @click="pickFile">
          Import project
        </button>
        <button id="homeNew" class="mark sm wide" @click="createProject">
          New project
        </button>
      </div>
    </div>
    <div id="homeGrid" class="home-grid grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
      <div v-for="project in projects" :key="project.id" class="glass-card rounded-[10px] border border-line p-3 cursor-pointer" @click="openProject(project)">
        <div class="flex items-center gap-2 mb-2">
          <div class="w-8 h-6 bg-dark-1 rounded flex items-center justify-center">
            <span class="text-xs text-mute">{{ project.footage || 0 }}</span>
          </div>
          <span class="text-xs font-medium">{{ project.name }}</span>
        </div>
        <div class="flex justify-between text-xs text-mute mt-1">
          <span>{{ fmtMs(project.footage_ms || 0) }}</span>
          <span>{{ project.footage || 0 }} footage, {{ project.clips || 0 }} clip{{ project.clips !== 1 ? 's' : '' }}</span>
        </div>
        <div class="mt-2 flex gap-2">
          <button class="ghost sm flex-1" @click.stop="openProject(project)">Open</button>
          <button class="ghost sm flex-1" @click.stop="duplicateProject(project.id)">Duplicate</button>
        </div>
      </div>
      <div v-if="projects.length === 0" class="empty p-8 text-center">
        <p class="text-mute">No projects yet. Create your first project to get started.</p>
        <button class="mark sm mt-4" @click="createProject">Create project</button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted } from 'vue';
import { useRouter } from 'vue-router';
import { useStore } from '../store';
import CutCraftMark from '../components/brand/CutCraftMark.vue';

const store = useStore();
const S = store;
const router = useRouter();

const projects = computed(() => S.projects);

onMounted(() => {
  store.listProjects().catch((e: any) => alert(e?.message || 'Failed to load projects'));
});

async function createProject() {
  const name = prompt('Project name', 'Untitled project');
  if (!name || !name.trim()) return;
  try {
    const created: any = await store.createProject(name.trim());
    if (created?.id) router.push(`/projects/${created.id}`);
  } catch (e: any) {
    alert(e?.message || 'Failed to create project');
  }
}

function openProject(project: any) {
  store.pid = project.id;
  store.loadProject().catch(() => { /* EditorView reloads by route param */ });
  router.push(`/projects/${project.id}`);
}

function pickFile() {
  const el = document.getElementById('homeFile') as HTMLInputElement | null;
  el?.click();
}

async function duplicateProject(id: string) {
  // Duplicate coming soon
}

function fmtMs(ms: number) {
  if (!ms) return '0:00';
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}
</script>

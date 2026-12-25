<template>
  <div class="h-full flex flex-col min-h-0 p-4">
    <div class="home-head flex items-center justify-between mb-4 gap-3 flex-wrap flex-shrink-0">
      <div class="flex items-center gap-3">
        <CutCraftMark :size="30" />
        <div>
          <h2 class="home-title text-lg font-bold tracking-tight">Projects</h2>
          <div id="homeMeta" class="small muted">{{ projects.length }} project{{ projects.length === 1 ? '' : 's' }}</div>
        </div>
      </div>
      <div class="home-tools flex items-center gap-2">
        <input
          id="homeSearch"
          v-model="query"
          type="search"
          placeholder="Search projects"
          aria-label="Search projects"
          class="input w-64"
        />
        <select id="homeSort" v-model="sortMode" aria-label="Sort projects" class="input text-sm w-auto">
          <option value="updated">Recently edited</option>
          <option value="created">Newest created</option>
          <option value="name">Name</option>
          <option value="size">Largest</option>
        </select>
      </div>
      <div class="home-actions flex items-center gap-2">
        <input id="homeFile" type="file" accept=".zip,application/zip" class="hidden" @change="onImportFile" />
        <button id="homeImport" class="ghost sm" :disabled="importing" @click="pickFile">
          {{ importing ? 'Importing…' : 'Import project' }}
        </button>
        <button id="homeNew" class="mark sm" @click="openCreate">
          New project
        </button>
      </div>
    </div>

    <div id="projectsScroll" class="flex-1 min-h-0 overflow-y-auto pr-1 pb-6">
      <div v-if="loading" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 min-[1800px]:grid-cols-5 gap-4" aria-busy="true">
        <div v-for="i in 8" :key="i" class="card">
          <span class="sk block w-full" style="height: 120px" />
          <span class="sk block w-2/3 mt-3" style="height: 12px" />
          <span class="sk block w-1/3 mt-2" style="height: 12px" />
        </div>
      </div>

      <div id="homeGrid" v-else>
        <div v-if="filtered.length" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 min-[1800px]:grid-cols-5 gap-4 content-start">
          <ProjectCard
            v-for="project in visibleProjects"
            :key="project.id"
            :project="project"
            :dup-name="dupNames.has(project.name)"
            @open="openProject"
            @duplicate="duplicateProject"
            @rename="renameProjectAction"
            @delete="deleteProjectAction"
          />
        </div>
        <div v-if="visibleProjects.length < filtered.length" class="flex flex-col items-center gap-2 mt-6">
          <span class="text-xs" style="color: var(--text-mute)">Showing {{ visibleProjects.length }} of {{ filtered.length }} projects</span>
          <button class="ghost sm" @click="showMore">Show more</button>
        </div>
        <div v-if="filtered.length === 0 && projects.length === 0" class="empty p-8 text-center mt-4">
          <div class="flex justify-center mb-4"><HeroMark :size="96" /></div>
          <p style="color: var(--text-mute)">No projects yet. Create one and add your footage.</p>
          <button class="mark sm mt-4" @click="openCreate">Create project</button>
        </div>
        <div v-else-if="filtered.length === 0" class="empty p-8 text-center mt-4">
          <p style="color: var(--text-mute)">No projects match “{{ query }}”.</p>
        </div>
      </div>
    </div>

    <!-- Create dialog -->
    <div v-if="showCreate" class="fixed inset-0 z-50 flex items-center justify-center" style="background: rgba(0,0,0,0.55)" @click.self="showCreate = false">
      <div class="glass-2 w-[380px] max-w-[92vw] rounded-[14px] border border-[var(--line-strong)] p-5" role="dialog" aria-modal="true" aria-label="New project">
        <h3 class="text-base mb-3">New project</h3>
        <label for="newProjectName">Name</label>
        <input id="newProjectName" v-model="newName" type="text" maxlength="80" @keydown.enter="confirmCreate" @keydown.esc="showCreate = false" />
        <p class="text-xs mt-2" style="color: var(--text-mute)">Aspect and format follow the footage you add.</p>
        <div class="flex gap-2 justify-end mt-4">
          <button class="ghost sm" @click="showCreate = false">Cancel</button>
          <button class="mark sm" :disabled="!newName.trim() || creating" @click="confirmCreate">{{ creating ? 'Creating…' : 'Create project' }}</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { useStore } from '../store';
import { toast } from '../utils';
import CutCraftMark from '../components/brand/CutCraftMark.vue';
import ProjectCard from '../components/ProjectCard.vue';
import HeroMark from '../components/HeroMark.vue';

const store = useStore();
const S = store;
const router = useRouter();

const projects = computed(() => S.projects);
const loading = ref(true);
const query = ref('');
const sortMode = ref('updated');
const importing = ref(false);
const showCreate = ref(false);
const newName = ref('Untitled project');
const creating = ref(false);

/* Names shared by >1 project get a time-stamped meta line on their cards (U7). */
const dupNames = computed(() => {
  const counts = new Map<string, number>();
  for (const p of S.projects as any[]) counts.set(p.name, (counts.get(p.name) || 0) + 1);
  return new Set([...counts.entries()].filter(([, n]) => n > 1).map(([name]) => name));
});

const filtered = computed(() => {
  let list = [...S.projects];
  const q = query.value.trim().toLowerCase();
  if (q) list = list.filter((p: any) => (p.name || '').toLowerCase().includes(q));
  switch (sortMode.value) {
    case 'name': list.sort((a: any, b: any) => (a.name || '').localeCompare(b.name || '')); break;
    case 'size': list.sort((a: any, b: any) => (b.size_bytes || 0) - (a.size_bytes || 0)); break;
    case 'created': list.sort((a: any, b: any) => (b.created || 0) - (a.created || 0)); break;
    default: list.sort((a: any, b: any) => (b.updated || 0) - (a.updated || 0));
  }
  return list;
});

// Render in pages (#22): a 200-project workspace mounting every card (each with
// a thumbnail <img>) made first paint heavy. "Show more" grows the window.
const PAGE_SIZE = 24;
const visibleCount = ref(PAGE_SIZE);
const visibleProjects = computed(() => filtered.value.slice(0, visibleCount.value));
watch([query, sortMode], () => { visibleCount.value = PAGE_SIZE; });
function showMore() {
  visibleCount.value += PAGE_SIZE;
}

onMounted(async () => {
  try {
    await store.listProjects();
  } catch (e: any) {
    toast(e?.message || 'Failed to load projects', true);
  } finally {
    loading.value = false;
  }
});

function openCreate() {
  newName.value = 'Untitled project';
  showCreate.value = true;
}

async function confirmCreate() {
  const name = newName.value.trim();
  if (!name || creating.value) return;
  creating.value = true;
  try {
    const created: any = await store.createProject(name);
    showCreate.value = false;
    if (created?.id) router.push(`/projects/${created.id}`);
  } catch (e: any) {
    toast(e?.message || 'Failed to create project', true);
  } finally {
    creating.value = false;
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

async function onImportFile(e: Event) {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = '';
  if (!file || importing.value) return;
  importing.value = true;
  try {
    const s: any = await store.importProjectFile(file);
    toast(`Imported ${s?.name || 'project'}`);
  } catch (err: any) {
    toast(err?.message || 'Import failed', true);
  } finally {
    importing.value = false;
  }
}

async function duplicateProject(project: any) {
  try {
    await store.duplicateProject(project.id);
    toast('Project duplicated');
  } catch (e: any) {
    toast(e?.message || 'Duplicate failed', true);
  }
}

async function renameProjectAction(name: string, project: any) {
  try {
    await store.renameProject(name, project.id);
    toast('Renamed');
  } catch (e: any) {
    toast(e?.message || 'Rename failed', true);
  }
}

async function deleteProjectAction(project: any) {
  try {
    await store.deleteProject(project.id);
    toast('Project deleted');
  } catch (e: any) {
    toast(e?.message || 'Delete failed', true);
  }
}
</script>

<style scoped>
.sk {
  display: block;
  position: relative;
  overflow: hidden;
  background: var(--bg-3);
  border-radius: var(--r-control);
}
.sk::after {
  content: "";
  position: absolute;
  inset: 0;
  transform: translateX(-100%);
  background: linear-gradient(90deg, transparent, rgba(255,255,255,.07), transparent);
  animation: sweep 1.4s var(--ease) infinite;
}
@keyframes sweep { to { transform: translateX(100%); } }
@media (prefers-reduced-motion: reduce) { .sk::after { display: none; } }
</style>

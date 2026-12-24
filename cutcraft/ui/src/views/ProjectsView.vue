<template>
  <div class="h-full flex flex-col p-4 overflow-y-auto">
    <div class="home-head flex items-center justify-between mb-4 gap-3 flex-wrap">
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

    <div v-if="loading" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4" aria-busy="true">
      <div v-for="i in 6" :key="i" class="card">
        <span class="sk block w-full" style="height: 84px" />
        <span class="sk block w-2/3 mt-3" style="height: 12px" />
        <span class="sk block w-1/3 mt-2" style="height: 12px" />
      </div>
    </div>

    <div id="homeGrid" v-else class="home-grid grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 content-start">
      <div v-for="project in filtered" :key="project.id" class="glass-card rounded-[10px] border border-line p-3" @click="openProject(project)">
        <div class="flex items-center gap-2 mb-2">
          <div class="w-8 h-6 rounded flex items-center justify-center" style="background: var(--glass-inset)">
            <span class="text-xs">{{ project.footage || 0 }}</span>
          </div>
          <template v-if="renamingId === project.id">
            <input v-model="renameText" class="input text-xs flex-1" aria-label="Project name" @click.stop @keydown.enter="saveRename(project)" @keydown.esc="renamingId = null" />
          </template>
          <span v-else class="text-xs font-medium truncate">{{ project.name }}</span>
        </div>
        <div class="flex justify-between text-xs mt-1" style="color: var(--text-mute)">
          <span>{{ fmtMs(project.footage_ms || 0) }}</span>
          <span>{{ project.footage || 0 }} footage, {{ project.clips || 0 }} clip{{ project.clips !== 1 ? 's' : '' }}</span>
        </div>
        <div class="mt-2 flex gap-2 flex-wrap">
          <template v-if="renamingId === project.id">
            <button class="mark sm flex-1" @click.stop="saveRename(project)">Save name</button>
            <button class="ghost sm flex-1" @click.stop="renamingId = null">Cancel</button>
          </template>
          <template v-else-if="deleteArmedId === project.id">
            <button class="ghost sm danger flex-1" @click.stop="confirmDelete(project)">Confirm delete</button>
            <button class="ghost sm flex-1" @click.stop="deleteArmedId = null">Keep</button>
          </template>
          <template v-else>
            <button class="ghost sm flex-1" @click.stop="openProject(project)">Open</button>
            <button class="ghost sm flex-1" @click.stop="duplicateProject(project)">Duplicate</button>
            <button class="ghost sm" @click.stop="startRename(project)">Rename</button>
            <button class="ghost sm danger" @click.stop="deleteArmedId = project.id">Delete</button>
          </template>
        </div>
      </div>
      <div v-if="filtered.length === 0 && projects.length === 0" class="empty p-8 text-center col-span-full">
        <p style="color: var(--text-mute)">No projects yet. Create one and add your footage.</p>
        <button class="mark sm mt-4" @click="openCreate">Create project</button>
      </div>
      <div v-else-if="filtered.length === 0" class="empty p-8 text-center col-span-full">
        <p style="color: var(--text-mute)">No projects match “{{ query }}”.</p>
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
import { computed, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';
import { useStore } from '../store';
import { toast } from '../utils';
import CutCraftMark from '../components/brand/CutCraftMark.vue';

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
const renamingId = ref<string | null>(null);
const renameText = ref('');
const deleteArmedId = ref<string | null>(null);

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
  if (renamingId.value === project.id || deleteArmedId.value === project.id) return;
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

function startRename(project: any) {
  renamingId.value = project.id;
  renameText.value = project.name || '';
}

async function saveRename(project: any) {
  const name = renameText.value.trim();
  renamingId.value = null;
  if (!name || name === project.name) return;
  try {
    await store.renameProject(name, project.id);
    toast('Renamed');
  } catch (e: any) {
    toast(e?.message || 'Rename failed', true);
  }
}

async function confirmDelete(project: any) {
  deleteArmedId.value = null;
  try {
    await store.deleteProject(project.id);
    toast('Project deleted');
  } catch (e: any) {
    toast(e?.message || 'Delete failed', true);
  }
}

function fmtMs(ms: number) {
  if (!ms) return '0:00';
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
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

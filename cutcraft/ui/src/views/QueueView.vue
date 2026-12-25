<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-bold mb-3">Run</h3>

    <div v-if="loading && !runs.length" class="text-xs text-center py-4" style="color: var(--text-mute)">Loading runs…</div>

    <template v-else>
      <div v-if="snapshot?.run" class="mb-4">
        <div class="flex items-center gap-2 flex-wrap mb-2">
          <span class="font-medium text-sm">{{ snapshot.run.template || snapshot.run.mode || 'Run' }}</span>
          <span class="badge" :class="runBadge(snapshot.run.status)">{{ snapshot.run.status }}</span>
          <span v-if="snapshot.run.autonomy" class="chip">{{ snapshot.run.autonomy }}</span>
          <span class="grow"></span>
          <button v-if="['running', 'planning', 'qa'].includes(snapshot.run.status)" class="ghost sm" @click="runControl('pause')">Pause</button>
          <button v-if="snapshot.run.status === 'paused'" class="ghost sm" @click="runControl('resume')">Resume</button>
          <button v-if="!RUN_TERMINAL.includes(snapshot.run.status)" class="ghost sm danger" @click="runControl('cancel')">Cancel</button>
        </div>
        <div v-if="snapshot.run.verdict" class="text-xs mb-2" style="color: var(--text-mute)">Verdict: {{ snapshot.run.verdict }}</div>
        <div v-if="taskSummary" class="text-xs mb-2" style="color: var(--text-mute)">{{ taskSummary }}</div>

        <div v-if="snapshot.run.status === 'awaiting_user'" class="errbox text-xs mb-3" style="border-color: var(--warn); color: var(--warn); background: rgba(255,155,74,0.1)">
          <template v-if="awaitingTask">Waiting for your review. Approve or reject <b>{{ awaitingTask.label || awaitingTask.agent }}</b> to continue.</template>
          <template v-else-if="failedTask"><b>{{ failedTask.label || failedTask.agent }}</b> failed<template v-if="failedTask.message">: {{ failedTask.message }}</template> Retry it, or Skip it to let the rest of the run continue.</template>
          <template v-else>Waiting for you. Check the tasks below to continue.</template>
        </div>

        <details class="space-y-2" :open="!RUN_TERMINAL.includes(snapshot.run.status)">
          <summary class="text-xs cursor-pointer mb-2" style="color: var(--text-mute)">Tasks ({{ snapshot.tasks?.length || 0 }})</summary>
        <div class="space-y-2">
          <div v-for="t in snapshot.tasks" :key="t.task_id" class="p-2 border rounded text-xs" style="border-color: var(--line); background: var(--glass-inset)">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="station" :class="stationClass(t.status)"></span>
              <span class="font-medium">{{ t.label || t.agent || t.task_id }}</span>
              <span v-if="t.agent && t.label" style="color: var(--text-mute)">{{ t.agent }}</span>
              <span class="badge" :class="taskBadge(t.status)">{{ t.status }}</span>
              <span class="grow"></span>
              <span v-if="t.started" style="color: var(--text-mute)">{{ taskDuration(t) }}</span>
            </div>
            <div v-if="t.message" class="mt-1" style="color: var(--text-mute)">{{ t.message }}</div>
            <div v-if="['running', 'planning', 'qa'].includes(t.status)" class="bar mt-2"><i :style="{ width: Math.round((t.progress || 0) * 100) + '%' }"></i></div>
            <div class="flex gap-1 mt-2 flex-wrap">
              <button v-if="isAwaiting(t.status)" class="mark sm text-xs" :disabled="acting === t.task_id" @click="taskAction(t.task_id, 'approve')">Approve</button>
              <button v-if="isAwaiting(t.status)" class="ghost sm text-xs danger" :disabled="acting === t.task_id" @click="taskAction(t.task_id, 'reject')">Reject</button>
              <button v-if="t.status === 'failed'" class="mark sm text-xs" :disabled="acting === t.task_id" @click="taskAction(t.task_id, 'retry')">Retry</button>
              <button v-if="['queued', 'planning', 'running', 'failed'].includes(t.status)" class="ghost sm text-xs" :disabled="acting === t.task_id" @click="taskAction(t.task_id, 'skip')">Skip</button>
              <button v-if="t.status === 'done'" class="ghost sm text-xs" :disabled="acting === t.task_id" @click="taskAction(t.task_id, 'revert')">Revert</button>
            </div>
          </div>
          <div v-if="!snapshot.tasks?.length" class="text-xs text-center py-3" style="color: var(--text-mute)">No tasks yet.</div>
        </div>
        </details>
      </div>

      <div v-else class="text-xs text-center py-4" style="color: var(--text-mute)">No runs yet. Instruct the AI from Direct to start one.</div>

      <h4 v-if="runs.length > 1" class="text-xs font-medium mt-4 mb-2" style="color: var(--text-mute)">Past runs</h4>
      <div class="space-y-1">
        <button v-for="r in runs" :key="r.id" class="ghost sm w-full text-left flex items-center gap-2" :class="{ '!border-[var(--you)]': r.id === selectedId }" @click="selectRun(r.id)">
          <span class="truncate">{{ r.template || r.mode || 'Run' }}</span>
          <span class="badge flex-shrink-0" :class="runBadge(r.status)">{{ r.status }}</span>
          <span class="grow"></span>
          <span class="text-xs flex-shrink-0" style="color: var(--text-mute)">{{ fmtDate(r.created) }}<span v-if="r.verdict"> · {{ r.verdict }}</span></span>
        </button>
      </div>
    </template>

    <div v-if="error" class="errbox text-xs mt-2">{{ error }}</div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch, onUnmounted } from 'vue';
import { useStore } from '../store';
import { toast } from '../utils';

const store = useStore();
const S = store;

const RUN_TERMINAL = ['completed', 'failed', 'cancelled'];

const runs = ref<any[]>([]);
const snapshot = ref<any>(null);
const selectedId = ref<string | null>(null);
const loading = ref(false);
const error = ref<string | null>(null);
const acting = ref<string | null>(null);
let timer: ReturnType<typeof setInterval> | undefined;

function stationClass(status: string) {
  if (status === 'done' || status === 'completed') return 'done';
  if (status === 'failed' || status === 'cancelled') return 'failed';
  if (status === 'running' || status === 'planning' || status === 'qa') return 'running';
  return 'skipped';
}
function runBadge(status: string) {
  if (status === 'completed') return 'ok';
  if (status === 'failed' || status === 'cancelled') return 'bad';
  if (status === 'awaiting_user' || status === 'paused') return 'warn';
  return '';
}
function taskBadge(status: string) {
  if (status === 'done') return 'ok';
  if (status === 'failed' || status === 'cancelled') return 'bad';
  if (isAwaiting(status) || status === 'warning') return 'warn';
  return '';
}
// The engine parks the run at awaiting_user for two different reasons
// (approval gate vs failed task); the snapshot has no `needs` field, so derive it (#10).
const taskSummary = computed(() => {
  const tasks = snapshot.value?.tasks || [];
  if (!tasks.length) return '';
  const count = (st: string) => tasks.filter((t: any) => t.status === st).length;
  const parts = [`${tasks.length} tasks`];
  const done = count('done'), failed = count('failed'), cancelled = count('cancelled');
  if (done) parts.push(`${done} done`);
  if (failed) parts.push(`${failed} failed`);
  if (cancelled) parts.push(`${cancelled} cancelled`);
  return parts.join(' · ');
});
const awaitingTask = computed(() => (snapshot.value?.tasks || []).find((t: any) => isAwaiting(t.status)));
const failedTask = computed(() => (snapshot.value?.tasks || []).find((t: any) => t.status === 'failed'));

function isAwaiting(status: string) {
  return typeof status === 'string' && status.includes('await');
}
function taskDuration(t: any) {
  if (!t.started) return '';
  const end = t.ended || Date.now() / 1000;
  const s = Math.max(0, Math.round(end - t.started));
  return s >= 60 ? `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, '0')}s` : `${s}s`;
}
function fmtDate(ts: number | null | undefined) {
  if (!ts) return '';
  return new Date(ts * 1000).toLocaleDateString([], { month: 'short', day: 'numeric' });
}

async function loadSnapshot(rid: string) {
  const snap: any = await store.getRun(rid);
  selectedId.value = rid;
  snapshot.value = snap || null;
}

async function loadAll() {
  if (!S.pid) return;
  try {
    const list: any[] = await store.getProjectRuns();
    runs.value = list || [];
    const active = runs.value.find((r: any) => !RUN_TERMINAL.includes(r.status));
    const target = (selectedId.value && runs.value.some((r: any) => r.id === selectedId.value) ? selectedId.value : null) || active?.id || runs.value[0]?.id;
    if (target) await loadSnapshot(target);
    else { snapshot.value = null; selectedId.value = null; }
  } catch (e: any) {
    error.value = e?.message || 'Failed to load runs';
  }
}

async function selectRun(rid: string) {
  try {
    await loadSnapshot(rid);
  } catch (e: any) {
    toast(e?.message || 'Failed to load run', true);
  }
}

async function runControl(action: 'pause' | 'resume' | 'cancel') {
  const rid = snapshot.value?.run?.id || selectedId.value;
  if (!rid) return;
  try {
    await store.runControl(rid, action);
    await loadAll();
  } catch (e: any) {
    toast(e?.message || 'Run control failed', true);
  }
}

async function taskAction(tid: string, action: 'skip' | 'retry' | 'approve' | 'reject' | 'revert') {
  const rid = snapshot.value?.run?.id || selectedId.value;
  if (!rid || acting.value) return;
  acting.value = tid;
  try {
    await store.taskAction(rid, tid, action);
    await loadAll();
  } catch (e: any) {
    toast(e?.message || 'Task action failed', true);
  } finally {
    acting.value = null;
  }
}

function startPolling() {
  stopPolling();
  loadAll();
  timer = setInterval(loadAll, 2500);
}
function stopPolling() {
  if (timer) { clearInterval(timer); timer = undefined; }
}

watch(() => S.pid, () => { if (S.pid && S.ui.inspectorTab === 'queue') startPolling(); }, { immediate: true });
watch(() => S.ui.inspectorTab, (tab) => {
  if (tab === 'queue') startPolling();
  else stopPolling();
});
onUnmounted(stopPolling);
</script>

<style scoped>
.station { width: 9px; height: 9px; border-radius: 999px; background: var(--line-strong); flex-shrink: 0; display: inline-block; }
.station.running { background: var(--agent); box-shadow: 0 0 0 3px rgba(98, 199, 217, 0.25); }
.station.done { background: var(--ok); }
.station.failed { background: var(--danger); }
.station.skipped { background: var(--text-faint); }
</style>

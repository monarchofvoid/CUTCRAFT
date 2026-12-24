<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Direct &amp; QA</h3>

    <!-- Feedback / revision -->
    <div class="mb-4">
      <label class="text-xs block mb-1">Feedback</label>
      <textarea v-model="feedback" rows="3" class="input text-xs w-full" placeholder="What should change?"></textarea>
    </div>
    <div class="flex gap-2 mb-4">
      <button class="mark sm" @click="revise">Request revision</button>
      <button class="ghost sm" @click="openTreatment">Treatment &rarr;</button>
    </div>

    <!-- QA verdict -->
    <div v-if="qa" class="mb-4 p-2 border border-line rounded bg-panel text-xs">
      <h4 class="text-xs font-medium text-mute mb-1">QA verdict</h4>
      <div class="flex gap-2 mb-1">
        <span class="badge" :class="qa.status === 'pass' ? 'ok' : qa.status === 'warn' ? 'warn' : 'bad'">
          {{ qa.status }}
        </span>
        <span class="text-xs text-mute">{{ qa.checks_passed }} / {{ qa.checks_total }} checks</span>
      </div>
      <p v-if="qa.status === 'warn'" class="mt-1">Ready, with checks to look at below.</p>
      <div v-if="Array.isArray(qa.details)" class="space-y-1 mt-2">
        <div v-for="(c, i) in qa.details" :key="i" class="flex items-center gap-2 flex-wrap">
          <span class="badge" :class="c.status === 'passed' || c.status === 'pass' ? 'ok' : c.status === 'warning' || c.status === 'warn' ? 'warn' : 'bad'">{{ c.status }}</span>
          <span class="font-medium">{{ c.name }}</span>
          <span class="text-mute">{{ c.details }}</span>
        </div>
      </div>
      <details class="mt-2">
        <summary>Developer details</summary>
        <pre class="text-xs overflow-auto mt-1">{{ JSON.stringify(qa, null, 2) }}</pre>
      </details>
    </div>

    <!-- Requirements ledger -->
    <div v-if="ledger?.length" class="mb-4">
      <h4 class="text-xs font-medium text-mute mb-2">Requirements ledger</h4>
      <div class="space-y-1">
        <div v-for="r in ledger" :key="r.id" class="p-2 border border-line rounded text-xs flex items-center justify-between">
          <div class="flex items-center gap-2">
            <span>{{ r.text }}</span>
          </div>
          <button class="ghost sm text-xs danger" @click="dropReq(r.id)">Drop</button>
        </div>
      </div>
    </div>

    <div v-if="loading" class="text-mute text-xs text-center py-2">Working…</div>
    <div v-if="error" class="p-2 border border-red-200 rounded bg-red-50 text-red-700 text-xs mt-2">
      {{ error }}
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue';
import { useStore } from '../store';
import { bus } from '../bus';

const store = useStore();
const S = store;

const feedback = ref('');
const qa = ref<any>(null);
const ledger = ref<any[]>([]);
const loading = ref(false);
const error = ref<string | null>(null);

const revise = async () => {
  if (!S.pid || !feedback.value.trim()) return;
  loading.value = true;
  error.value = null;
  try {
    const result: any = await store.startRevise(feedback.value);
    const jobId = typeof result?.job === 'string' ? result.job : result?.job?.id;
    feedback.value = '';
    if (jobId) await store.trackJob({ id: jobId });
    await loadQA();
    await loadLedger();
  } catch (e: any) {
    error.value = e?.message || 'Revision failed';
  } finally {
    loading.value = false;
  }
};

const loadQA = async () => {
  if (!S.pid) return;
  try {
    const result: any = await store.getQA();
    if (!result) { qa.value = null; return; }
    // qc/checks reports use {status: 'passed'|'passed_with_warnings'|..., checks: [...]};
    // qa/suite reports use {status: 'pass'|'warn'|..., checks_passed, checks_total}. Normalize both.
    const checks = Array.isArray(result.checks) ? result.checks : [];
    qa.value = {
      ...result,
      status: result.status === 'passed_with_warnings' || result.status === 'warn' ? 'warn' : result.status === 'passed' ? 'pass' : result.status,
      checks_passed: result.checks_passed ?? checks.filter((c: any) => c.status === 'passed' || c.status === 'pass').length,
      checks_total: result.checks_total ?? checks.length,
      details: result.details || checks,
    };
  } catch {
    qa.value = null; // no QA report yet — a normal state, not an error to surface
  }
};

const loadLedger = async () => {
  if (!S.pid) return;
  try {
    const result = await store.getIntent();
    ledger.value = result?.ledger || [];
  } catch {
    ledger.value = [];
  }
};

const dropReq = async (id: string) => {
  if (!S.pid) return;
  try {
    await store.dropRequirement(id);
    await loadLedger();
  } catch (e: any) {
    error.value = e?.message || 'Drop failed';
  }
};

const openTreatment = () => {
  bus.emit('open:treatment', undefined);
};

watch(() => S.pid, () => { if (S.pid) { loadQA(); loadLedger(); } }, { immediate: true });
</script>

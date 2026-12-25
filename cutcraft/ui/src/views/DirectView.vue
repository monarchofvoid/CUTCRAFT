<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-bold mb-3">Direct</h3>

    <!-- Composer: scoped instruction (spec §6.1/§10 Direct) -->
    <div class="mb-4">
      <div class="mb-2 flex flex-wrap gap-1 items-center">
        <span class="chip" :title="`Instructions apply to: ${scopeLabel}`">{{ scopeLabel }}</span>
        <span v-for="m in marks" :key="m.id" class="chip" :class="isStaleMark(m) ? 'bad' : 'ok'" :title="isStaleMark(m) ? markTitle(m) + ' — no longer on the timeline; it will be ignored' : markTitle(m)">
          {{ m.label }}{{ isStaleMark(m) ? ' (gone)' : '' }}
          <button class="ml-1" aria-label="Remove mark" @click="removeMark(m.id)">×</button>
        </span>
      </div>
      <label class="text-xs block mb-1" for="directText">Instruction</label>
      <textarea id="directText" v-model="text" rows="3" class="input text-xs w-full" placeholder="Describe the change, e.g. “tighten this” with a mark above"></textarea>
      <div class="flex items-center gap-2 mt-2">
        <label class="text-xs" for="directAutonomy">Autonomy</label>
        <select id="directAutonomy" v-model="autonomy" class="input text-xs w-36">
          <option value="auto">Auto</option>
          <option value="review_after">Review after</option>
          <option value="review_before">Review before</option>
        </select>
      </div>
      <div class="flex gap-2 mt-3">
        <button class="mark sm" :disabled="!text.trim() || instructing" @click="instruct">{{ instructing ? 'Working…' : 'Apply instruction' }}</button>
        <button class="ghost sm" :disabled="!lastInstruction || instructing" @click="reRoll">Re-roll</button>
        <button class="ghost sm" @click="openStyle">Style →</button>
      </div>
      <div v-if="instructing" class="text-xs mt-2 flex items-center gap-2 flex-wrap" style="color: var(--text-mute)" role="status">
        <span>{{ instructStatus }}<template v-if="elapsedSec"> · {{ elapsedSec }}s</template></span>
        <button class="ghost sm danger" @click="cancelInstruct">Cancel</button>
      </div>
      <div v-if="notice" class="text-xs mt-2" role="status">{{ notice }}</div>
    </div>

    <!-- Proposals -->
    <div v-if="proposals.length" class="mb-4">
      <h4 class="text-xs font-medium mb-2" style="color: var(--text-mute)">Proposals</h4>
      <div class="space-y-2">
        <div v-for="(p, i) in proposals" :key="i" class="p-2 border rounded" style="border-color: var(--line); background: var(--glass-inset)">
          <div class="flex items-center justify-between mb-1">
            <span class="text-xs font-medium">{{ p.summary || 'Proposal' }}</span>
            <span class="text-xs" style="color: var(--text-mute)">{{ p.confidence ? Math.round(p.confidence * 100) + '%' : '' }}</span>
          </div>
          <div class="text-xs mb-1" style="color: var(--text-mute)">{{ p.rationale || '' }}</div>
          <div class="flex gap-1">
            <button class="ghost sm text-xs flex-1" @click="accept(i)">Accept</button>
            <button class="ghost sm text-xs flex-1 danger" @click="reject(i)">Reject</button>
          </div>
        </div>
      </div>
      <div class="mt-2 flex">
        <button class="mark sm text-xs flex-1" @click="applyAll">Apply all</button>
      </div>
    </div>

    <!-- Clarifying questions from the director -->
    <div v-if="questions.length" class="mb-4 p-3 border rounded" style="border-color: var(--agent)">
      <h4 class="text-xs font-medium mb-2" style="color: var(--agent)">Quick questions before I start</h4>
      <div v-for="q in questions" :key="q.id" class="mb-3">
        <label class="text-xs block mb-1" :for="'q-' + q.id">{{ q.text }}</label>
        <select v-if="q.options?.length" :id="'q-' + q.id" v-model="answers[q.id]" class="input text-xs w-full">
          <option v-for="o in q.options" :key="o" :value="o">{{ o }}</option>
        </select>
        <input v-else :id="'q-' + q.id" v-model="answers[q.id]" type="text" class="input text-xs w-full" :placeholder="q.default || ''" />
      </div>
      <button class="mark sm" :disabled="instructing" @click="sendAnswers">Send answers</button>
    </div>

    <details v-if="intent" class="mb-4">
      <summary>Developer details</summary>
      <pre class="text-xs overflow-auto mt-1">{{ JSON.stringify(intent, null, 2) }}</pre>
    </details>

    <!-- Revision feedback -->
    <div class="mb-4">
      <label class="text-xs block mb-1" for="feedbackText">Revision feedback</label>
      <textarea id="feedbackText" v-model="feedback" rows="3" class="input text-xs w-full" placeholder="What should change?"></textarea>
    </div>
    <div class="flex gap-2 mb-4">
      <button class="mark sm" :disabled="!feedback.trim() || loading" @click="revise">Request revision</button>
    </div>

    <!-- QA verdict -->
    <div v-if="qa" class="mb-4 p-2 border rounded text-xs" style="border-color: var(--line); background: var(--glass-inset)">
      <h4 class="text-xs font-medium mb-1" style="color: var(--text-mute)">QA verdict</h4>
      <div class="flex gap-2 mb-1 items-center">
        <span class="badge" :class="qa.status === 'pass' ? 'ok' : qa.status === 'warn' ? 'warn' : 'bad'">
          {{ qa.status }}
        </span>
        <span style="color: var(--text-mute)">{{ qa.checks_passed }} / {{ qa.checks_total }} checks</span>
      </div>
      <p v-if="qa.status === 'warn'" class="mt-1">Ready, with checks to look at below.</p>
      <details v-if="Array.isArray(qa.details)" class="mt-2" :open="qa.status !== 'pass'">
        <summary class="cursor-pointer" style="color: var(--text-mute)">Check details ({{ qa.details.length }})</summary>
        <div class="space-y-1 mt-2">
          <div v-for="(c, i) in qa.details" :key="i" class="flex items-center gap-2 flex-wrap">
            <span class="badge" :class="c.status === 'passed' || c.status === 'pass' ? 'ok' : c.status === 'warning' || c.status === 'warn' ? 'warn' : 'bad'">{{ c.status }}</span>
            <span class="font-medium">{{ c.name }}</span>
            <span style="color: var(--text-mute)">{{ c.details }}</span>
          </div>
        </div>
      </details>
      <details class="mt-2">
        <summary>Developer details</summary>
        <pre class="text-xs overflow-auto mt-1">{{ JSON.stringify(qa, null, 2) }}</pre>
      </details>
    </div>

    <!-- Requirements ledger -->
    <div v-if="ledger?.length" class="mb-4">
      <h4 class="text-xs font-medium mb-2" style="color: var(--text-mute)">Requirements</h4>
      <div class="space-y-1">
        <div v-for="r in ledger" :key="r.id" class="p-2 border rounded text-xs flex items-center justify-between" style="border-color: var(--line)">
          <span>{{ r.text }}</span>
          <button class="ghost sm text-xs danger" @click="dropReq(r.id)">Drop</button>
        </div>
      </div>
    </div>

    <div v-if="loading || instructing" class="text-xs text-center py-2" style="color: var(--text-mute)">Working…</div>
    <div v-if="error" class="errbox text-xs mt-2">
      {{ error }}
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, computed } from 'vue';
import { useStore } from '../store';
import { bus } from '../bus';
import { Player } from '../player';
import { fmtT, marksToTags } from '../utils';

const store = useStore();
const S = store;

const text = ref('');
const lastInstruction = ref('');
const autonomy = ref('auto');
const proposals = ref<any[]>([]);
const questions = ref<any[]>([]);
const answers = ref<Record<string, string>>({});
const intent = ref<any>(null);
const instructing = ref(false);

const marks = computed(() => S.marks || []);

const scopeLabel = computed(() => {
  const sel = S.sel;
  if (sel) return `Scope: ${sel.type} · ${sel.id}`;
  return `Scope: playhead ${fmtT(Player.t)}`;
});

// A clip/element mark whose target was rewritten by the agent is stale: flag it
// and keep it out of the instruct tags instead of rendering it invisibly (#16).
function isStaleMark(m: any): boolean {
  const plan = S.pd?.plan;
  if (!plan) return false;
  if (m.kind === 'clip') return !(plan.clips || []).some((c: any) => c.id === m.clip_id);
  if (m.kind === 'element' && m.element_type === 'sound') return !(plan.sounds || []).some((s: any) => s.id === m.element_id);
  if (m.kind === 'element' && m.element_type === 'overlay') return !(plan.overlays || []).some((o: any) => o.id === m.element_id);
  return false;
}

function markTitle(m: any) {
  if (m.kind === 'time_range') return `${fmtT(m.start_ms)}–${fmtT(m.end_ms)}`;
  return m.label || m.kind;
}
function removeMark(id: string) {
  S.removeMark(id);
}

function currentTags(): any[] {
  const tags = marksToTags(marks.value.filter((m: any) => !isStaleMark(m)));
  if (tags.length) return tags;
  const sel = S.sel;
  if (!sel) return [];
  if (sel.type === 'clip') return [{ kind: 'clip', clip_ids: [sel.id] }];
  if (sel.type === 'sound') return [{ kind: 'element', element_type: 'sound', element_id: sel.id }];
  if (sel.type === 'overlay') return [{ kind: 'element', element_type: 'overlay', element_id: sel.id }];
  if (sel.type === 'captions') return [{ kind: 'track', track: 'captions' }];
  return [];
}

const feedback = ref('');
const qa = ref<any>(null);
const ledger = ref<any[]>([]);
const loading = ref(false);
const error = ref<string | null>(null);

const notice = ref<string | null>(null);
const elapsedSec = ref(0);
let elapsedTimer: ReturnType<typeof setInterval> | undefined;

const instructStatus = computed(() => {
  const j: any = S.job;
  if (j?.message) return j.message;
  if (j?.stage) return `Interpreting your instruction (${j.stage})…`;
  return 'Interpreting your instruction…';
});

function startElapsed() {
  elapsedSec.value = 0;
  if (elapsedTimer) clearInterval(elapsedTimer);
  elapsedTimer = setInterval(() => { elapsedSec.value += 1; }, 1000);
}
function stopElapsed() {
  if (elapsedTimer) { clearInterval(elapsedTimer); elapsedTimer = undefined; }
}

async function cancelInstruct() {
  const jid = (S.job as any)?.id;
  if (!jid) return;
  try {
    await store.cancelJob(jid);
  } catch (e: any) {
    error.value = e?.message || 'Cancel failed';
  }
}

function handleInstructResult(result: any) {
  intent.value = result.intent || null;
  notice.value = null;
  if (result.status === 'needs_answers' && result.questions?.length) {
    questions.value = result.questions;
    answers.value = Object.fromEntries(result.questions.map((q: any) => [q.id, q.default || q.options?.[0] || '']));
    proposals.value = [];
    return false;
  }
  questions.value = [];
  proposals.value = result.proposals || result.diff || [];
  if (result.status === 'started') {
    notice.value = 'Run started — watch it in the Run tab.';
  } else if (result.status === 'unsupported') {
    error.value = 'That request is not supported yet' + (result.unsupported?.length ? `: ${result.unsupported.map((u: any) => u.reason || u.text || '').filter(Boolean).join('; ')}` : '') + '.';
  } else if (result.status === 'nothing_to_do') {
    notice.value = 'Nothing to do — the instruction needs a change the plan can express. Try rewording it.';
  }
  return true;
}

const instruct = async () => {
  if (!S.pid || !text.value.trim()) return;
  instructing.value = true;
  startElapsed();
  error.value = null;
  proposals.value = [];
  try {
    lastInstruction.value = text.value;
    const result: any = await store.instruct(text.value, currentTags(), autonomy.value as any);
    if (handleInstructResult(result)) {
      text.value = '';
      await loadLedger();
    }
  } catch (e: any) {
    error.value = e?.message || 'Instruction failed';
  } finally {
    stopElapsed();
    instructing.value = false;
  }
};

const reRoll = async () => {
  const base = lastInstruction.value || text.value.trim();
  if (!S.pid || !base) return;
  instructing.value = true;
  startElapsed();
  error.value = null;
  try {
    const result: any = await store.instruct(base, currentTags(), autonomy.value as any);
    handleInstructResult(result);
  } catch (e: any) {
    error.value = e?.message || 'Re-roll failed';
  } finally {
    stopElapsed();
    instructing.value = false;
  }
};

const sendAnswers = async () => {
  if (!S.pid || instructing.value) return;
  instructing.value = true;
  startElapsed();
  error.value = null;
  try {
    const result: any = await store.instruct('', currentTags(), autonomy.value as any, intent.value?.intent_id, { ...answers.value });
    if (!handleInstructResult(result)) return;
    questions.value = [];
    proposals.value = result.proposals || result.diff || [];
    await loadLedger();
  } catch (e: any) {
    error.value = e?.message || 'Could not send answers';
  } finally {
    stopElapsed();
    instructing.value = false;
  }
};

const accept = async (i: number) => {
  const p = proposals.value[i];
  if (!p || !S.pid) return;
  try {
    await store.applyOp(p.tool || 'apply_proposal', { ...p.params, accept: true });
    proposals.value.splice(i, 1);
  } catch (e: any) {
    error.value = e?.message || 'Accept failed';
  }
};

const reject = (i: number) => {
  proposals.value.splice(i, 1);
};

const applyAll = async () => {
  if (!S.pid) return;
  const failed: any[] = [];
  for (const p of proposals.value) {
    try {
      await store.applyOp(p.tool || 'apply_proposal', { ...p.params, accept: true });
    } catch {
      failed.push(p);
    }
  }
  proposals.value = failed;
  if (failed.length) error.value = `${failed.length} proposal${failed.length === 1 ? '' : 's'} could not be applied and ${failed.length === 1 ? 'was' : 'were'} kept below.`;
};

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
    const checks = Array.isArray(result.checks) ? result.checks : [];
    qa.value = {
      ...result,
      status: result.status === 'passed_with_warnings' || result.status === 'warn' ? 'warn' : result.status === 'passed' ? 'pass' : result.status,
      checks_passed: result.checks_passed ?? checks.filter((c: any) => c.status === 'passed' || c.status === 'pass').length,
      checks_total: result.checks_total ?? checks.length,
      details: result.details || checks,
    };
  } catch {
    qa.value = null;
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

const openStyle = () => {
  bus.emit('open:treatment', undefined);
};

// QA reports don't exist before the first render; fetching on every editor open
// logged a 404 in the console. Defer until the Direct tab is first shown (#13).
let qaLoadedFor = '';
watch(() => S.ui.inspectorTab, (tab) => {
  if (tab === 'direct' && S.pid && qaLoadedFor !== S.pid) {
    qaLoadedFor = S.pid;
    loadQA();
  }
}, { immediate: true });
watch(() => S.pid, () => { if (S.pid) loadLedger(); }, { immediate: true });
</script>

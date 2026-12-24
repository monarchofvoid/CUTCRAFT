<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Assistant</h3>

    <!-- Scoped prompt -->
    <div class="mb-3">
      <div class="mb-2"><span class="chip" :title="`Instructions apply to: ${scopeLabel}`">{{ scopeLabel }}</span></div>
      <label class="text-xs block mb-1">Instruction</label>
      <textarea v-model="text" rows="3" class="input text-xs w-full" placeholder="e.g. &quot;Cut out the breaths&quot; or &quot;Make it more energetic&quot;"></textarea>
      <div class="flex items-center gap-2 mt-1">
        <label class="text-xs">Autonomy</label>
        <select v-model="autonomy" class="input text-xs w-32">
          <option value="auto">Auto</option>
          <option value="review_after">Review after</option>
          <option value="review_before">Review before</option>
        </select>
      </div>
    </div>

    <div class="flex gap-2 mb-4">
      <button class="mark sm" @click="instruct">Apply instruction</button>
      <button class="ghost sm" @click="reRoll">Re-roll</button>
      <button class="ghost sm" @click="openTreatment">Treatment &rarr;</button>
    </div>

    <!-- Proposals -->
    <div v-if="proposals.length" class="mb-4">
      <h4 class="text-xs font-medium text-mute mb-2">Proposals</h4>
      <div class="space-y-2">
        <div v-for="(p, i) in proposals" :key="i" class="p-2 border border-line rounded bg-panel">
          <div class="flex items-center justify-between mb-1">
            <span class="text-xs font-medium">{{ p.summary || 'Proposal' }}</span>
            <span class="text-xs text-mute">{{ p.confidence ? Math.round(p.confidence * 100) + '%' : '' }}</span>
          </div>
          <div class="text-xs text-mute mb-1">{{ p.rationale || '' }}</div>
          <div class="flex gap-1">
            <button class="ghost sm text-xs flex-1" @click="accept(i)">Accept</button>
            <button class="ghost sm text-xs flex-1 danger" @click="reject(i)">Reject</button>
          </div>
        </div>
      </div>
      <div class="mt-2 flex gap-1">
        <button class="mark sm text-xs flex-1" @click="applyAll">Apply all</button>
      </div>
    </div>

    <!-- Intent / ledger -->
    <div v-if="intent" class="mb-4 p-2 border border-line rounded bg-panel text-xs">
      <h4 class="text-xs font-medium text-mute mb-1">Intent</h4>
      <pre class="text-xs overflow-auto">{{ JSON.stringify(intent, null, 2) }}</pre>
    </div>

    <div v-if="loading" class="text-mute text-xs text-center py-2">Working…</div>
    <div v-if="error" class="p-2 border border-red-200 rounded bg-red-50 text-red-700 text-xs mt-2">
      {{ error }}
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue';
import { useStore } from '../store';
import { bus } from '../bus';
import { Player } from '../player';
import { fmtT } from '../utils';

const store = useStore();
const S = store;

const scopeLabel = computed(() => {
  const sel = S.sel;
  if (sel) return `Scope: ${sel.type} · ${sel.id}`;
  return `Scope: playhead ${fmtT(Player.t)}`;
});

const text = ref('');
const lastInstruction = ref('');
const autonomy = ref('auto');

// Real ScopeRef tags from the current selection (validated server-side in intent/scope.py).
function currentTags(): any[] {
  const sel = S.sel;
  if (!sel) return [];
  if (sel.type === 'clip') return [{ kind: 'clip', clip_ids: [sel.id] }];
  if (sel.type === 'sound') return [{ kind: 'element', element_type: 'sound', element_id: sel.id }];
  if (sel.type === 'overlay') return [{ kind: 'element', element_type: 'overlay', element_id: sel.id }];
  if (sel.type === 'captions') return [{ kind: 'track', track: 'captions' }];
  return [];
}
const proposals = ref<any[]>([]);
const intent = ref<any>(null);
const loading = ref(false);
const error = ref<string | null>(null);

const instruct = async () => {
  if (!S.pid || !text.value.trim()) return;
  loading.value = true;
  error.value = null;
  proposals.value = [];
  try {
    lastInstruction.value = text.value;
    const result = await store.instruct(text.value, currentTags(), autonomy.value as any);
    intent.value = result.intent || null;
    proposals.value = result.proposals || result.diff || [];
    text.value = '';
  } catch (e: any) {
    error.value = e?.message || 'Instruction failed';
  } finally {
    loading.value = false;
  }
};

const reRoll = async () => {
  const base = lastInstruction.value || text.value.trim();
  if (!S.pid || !base) return;
  loading.value = true;
  error.value = null;
  try {
    const result = await store.instruct(base, currentTags(), autonomy.value as any);
    proposals.value = result.proposals || result.diff || [];
  } catch (e: any) {
    error.value = e?.message || 'Re-roll failed';
  } finally {
    loading.value = false;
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

const openTreatment = () => {
  bus.emit('open:treatment', undefined);
};
</script>

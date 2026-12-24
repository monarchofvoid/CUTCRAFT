<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Story</h3>
    <div class="mb-4">
      <label class="text-xs block mb-1">Brief</label>
      <textarea v-model="brief" rows="3" class="input w-full text-xs" placeholder="Describe what you want…"></textarea>
    </div>
    <div class="flex gap-2 mb-4">
      <label class="text-xs">Target duration (s)</label>
      <input type="number" v-model.number="duration" step="5" class="input text-xs w-20" />
    </div>
    <button class="mark sm" :disabled="!S.pid || generating || !hasFootage" :title="!hasFootage ? 'Add footage on the Media tab first' : ''" @click="generate">{{ generating ? 'Generating…' : 'Generate first draft' }}</button>
    <div v-if="candidates.length" class="mt-4">
      <h4 class="text-xs font-medium text-mute mb-2">Candidates</h4>
      <div class="space-y-2">
        <div v-for="c in candidates" :key="c.candidate_id" class="p-2 border border-line rounded text-xs cursor-grab" draggable="true" title="Drag onto the timeline to add this moment" @dragstart="onCandidateDrag($event, c)">
          <div class="font-medium truncate">{{ c.transcript_text ? `“${c.transcript_text.slice(0, 80)}”` : 'Untitled moment' }}</div>
          <div style="color: var(--text-mute)">{{ fmtT(c.source_start_ms) }}–{{ fmtT(c.source_end_ms) }}<span v-if="c.total"> · score {{ Math.round(c.total * 100) }}%</span><span v-if="c.reason_codes?.length"> · {{ c.reason_codes.join(', ') }}</span></div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue';
import { useStore } from '../store';
import { toast, fmtT } from '../utils';

const store = useStore();
const S = store;

const brief = ref(S.briefDraft || '');
const duration = ref(60);
const candidates = computed(() => S.analysis?.candidates || []);
const hasFootage = computed(() => (S.project?.assets || []).some((a: any) => a.role === 'footage'));
const generating = ref(false);

const onCandidateDrag = (e: DragEvent, c: any) => {
  e.dataTransfer?.setData('text/cc', JSON.stringify({ kind: 'moment', id: c.candidate_id }));
  if (e.dataTransfer) e.dataTransfer.effectAllowed = 'copy';
};

const generate = async () => {
  if (!S.pid || generating.value) return;
  S.briefDraft = brief.value;
  generating.value = true;
  try {
    const result: any = await store.startGenerate(brief.value, duration.value);
    const jobId = typeof result?.job === 'string' ? result.job : result?.job?.id;
    if (jobId) {
      const j: any = await store.trackJob({ id: jobId });
      toast(j?.status === 'done' || j?.status === 'completed' ? 'Draft ready' : 'Generation stopped', !(j?.status === 'done' || j?.status === 'completed'));
    } else {
      toast('Generation started');
    }
  } catch (e: any) {
    toast(e?.message || 'Generation failed', true);
  } finally {
    generating.value = false;
  }
};
</script>

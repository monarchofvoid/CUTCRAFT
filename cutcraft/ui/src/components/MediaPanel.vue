<template>
  <div class="h-full overflow-y-auto p-3" :class="{ 'drop-active': dragOver }" @dragover.prevent="dragOver = true" @dragleave="dragOver = false" @drop.prevent="onDrop">
    <div class="flex items-center justify-between mb-3">
      <h3 class="text-sm font-bold">Footage</h3>
      <input type="file" id="file" accept="video/*" multiple class="hidden" @change="onFileChange" />
      <button class="ghost sm" @click="pickFile">Add video</button>
    </div>
    <div class="grid grid-cols-1 gap-2">
      <div v-for="a in assets" :key="a.asset_id" class="glass-card flex items-center gap-2 p-2 border border-line rounded cursor-pointer" draggable="true" @click="selectAsset(a)" @dragstart="onCardDrag($event, a)">
        <img v-if="a.thumb_path" :src="`/media/${S.pid}/${a.thumb_path}`" class="w-10 h-6 object-cover rounded flex-shrink-0" :alt="a.original_filename" />
        <div v-else class="w-10 h-6 rounded flex items-center justify-center text-xs flex-shrink-0" style="background: var(--bg-0); color: var(--text)">
          {{ formatMs(a.duration_ms) }}
        </div>
        <div class="flex-1 min-w-0 overflow-hidden">
          <div class="text-xs font-medium truncate">{{ a.original_filename }}</div>
          <div class="text-xs" style="color: var(--text-mute)">{{ a.width }}x{{ a.height }} · {{ a.role }}</div>
          <button v-if="!a.proxy_path" class="ghost sm mt-1" title="Build preview media (analysis)" @click.stop="buildPreview(a)">Build preview</button>
        </div>
      </div>
    </div>
    <div v-if="assets.length === 0" class="empty p-8 text-center">
      No footage yet. Drag a video file here, or use Add video.
    </div>
    <div v-if="uploading" class="text-xs mt-2" style="color: var(--text-mute)" role="status">Uploading… {{ uploadPct }}%</div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { useStore } from '../store';
import { Player } from '../player';
import { layoutPlan, toast } from '../utils';

const store = useStore();
const S = store;

const assets = computed(() => (S.project?.assets || []).filter((a: any) => a.role === 'footage'));
const dragOver = ref(false);
const uploading = ref(false);
const uploadPct = ref(0);

const pickFile = () => {
  const el = document.getElementById('file') as HTMLInputElement | null;
  el?.click();
};

async function uploadFiles(files: FileList | File[]) {
  if (!S.pid || uploading.value) return;
  uploading.value = true;
  uploadPct.value = 0;
  try {
    for (const f of Array.from(files)) {
      try {
        await store.uploadAsset(f, 'footage', (frac) => { uploadPct.value = Math.round(frac * 100); });
      } catch (e: any) {
        toast(`${f.name} didn't upload. ${e?.message || 'Try again.'}`, true);
      }
    }
  } finally {
    uploading.value = false;
  }
}

const onFileChange = async (e: Event) => {
  const input = e.target as HTMLInputElement;
  if (input.files?.length) await uploadFiles(input.files);
  input.value = '';
};

const onDrop = async (e: DragEvent) => {
  dragOver.value = false;
  if (e.dataTransfer?.files?.length) await uploadFiles(e.dataTransfer.files);
};

const onCardDrag = (e: DragEvent, asset: any) => {
  e.dataTransfer?.setData('text/cc', JSON.stringify({ kind: 'asset', id: asset.asset_id }));
  if (e.dataTransfer) e.dataTransfer.effectAllowed = 'copy';
};

const selectAsset = (asset: any) => {
  const it = layoutPlan(S.pd?.plan).find((x: any) => x.clip.asset_id === asset.asset_id);
  if (it) {
    S.setSel({ type: 'clip', id: it.clip.id });
    Player.seek(it.start);
  } else {
    toast(`${asset.original_filename} is not on the timeline yet — drag it onto the timeline to add it`);
  }
};

const buildPreview = async (asset: any) => {
  if (!S.pid) return;
  try {
    const r: any = await store.startAnalyze(true);
    const jobId = typeof r?.job === 'string' ? r.job : r?.job?.id;
    if (jobId) {
      const j: any = await store.trackJob({ id: jobId });
      toast(j?.status === 'done' || j?.status === 'completed' ? 'Preview ready' : 'Analysis stopped', !(j?.status === 'done' || j?.status === 'completed'));
    }
  } catch (e: any) {
    toast(e?.message || 'Analysis failed', true);
  }
};

const formatMs = (ms: number) => {
  if (!ms) return '0:00';
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
};
</script>

<style scoped>
.drop-active { outline: 2px dashed var(--you); outline-offset: -6px; }
</style>

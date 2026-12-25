<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-bold mb-3">Sounds</h3>

    <div class="mb-4">
      <label class="text-xs block mb-1">Music bed</label>
      <div v-if="!musicAssets.length" class="text-xs mb-1" style="color: var(--text-mute)">Upload audio below first — then set it as the bed.</div>
      <div class="flex gap-2">
        <select v-model="musicId" class="input text-xs flex-1" aria-label="Music asset">
          <option value="">No music</option>
          <option v-for="a in musicAssets" :key="a.asset_id" :value="a.asset_id">{{ a.original_filename }}</option>
        </select>
        <button class="ghost sm flex-shrink-0" :disabled="!musicId || musicId === currentMusicId" @click="setMusic">Set</button>
        <button class="ghost sm danger flex-shrink-0" :disabled="!currentMusicId" @click="clearMusic">Clear</button>
      </div>
      <div v-if="currentMusicId" class="text-xs mt-1" style="color: var(--text-mute)">
        Gain <input type="number" step="0.5" min="-48" max="0" class="input text-xs inline-block w-20" :value="musicGain" @change="setMusicGain" /> dB
      </div>
    </div>

    <div class="mb-4">
      <label class="text-xs block mb-1">Add SFX by name</label>
      <input v-model="sfxName" type="text" class="input text-xs w-full" placeholder="e.g. whoosh, ding, ambience" @keydown.enter="addSfx" />
      <button class="ghost sm mt-2" :disabled="!sfxName.trim()" @click="addSfx">Add at playhead</button>
    </div>

    <div class="mb-4">
      <label class="text-xs block mb-1">Upload audio file</label>
      <input type="file" id="sfxFile" accept="audio/*,.wav,.mp3" class="hidden" @change="onAudioFile" />
      <button class="ghost sm" :disabled="uploading" @click="pickAudio">{{ uploading ? `Uploading… ${uploadPct}%` : 'Upload music / SFX' }}</button>
    </div>

    <div class="space-y-2">
      <div v-for="s in sounds" :key="s.id" class="p-2 border border-line rounded flex items-center justify-between text-xs">
        <div>
          <div class="font-medium">{{ assetName(s.asset_id) }}</div>
          <div style="color: var(--text-mute)">{{ formatMs(s.start_ms) }} &rarr; {{ formatMs(s.start_ms + s.duration_ms) }}{{ s.muted ? ' · muted' : '' }}</div>
        </div>
        <div class="flex gap-1 flex-shrink-0">
          <button class="ghost sm text-xs" @click="toggleMute(s)">{{ s.muted ? 'Unmute' : 'Mute' }}</button>
          <button class="ghost sm text-xs danger" @click="remove(s.id)">Remove</button>
        </div>
      </div>
      <div v-if="sounds.length === 0" class="text-xs text-center py-4" style="color: var(--text-mute)">No sounds added yet.</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useStore } from '../store';
import { op, toast } from '../utils';
import { Player } from '../player';

const store = useStore();
const S = store;

const sfxName = ref('');
const uploading = ref(false);
const uploadPct = ref(0);

const sounds = computed(() => S.pd?.plan?.sounds || []);
const musicAssets = computed(() => (S.project?.assets || []).filter((a: any) => a.role === 'music'));
const currentMusicId = computed(() => S.pd?.plan?.audio?.music_asset_id || '');
const musicGain = computed(() => S.pd?.plan?.audio?.music_gain_db ?? -18);
const musicId = ref('');

watch(currentMusicId, (v) => { musicId.value = v || ''; }, { immediate: true });

const assetName = (aid: string) => {
  const a = (S.project?.assets || []).find((x: any) => x.asset_id === aid);
  return a ? a.original_filename : aid;
};

const addSfx = async () => {
  if (!S.pid || !sfxName.value.trim()) return;
  try {
    const asset: any = await store.uploadSfx(sfxName.value.trim());
    await op('add_sound', { asset_id: asset.asset_id, start_ms: Math.round(Player.t) });
    sfxName.value = '';
  } catch (e: any) {
    toast(e?.message || 'Could not add SFX', true);
  }
};

const pickAudio = () => {
  document.getElementById('sfxFile')?.click();
};

const onAudioFile = async (e: Event) => {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = '';
  if (!file || !S.pid || uploading.value) return;
  uploading.value = true;
  uploadPct.value = 0;
  try {
    const asset: any = await store.uploadAsset(file, 'sfx', (frac) => { uploadPct.value = Math.round(frac * 100); });
    await op('add_sound', { asset_id: asset.asset_id, start_ms: Math.round(Player.t) });
    toast('Sound added at playhead');
  } catch (err: any) {
    toast(err?.message || 'Upload failed', true);
  } finally {
    uploading.value = false;
  }
};

const setMusic = async () => {
  if (!musicId.value) return;
  try {
    await op('set_audio_mix', { music_asset_id: musicId.value });
    toast('Music bed set');
  } catch (e: any) {
    toast(e?.message || 'Could not set music', true);
  }
};

const clearMusic = async () => {
  try {
    await op('set_audio_mix', { clear_music: true });
  } catch (e: any) {
    toast(e?.message || 'Could not clear music', true);
  }
};

const setMusicGain = async (e: Event) => {
  const v = Number((e.target as HTMLInputElement).value);
  if (!Number.isFinite(v)) return;
  try {
    await op('set_audio_mix', { music_gain_db: v });
  } catch (err: any) {
    toast(err?.message || 'Gain update failed', true);
  }
};

const toggleMute = async (s: any) => {
  try {
    await op('update_sound', { sound_id: s.id, muted: !s.muted });
  } catch (e: any) {
    toast(e?.message || 'Mute failed', true);
  }
};

const remove = async (id: string) => {
  try {
    await op('remove_sound', { sound_id: id });
    toast('Sound removed. Undo with Ctrl+Z');
  } catch (e: any) {
    toast(e?.message || 'Remove failed', true);
  }
};

const formatMs = (ms: number) => {
  if (!ms) return '0:00';
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
};
</script>

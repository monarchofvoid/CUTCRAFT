<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-serif font-bold mb-3">Treatment</h3>
    <p class="text-xs text-mute mb-3">Per-project style guidance the AI uses when generating edits.</p>

    <div v-if="loading" class="text-mute text-xs text-center py-4">Loading treatment…</div>
    <div v-else-if="error" class="p-2 border errbox text-xs">
      {{ error }}
    </div>
    <div v-else class="space-y-3">
      <div class="grid grid-cols-2 gap-3">
        <label class="text-xs block mb-1">Style</label>
        <input v-model="treatment.style" type="text" class="input text-xs w-full" placeholder="e.g. energetic, cinematic" />

        <label class="text-xs block mb-1">Pace</label>
        <select v-model="treatment.pace" class="input text-xs w-full">
          <option value="normal">Normal</option>
          <option value="fast">Fast</option>
          <option value="slow">Slow</option>
        </select>
      </div>

      <div class="grid grid-cols-2 gap-3">
        <label class="text-xs block mb-1">Music mood</label>
        <input v-model="treatment.music_mood" type="text" class="input text-xs w-full" placeholder="e.g. upbeat" />

        <label class="text-xs block mb-1">Caption preset</label>
        <select v-model="treatment.caption_preset" class="input text-xs w-full">
          <option value="pop">Pop</option>
          <option value="clean">Clean</option>
          <option value="boxed">Boxed</option>
          <option value="minimal">Minimal</option>
        </select>
      </div>

      <label class="text-xs block mb-1">Notes</label>
      <textarea v-model="treatment.notes" rows="3" class="input text-xs w-full" placeholder="Free-form guidance…"></textarea>

      <div class="flex gap-2 mt-3">
        <button class="mark sm" @click="save">Save treatment</button>
        <button class="ghost sm" @click="reset">Reset</button>
      </div>
    </div>

    <div v-if="saved" class="okbox mt-2 text-xs">
      Saved.
    </div>

    <h4 class="text-sm font-bold mt-6 mb-2">Brand kit</h4>
    <div class="space-y-3">
      <div class="grid grid-cols-2 gap-3">
        <div>
          <label class="text-xs block mb-1" for="brandName">Name</label>
          <input id="brandName" v-model="brand.name" type="text" class="input text-xs w-full" />
        </div>
        <div>
          <label class="text-xs block mb-1" for="brandFont">Font</label>
          <input id="brandFont" v-model="brand.font" type="text" class="input text-xs w-full" placeholder="Archivo" />
        </div>
      </div>
      <div class="grid grid-cols-2 gap-3">
        <div>
          <label class="text-xs block mb-1" for="brandPrimary">Primary colour</label>
          <input id="brandPrimary" v-model="brand.primary" type="color" class="w-10 h-7" />
        </div>
        <div>
          <label class="text-xs block mb-1" for="brandSecondary">Secondary colour</label>
          <input id="brandSecondary" v-model="brand.secondary" type="color" class="w-10 h-7" />
        </div>
      </div>
      <div class="grid grid-cols-2 gap-3">
        <div>
          <label class="text-xs block mb-1" for="brandTitleSize">Title size</label>
          <input id="brandTitleSize" v-model.number="brand.title_size" type="number" class="input text-xs w-full" />
        </div>
        <div>
          <label class="text-xs block mb-1" for="brandLowerSize">Lower-third size</label>
          <input id="brandLowerSize" v-model.number="brand.lower_third_size" type="number" class="input text-xs w-full" />
        </div>
      </div>
      <div class="grid grid-cols-3 gap-3">
        <div>
          <label class="text-xs block mb-1" for="brandLogo">Logo</label>
          <select id="brandLogo" v-model="brand.logo_asset_id" class="input text-xs w-full">
            <option :value="null">None</option>
            <option v-for="a in allAssets" :key="a.asset_id" :value="a.asset_id">{{ a.original_filename }}</option>
          </select>
        </div>
        <div>
          <label class="text-xs block mb-1" for="brandSticker">Sticker</label>
          <select id="brandSticker" v-model="brand.sticker_asset_id" class="input text-xs w-full">
            <option :value="null">None</option>
            <option v-for="a in allAssets" :key="a.asset_id" :value="a.asset_id">{{ a.original_filename }}</option>
          </select>
        </div>
        <div>
          <label class="text-xs block mb-1" for="brandEndCard">End card</label>
          <select id="brandEndCard" v-model="brand.end_card_asset_id" class="input text-xs w-full">
            <option :value="null">None</option>
            <option v-for="a in allAssets" :key="a.asset_id" :value="a.asset_id">{{ a.original_filename }}</option>
          </select>
        </div>
      </div>
      <div>
        <button class="mark sm" :disabled="brandSaving" @click="saveBrand">{{ brandSaving ? 'Saving…' : 'Save brand kit' }}</button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, computed } from 'vue';
import { useStore } from '../store';

const store = useStore();
const S = store;

const loading = ref(false);
const error = ref<string | null>(null);
const saved = ref(false);

const treatment = ref({
  style: '',
  pace: 'normal',
  music_mood: '',
  caption_preset: 'pop',
  notes: '',
});

const original = ref<Record<string, any> | null>(null);

const brand = ref<any>({
  name: '', font: '', primary: '#f5c542', secondary: '#ededed',
  title_size: 84, lower_third_size: 54,
  logo_asset_id: null, sticker_asset_id: null, end_card_asset_id: null,
});
const brandSaving = ref(false);
const allAssets = computed(() => S.project?.assets || []);

async function loadBrand() {
  if (!S.pid) return;
  try {
    const b: any = await store.getBrand();
    if (b) brand.value = { ...brand.value, ...b };
  } catch { /* brand kit is optional; defaults stay */ }
}

async function saveBrand() {
  if (!S.pid || brandSaving.value) return;
  brandSaving.value = true;
  try {
    await store.setBrand({ ...brand.value, title_size: Math.round(Number(brand.value.title_size) || 0), lower_third_size: Math.round(Number(brand.value.lower_third_size) || 0) });
    saved.value = true;
    setTimeout(() => (saved.value = false), 2000);
  } catch (e: any) {
    error.value = e?.message || 'Failed to save brand kit';
  } finally {
    brandSaving.value = false;
  }
}

watch(() => S.pid, () => { if (S.pid) { load(); loadBrand(); } }, { immediate: true });

async function load() {
  loading.value = true;
  error.value = null;
  try {
    const t = await store.getTreatments();
    if (t) {
      treatment.value = { ...treatment.value, ...t };
      original.value = t as any;
    }
  } catch (e: any) {
    error.value = e?.message || 'Failed to load treatment';
  } finally {
    loading.value = false;
  }
}

async function save() {
  loading.value = true;
  error.value = null;
  saved.value = false;
  try {
    await store.setTreatment(treatment.value);
    original.value = { ...treatment.value };
    saved.value = true;
    setTimeout(() => (saved.value = false), 2000);
  } catch (e: any) {
    error.value = e?.message || 'Failed to save treatment';
  } finally {
    loading.value = false;
  }
}

function reset() {
  if (original.value) {
    treatment.value = { ...(original.value as any) };
  }
  saved.value = false;
  error.value = null;
}
</script>

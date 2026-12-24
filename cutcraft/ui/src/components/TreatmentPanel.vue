<template>
  <div class="h-full overflow-y-auto p-3">
    <h3 class="text-sm font-bold mb-3">Treatment</h3>
    <p class="text-xs mb-3" style="color: var(--text-mute)">The plan behind the current edit. Style, aspect and length are yours to steer; structure is measured from the footage.</p>

    <div v-if="loading" class="text-xs text-center py-4" style="color: var(--text-mute)">Loading treatment…</div>
    <div v-else-if="error" class="errbox text-xs">
      {{ error }}
    </div>
    <div v-else class="space-y-3">
      <div v-if="!loaded" class="empty text-xs">No treatment yet. Generate a draft on the Story tab to create one.</div>
      <div v-else-if="treatment.request" class="text-xs" style="color: var(--text-mute)">“{{ treatment.request }}”</div>

      <div class="grid grid-cols-2 gap-3">
        <div>
          <label class="text-xs block mb-1" for="treatmentStyle">Style</label>
          <select id="treatmentStyle" v-model="treatment.style" class="input text-xs w-full">
            <option value="balanced">Balanced</option>
            <option value="punchy">Punchy</option>
            <option value="calm">Calm</option>
          </select>
        </div>
        <div>
          <label class="text-xs block mb-1" for="treatmentAspect">Aspect</label>
          <select id="treatmentAspect" v-model="treatment.aspect" class="input text-xs w-full">
            <option value="9:16">9:16 (Vertical)</option>
            <option value="16:9">16:9 (Horizontal)</option>
            <option value="1:1">1:1 (Square)</option>
          </select>
        </div>
      </div>

      <div>
        <label class="text-xs block mb-1" for="treatmentTarget">Target length (seconds)</label>
        <input id="treatmentTarget" v-model.number="treatment.target_s" type="number" min="5" max="180" step="5" class="input text-xs w-28" />
      </div>

      <template v-if="loaded">
        <div v-if="treatment.structure?.length">
          <h4 class="text-xs font-medium mb-1" style="color: var(--text-mute)">Structure</h4>
          <div class="space-y-1">
            <div v-for="(b, i) in treatment.structure" :key="i" class="text-xs">
              <span class="font-medium capitalize">{{ b.role }}</span>
              <span v-if="treatment.pacing?.[b.role]" class="chip ml-1">{{ treatment.pacing[b.role] }}</span>
              <div style="color: var(--text-mute)">{{ b.goal }}</div>
            </div>
          </div>
        </div>
        <div v-if="treatment.direction && Object.keys(treatment.direction).length">
          <h4 class="text-xs font-medium mb-1" style="color: var(--text-mute)">Direction</h4>
          <div v-for="(v, k) in treatment.direction" :key="k" class="text-xs"><span class="font-medium capitalize">{{ k }}:</span> <span style="color: var(--text-mute)">{{ v }}</span></div>
        </div>
        <div v-if="treatment.risks?.length">
          <h4 class="text-xs font-medium mb-1" style="color: var(--text-mute)">Risks</h4>
          <div v-for="(r, i) in treatment.risks" :key="i" class="text-xs" style="color: var(--warn)">{{ r }}</div>
        </div>
      </template>

      <div class="flex gap-2 mt-3">
        <button class="mark sm" :disabled="saving" @click="save">{{ saving ? 'Saving…' : 'Save treatment' }}</button>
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

const treatment = ref<any>({
  style: 'balanced',
  aspect: '9:16',
  target_s: 30,
  request: '',
  structure: [],
  pacing: {},
  direction: {},
  risks: [],
});
const loaded = ref(false);
const saving = ref(false);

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
    const t: any = await store.getTreatments();
    if (t) {
      treatment.value = { ...treatment.value, ...t };
      original.value = t;
      loaded.value = true;
    } else {
      loaded.value = false;
      original.value = null;
    }
  } catch (e: any) {
    error.value = e?.message || 'Failed to load treatment';
  } finally {
    loading.value = false;
  }
}

async function save() {
  if (!S.pid || saving.value) return;
  saving.value = true;
  error.value = null;
  saved.value = false;
  try {
    // PUT expects the full Treatment document (strict schema) — preserve every
    // server-generated field and only overwrite the steered ones.
    const payload = {
      ...(original.value || { project_id: S.pid }),
      style: treatment.value.style,
      aspect: treatment.value.aspect,
      target_s: Math.max(5, Math.min(180, Math.round(Number(treatment.value.target_s) || 30))),
    };
    const savedTreatment: any = await store.setTreatment(payload);
    treatment.value = { ...treatment.value, ...savedTreatment };
    original.value = savedTreatment;
    loaded.value = true;
    saved.value = true;
    setTimeout(() => (saved.value = false), 2000);
  } catch (e: any) {
    error.value = e?.message || 'Failed to save treatment';
  } finally {
    saving.value = false;
  }
}

function reset() {
  if (original.value) {
    treatment.value = { ...treatment.value, ...(original.value as any) };
  }
  saved.value = false;
  error.value = null;
}
</script>

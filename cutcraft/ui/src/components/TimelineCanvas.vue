<template>
  <div id="tlScroll" class="flex-1 overflow-auto relative">
    <div id="tlInner" class="relative" ref="tlInner" :style="{ width: innerWidth + 'px' }">
      <div class="track ruler" :style="{ height: TL.H.ruler + 'px' }">
        <div class="tlabel" :style="{ width: TL.LABEL + 'px' }"></div>
        <div class="lane relative" :style="{ width: laneWidth + 'px' }" @click="onRulerClick">
          <i v-for="t in ticks" :key="t" class="tick" :style="{ left: xOf(t) + 'px' }"><b>{{ fmtT(t, 0) }}</b></i>
        </div>
      </div>
      <div v-if="!placed.length" class="tl-empty">
        <b>The timeline is empty</b>
        <span>Add footage on the Media tab, then generate a first draft on the Story tab.</span>
      </div>
      <template v-else>
        <div class="track video" :style="{ height: TL.H.video + 'px' }">
          <div class="tlabel" :style="{ width: TL.LABEL + 'px' }">Video</div>
          <div class="lane relative" :style="{ width: laneWidth + 'px' }">
            <div v-for="it in placed" :key="it.clip.id" class="it clip"
              :data-type="'clip'" :data-id="it.clip.id"
              :class="{ sel: S.sel?.type === 'clip' && S.sel?.id === it.clip.id }"
              :style="{ left: xOf(it.start) + 'px', width: xOf(it.end - it.start) + 'px' }"
              :title="it.clip.role">
              <span class="txt">{{ it.i + 1 }} · {{ it.clip.role }}</span>
            </div>
          </div>
        </div>
        <div v-if="sounds.length" class="track sounds" :style="{ height: TL.H.lane + 'px' }">
          <div class="tlabel" :style="{ width: TL.LABEL + 'px' }">Sounds</div>
          <div class="lane relative" :style="{ width: laneWidth + 'px' }">
            <div v-for="s in sounds" :key="s.id" class="it snd"
              :data-type="'sound'" :data-id="s.id"
              :class="{ sel: S.sel?.type === 'sound' && S.sel?.id === s.id }"
              :style="{ left: xOf(s.start_ms) + 'px', width: Math.max(18, xOf(s.duration_ms)) + 'px' }">
              <span class="txt">{{ s.kind }}</span>
            </div>
          </div>
        </div>
        <div v-if="overlays.length" class="track titles" :style="{ height: TL.H.titles + 'px' }">
          <div class="tlabel" :style="{ width: TL.LABEL + 'px' }">Titles</div>
          <div class="lane relative" :style="{ width: laneWidth + 'px' }">
            <div v-for="o in overlays" :key="o.id" class="it ov"
              :data-type="'overlay'" :data-id="o.id"
              :class="{ sel: S.sel?.type === 'overlay' && S.sel?.id === o.id }"
              :style="{ left: xOf(o.start_ms) + 'px', width: Math.max(18, xOf(o.end_ms - o.start_ms)) + 'px' }">
              <span class="txt">{{ o.text }}</span>
            </div>
          </div>
        </div>
      </template>
      <div id="playhead" class="absolute top-0 bottom-0 w-[2px] bg-red-600 z-10 pointer-events-none" :style="{ left: playheadLeft + 'px' }"></div>
      <div id="dropline" class="absolute top-0 bottom-0 w-[1px] bg-yellow-500 z-5 pointer-events-none hidden"></div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, computed, watch } from 'vue';
import { useStore } from '../store';
import { layoutPlan, xOf, msOf, fmtT, TL } from '../utils';
import { Player } from '../player';
import { bus } from '../bus';

const store = useStore();
const S = store;
const tlInner = ref<HTMLElement | null>(null);

const props = defineProps({
  playing: { type: Boolean, default: false },
});
void props;

const placed = computed(() => {
  const p = S.pd?.plan;
  if (!p || !p.clips) return [];
  return layoutPlan(p);
});

const sounds = computed(() => S.pd?.plan?.sounds || []);
const overlays = computed(() => S.pd?.plan?.overlays || []);

const total = computed(() => (placed.value.length ? placed.value[placed.value.length - 1].end : 0));

watch(total, (v) => {
  Player.setDuration(v);
}, { immediate: true });

const laneWidth = computed(() => Math.max(600, xOf(total.value + 2500)));
const innerWidth = computed(() => TL.LABEL + laneWidth.value);

const ticks = computed(() => {
  const step = [0.5, 1, 2, 5, 10, 15, 30, 60, 120].find((s) => xOf(s * 1000) >= 74) || 120;
  const out: number[] = [];
  for (let t = 0; t <= total.value + 2500; t += step * 1000) out.push(t);
  return out;
});

const playheadLeft = computed(() => TL.LABEL + xOf(Player.t));

function onRulerClick(e: MouseEvent) {
  const lane = (e.currentTarget as HTMLElement).getBoundingClientRect();
  const ms = msOf(e.clientX - lane.left);
  Player.seek(Math.max(0, Math.min(ms, total.value)));
}

onMounted(() => {
  const root = tlInner.value;
  if (!root) return;

  root.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    const target = e.target as HTMLElement | null;
    const it = target?.closest('.it') as HTMLElement | null;
    if (!it) { S.setSel(null); return; }
    e.preventDefault();
    const type = it.dataset.type;
    const id = it.dataset.id;
    if (type && id) S.setSel({ type: type as any, id });
  });
});

bus.on('plan', () => {
  // Re-render triggered by store change (computed in template)
});
</script>

<style scoped>
.track { display: flex; align-items: stretch; border-bottom: 1px solid #2b312d; }
.tlabel { flex-shrink: 0; display: flex; align-items: center; padding: 0 8px; font-size: 11px; color: #8f9a92; background: #171b19; border-right: 1px solid #2b312d; overflow: hidden; white-space: nowrap; }
.lane { position: relative; flex-shrink: 0; }
.tick { position: absolute; top: 0; bottom: 0; border-left: 1px solid #3a423c; font-size: 10px; color: #8f9a92; padding-left: 4px; font-style: normal; }
.it { position: absolute; top: 2px; bottom: 2px; border-radius: 4px; background: #2f6f4f; color: #e8f3ec; font-size: 11px; overflow: hidden; cursor: pointer; }
.it.sel { outline: 2px solid #d2402b; }
.it .txt { display: block; padding: 2px 6px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.it.snd { background: #6b5a1f; }
.it.ov { background: #33475f; }
.tl-empty { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; height: 120px; color: #8f9a92; font-size: 13px; }
</style>

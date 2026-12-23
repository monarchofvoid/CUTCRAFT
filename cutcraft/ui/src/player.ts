/* Minimal playback controller for the editor monitor.
 * Drives <video> elements and exposes time/state to the UI.
 */
import { ref } from 'vue';

const t = ref(0);
const total = ref(0);
const playing = ref(false);
const groups = ref<any[]>([]);
let view = 'live';

export const Player = {
  get t() { return t.value; },
  get total() { return total.value; },
  get playing() { return playing.value; },
  get groups() { return groups.value; },
  set groups(v: any[]) { groups.value = v; },
  get view() { return view; },
  setView(v: 'live' | 'rendered') { view = v; },
  seek(ms: number) { t.value = Math.max(0, Math.min(ms, total.value)); },
  toggle() { playing.value = !playing.value; },
  setTime(ms: number) { t.value = ms; },
  setDuration(ms: number) { total.value = ms; },
  setGroups(g: any[]) { groups.value = g; },
};

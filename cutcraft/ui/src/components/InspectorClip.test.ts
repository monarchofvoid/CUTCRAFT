/* Mount tests for InspectorClip.vue. */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import InspectorClip from './InspectorClip.vue';
import { useStore } from '../store';
import { Player } from '../player';

vi.mock('../utils', () => ({
  op: vi.fn(),
  clamp: (v: number, a: number, b: number) => Math.max(a, Math.min(b, v)),
  fmtT: (ms: number) => `${Math.floor(ms / 60000)}:${String(Math.floor((ms % 60000) / 1000)).padStart(2, '0')}`,
  esc: (s: string) => String(s),
  Player: null,
}));

const { op } = await import('../utils');
const store = useStore();

beforeEach(() => {
  store.pid = 'p1';
  store.project = null;
  store.pd = {
    project: null,
    plan: { clips: [], sounds: [], overlays: [], locks: [] },
    history: { entries: [], cursor: 0 },
    checkpoints: [],
  };
  store.sel = null;
  Player.setDuration(0);
  vi.mocked(op).mockReset();
});

afterEach(() => {
  store.sel = null;
});

it('shows empty state when no clip selected', () => {
  const wrapper = mount(InspectorClip);
  expect(wrapper.text()).toContain('Clip');
  wrapper.unmount();
});

it('renders clip controls when a clip is selected', () => {
  store.sel = { type: 'clip', id: 'c1' };
  store.pd!.plan.clips = [{
    id: 'c1',
    role: 'dialogue',
    src_in_ms: 0,
    src_out_ms: 1000,
    speed: 1,
    fx: 'none',
    gain_db: 0,
    muted: false,
    locked: false,
    fade_in_ms: 0,
    fade_out_ms: 0,
    crop: { focus_x: 0.5, focus_y: 0.5, zoom: 1, mode: 'fill' },
    transition_in: { kind: 'cut', duration_ms: 0 },
    provenance: { actor: 'user', agent: null, rationale: null, user_touched: true },
  }];

  const wrapper = mount(InspectorClip);
  expect(wrapper.text()).toContain('dialogue');
  expect(wrapper.find('select').exists()).toBe(true);
  wrapper.unmount();
});

it('calls op on speed change', async () => {
  store.sel = { type: 'clip', id: 'c1' };
  store.pd!.plan.clips = [{
    id: 'c1', role: 'dialogue', src_in_ms: 0, src_out_ms: 1000, speed: 1,
    fx: 'none', gain_db: 0, muted: false, locked: false,
    fade_in_ms: 0, fade_out_ms: 0,
    crop: { focus_x: 0.5, focus_y: 0.5, zoom: 1, mode: 'fill' },
    transition_in: { kind: 'cut', duration_ms: 0 },
    provenance: { actor: 'user', agent: null, rationale: null, user_touched: true },
  }];

  const wrapper = mount(InspectorClip);
  const speedSelect = wrapper.findAll('select')[0];
  await speedSelect.setValue('1.5');
  await wrapper.vm.$nextTick();
  expect(op).toHaveBeenCalledWith('set_speed', { clip_id: 'c1', speed: '1.5' });
  wrapper.unmount();
});

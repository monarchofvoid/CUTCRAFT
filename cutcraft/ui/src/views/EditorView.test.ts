/* Mount test for EditorView.vue - verifies it renders without crashing. */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import EditorView from './EditorView.vue';
import { useStore } from '../store';
import { Player } from '../player';

vi.mock('../utils', () => ({
  op: vi.fn(),
  clamp: (v: number, a: number, b: number) => Math.max(a, Math.min(b, v)),
  fmtT: (ms: number, d = 1) => `${Math.floor(ms / 60000)}:${String(Math.floor((ms % 60000) / 1000)).padStart(d, '0')}`,
  esc: (s: string) => String(s),
  toast: vi.fn(),
  guard: (fn: any) => fn,
  Player: null,
}));

const store = useStore();

beforeEach(() => {
  store.pid = 'p1';
  store.project = {
    id: 'p1',
    name: 'Test Project',
    assets: [],
    renders: [],
    jobs: [],
  };
  store.pd = {
    project: null,
    plan: { clips: [], sounds: [], overlays: [], locks: [] },
    history: { entries: [], cursor: 0 },
    checkpoints: [],
  };
  store.system = {
    ffmpeg: 'ffmpeg',
    runtime: 'Python',
    gpu: null,
    asrProvider: 'faster-whisper',
    llmProvider: 'mock',
  };
  store.job = null;
  store.tab = 'media';
  store.ui = { drawerOpen: false, inspectorTab: 'inspector', theme: 'dark' };
  store.sel = null;
  store.busyOps = 0;
  Player.setDuration(0);
  Player.setTime(0);
});
afterEach(() => {
  store.project = null;
  store.sel = null;
});

it('renders the editor shell with all regions', () => {
  const wrapper = mount(EditorView);
  expect(wrapper.find('header').exists()).toBe(true);
  expect(wrapper.find('#left').exists()).toBe(true);
  expect(wrapper.find('#center').exists()).toBe(true);
  expect(wrapper.find('#right').exists()).toBe(true);
  expect(wrapper.find('#timeline').exists()).toBe(true);
  expect(wrapper.text()).toContain('CUTCRAFT');
  expect(wrapper.text()).toContain('Test Project');
  wrapper.unmount();
});

it('shows system status chips', () => {
  const wrapper = mount(EditorView);
  expect(wrapper.text()).toContain('FFmpeg');
  expect(wrapper.text()).toContain('Python');
  expect(wrapper.text()).toContain('faster-whisper');
  expect(wrapper.text()).toContain('mock');
  wrapper.unmount();
});

it('renders transport controls', () => {
  const wrapper = mount(EditorView);
  expect(wrapper.find('#tPlay').exists()).toBe(true);
  expect(wrapper.find('#tBack').exists()).toBe(true);
  expect(wrapper.find('#tFwd').exists()).toBe(true);
  wrapper.unmount();
});

/* Mount test for EditorView.vue - verifies it renders without crashing. */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import EditorView from './EditorView.vue';
import { useStore } from '../store';
import { Player } from '../player';

vi.mock('../utils', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../utils')>();
  return {
    ...actual,
    op: vi.fn(),
    toast: vi.fn(),
  };
});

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
    asr: 'faster-whisper',
    llm: 'mock',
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
  expect(wrapper.text()).toContain('CutCraft');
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

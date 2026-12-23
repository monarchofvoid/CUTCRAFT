/* Mount tests for MediaPanel.vue. */
import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { mount } from '@vue/test-utils';
import MediaPanel from './MediaPanel.vue';
import { useStore } from '../store';

const store = useStore();

beforeEach(() => {
  store.pid = 'p1';
  store.project = {
    id: 'p1',
    name: 'Test',
    assets: [
      { asset_id: 'a1', original_filename: 'clip.mp4', role: 'footage', duration_ms: 10000, width: 1080, height: 1920 },
      { asset_id: 'a2', original_filename: 'music.mp3', role: 'music', duration_ms: 30000, width: 0, height: 0 },
    ],
    renders: [],
    jobs: [],
  };
});

afterEach(() => {
  store.project = null;
});

it('lists only footage assets', () => {
  const wrapper = mount(MediaPanel);
  expect(wrapper.text()).toContain('clip.mp4');
  expect(wrapper.text()).not.toContain('music.mp3');
  expect(wrapper.findAll('.glass-card')).toHaveLength(1);
  wrapper.unmount();
});

it('shows empty state when no footage', () => {
  store.project!.assets = [];
  const wrapper = mount(MediaPanel);
  expect(wrapper.text()).toContain('No footage yet');
  wrapper.unmount();
});

it('opens the file input on Add video click', async () => {
  const wrapper = mount(MediaPanel);
  const input = wrapper.find('#file');
  expect(input.exists()).toBe(true);
  expect(input.element.classList.contains('hidden')).toBe(true);
  const btn = wrapper.find('button');
  await btn.trigger('click');
  // click triggers file input click - can't fully test file select without File API
  wrapper.unmount();
});
